from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Dict, List, Optional

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from app.agent.guardrails import run_input_guardrail, run_output_guardrail
from app.agent.llm import get_chat_llm, invoke_structured
from app.agent.prompts import (
    CYPHER_GEN_SYSTEM_PROMPT,
    PLANNER_PROMPT,
    SYNTHESIZER_SYSTEM_PROMPT,
)
from app.agent.state import AgentState, CypherAttempt
from app.config import get_settings
from app.db.embeddings import get_embeddings
from app.db.neo4j_client import CypherSafetyError, get_neo4j_client
from app.etl.fpl_client import FPLClient, estimate_free_transfers
from app.observability.langfuse_client import log_trace_score

logger = logging.getLogger(__name__)

SAFE_INPUT_REFUSAL = (
    "I can't process that request because it appears to contain a prompt or database "
    "injection attempt. I'm happy to help with Fantasy Premier League analysis — "
    "transfers, captaincy, fixtures, player stats, or squad advice!"
)

SAFE_OUTPUT_FALLBACK = (
    "I blocked my draft response because it triggered a safety check. "
    "Please try rephrasing your Fantasy Premier League question."
)


class PlanOutput(BaseModel):
    entity_mentions: List[str] = Field(default_factory=list)
    needs_cypher: bool = True
    needs_vector_search: bool = False
    sub_queries: List[str] = Field(default_factory=list)
    vector_query: Optional[str] = None


class GeneratedCypher(BaseModel):
    cypher: str = Field(description="A single valid read-only Neo4j Cypher query.")
    rationale: str = Field(default="", description="Brief explanation of what this query retrieves.")


def _get_callbacks(config: Optional[RunnableConfig]) -> Any:
    if not config:
        return None
    return config.get("callbacks")


def _extract_text_content(content: Any) -> str:
    """Safely extract clean text from string or Gemini 3.x list-of-blocks content."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: List[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                if block.get("type") == "thinking":
                    continue
                text = block.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text)
        return "\n\n".join(parts).strip()
    if isinstance(content, dict) and isinstance(content.get("text"), str):
        return content["text"].strip()
    return str(content).strip()


async def input_guard_node(
    state: AgentState, config: Optional[RunnableConfig] = None
) -> Dict[str, Any]:
    """Node 1: Input Guardrail Agent — blocks prompt/Cypher injection before execution."""
    query = state.get("user_query", "")
    verdict = await run_input_guardrail(query, callbacks=_get_callbacks(config))
    trace_id = state.get("trace_id")
    if trace_id:
        log_trace_score(
            trace_id,
            "input_guard_allowed",
            1.0 if verdict.get("allowed", True) else 0.0,
            comment=f"{verdict.get('risk_category')}: {verdict.get('reason')}",
        )
    if not verdict.get("allowed", True):
        return {
            "input_guard": verdict,
            "final_answer": SAFE_INPUT_REFUSAL,
            "messages": [AIMessage(content=SAFE_INPUT_REFUSAL)],
        }
    return {"input_guard": verdict}


async def squad_loader_node(
    state: AgentState, config: Optional[RunnableConfig] = None
) -> Dict[str, Any]:
    """Node 2: Load the user's FPL squad (reverting to GW-1 if Free Hit is active) + Free Transfers."""
    manager_id = state.get("manager_id")
    if not manager_id:
        return {"squad_context": None}

    try:
        fpl = FPLClient()
        bundle = await fpl.fetch_manager_squad_bundle(int(manager_id))
        picks_payload = bundle.get("picks_payload") or {}
        history_payload = bundle.get("history_payload") or {}
        entry = bundle.get("entry", {})
        entry_history = picks_payload.get("entry_history", {})
        current_gw = bundle.get("current_event")
        active_chip = picks_payload.get("active_chip")
        started_event = int(entry.get("started_event") or 1)
        free_transfers = estimate_free_transfers(history_payload, started_event)

        # If manager played Free Hit this GW, retrieve their original squad from GW - 1
        effective_picks = picks_payload.get("picks", [])
        free_hit_reverted_from_gw: Optional[int] = None
        free_hit_temp_ids: List[int] = []
        if active_chip == "freehit" and current_gw and int(current_gw) > started_event:
            prev_gw = int(current_gw) - 1
            try:
                prev_payload = await fpl.fetch_manager_picks(int(manager_id), prev_gw)
                prev_picks = prev_payload.get("picks") or []
                if prev_picks:
                    free_hit_temp_ids = [
                        int(p["element"]) for p in effective_picks if "element" in p
                    ]
                    effective_picks = prev_picks
                    free_hit_reverted_from_gw = prev_gw
                    # Also use previous GW bank/value as closer baseline if available
                    if prev_payload.get("entry_history"):
                        entry_history = prev_payload["entry_history"]
            except Exception as exc:
                logger.warning(
                    "Could not fetch GW %s original squad for Free Hit manager %s: %s",
                    prev_gw,
                    manager_id,
                    exc,
                )

        player_ids = [int(p["element"]) for p in effective_picks if "element" in p]
        enriched_players: Dict[int, Dict[str, Any]] = {}
        if player_ids:
            neo4j = get_neo4j_client()
            _, rows = await neo4j.execute_read_only(
                """
                MATCH (p:Player)
                WHERE p.id IN $ids
                RETURN p.id AS id, p.full_name AS full_name, p.web_name AS web_name,
                       p.team_name AS team_name, p.position AS position,
                       p.price_million AS price_million, p.form AS form,
                       p.bonus AS bonus, p.expected_goals AS expected_goals,
                       p.expected_assists AS expected_assists,
                       p.expected_goal_involvements AS expected_goal_involvements,
                       p.expected_goals_conceded AS expected_goals_conceded,
                       p.defensive_contribution AS defensive_contribution,
                       p.status AS status, p.news AS news
                """,
                {"ids": player_ids},
                validate_explain=False,
            )
            enriched_players = {int(r["id"]): r for r in rows}

        squad_players = []
        for pick in effective_picks:
            pid = int(pick["element"])
            info = enriched_players.get(pid, {"id": pid})
            squad_players.append(
                {
                    **info,
                    "slot": pick.get("position"),
                    "is_captain": pick.get("is_captain", False),
                    "is_vice_captain": pick.get("is_vice_captain", False),
                    "multiplier": pick.get("multiplier", 1),
                    "is_starter": int(pick.get("position", 12)) <= 11,
                }
            )

        squad_context = {
            "manager_id": int(manager_id),
            "manager_name": f"{entry.get('player_first_name', '')} {entry.get('player_last_name', '')}".strip(),
            "team_name": entry.get("name"),
            "current_event": current_gw,
            "active_chip": active_chip,
            "free_hit_reverted_from_gw": free_hit_reverted_from_gw,
            "free_hit_note": (
                f"Manager used Free Hit in GW{current_gw}. The players listed below are their ORIGINAL permanent squad from GW{free_hit_reverted_from_gw}, which reverts for the next Gameweek."
                if free_hit_reverted_from_gw
                else None
            ),
            "free_hit_temp_player_count": len(free_hit_temp_ids) if free_hit_reverted_from_gw else 0,
            "free_transfers_available": free_transfers,
            "overall_points": entry.get("summary_overall_points"),
            "overall_rank": entry.get("summary_overall_rank"),
            "bank_million": (entry_history.get("bank", 0) or 0) / 10.0,
            "team_value_million": (entry_history.get("value", 0) or 0) / 10.0,
            "players": squad_players,
        }
        return {"squad_context": squad_context}
    except Exception as exc:
        logger.warning("Failed to load manager squad %s: %s", manager_id, exc)
        return {"squad_context": {"manager_id": manager_id, "error": str(exc)}}


def compact_conversation_history(
    messages: List[Any],
    verbatim_window: int = 6,
    max_summary_chars: int = 600,
) -> str:
    """Hybrid context compaction: keep recent turns verbatim and compact older turns."""
    if not messages:
        return ""
    if len(messages) <= verbatim_window:
        return "\n".join(
            f"{m.type}: {_extract_text_content(m.content)}" for m in messages
        )

    older = messages[:-verbatim_window]
    recent = messages[-verbatim_window:]

    # Compact older turns into a bounded rolling summary (keeps user intents & key decisions)
    older_snippets = []
    for m in older:
        text = _extract_text_content(m.content).replace("\n", " ").strip()
        if text:
            older_snippets.append(f"{m.type}: {text[:120]}")
    summary_body = " | ".join(older_snippets)
    if len(summary_body) > max_summary_chars:
        summary_body = summary_body[:max_summary_chars].rsplit(" ", 1)[0] + "..."

    recent_block = "\n".join(
        f"{m.type}: {_extract_text_content(m.content)}" for m in recent
    )
    return (
        f"[Compacted earlier context ({len(older)} turns)]: {summary_body}\n\n"
        f"[Recent turns]:\n{recent_block}"
    )


async def planner_node(
    state: AgentState, config: Optional[RunnableConfig] = None
) -> Dict[str, Any]:
    """Node 3: Plan entity lookups, vector search, and 1-3 focused Cypher sub-queries."""
    history_text = compact_conversation_history(state.get("messages") or [])
    squad_summary = ""
    if state.get("squad_context") and state["squad_context"].get("players"):
        sq = state["squad_context"]
        names = [
            f"{p.get('web_name', p.get('id'))} ({p.get('position', '?')}, £{p.get('price_million', '?')}m)"
            for p in sq["players"]
        ]
        fh_note = f" | {sq['free_hit_note']}" if sq.get("free_hit_note") else ""
        squad_summary = (
            f"\nUser's FPL Squad ({sq.get('team_name')}, "
            f"bank £{sq.get('bank_million', 0):.1f}m, "
            f"free_transfers_available={sq.get('free_transfers_available', 1)}"
            f"{fh_note}): "
            + ", ".join(names)
        )

    try:
        plan: PlanOutput = await invoke_structured(
            PlanOutput,
            [
                SystemMessage(content=PLANNER_PROMPT),
                HumanMessage(
                    content=(
                        f"Recent conversation:\n{history_text}\n"
                        f"{squad_summary}\n\n"
                        f"Current user question: {state['user_query']}"
                    )
                ),
            ],
            tier="fast",
            temperature=0.0,
            config={"callbacks": _get_callbacks(config), "run_name": "planner_llm"},
        )
    except Exception as exc:
        logger.warning("Planner structured output failed, falling back to direct query: %s", exc)
        plan = PlanOutput(
            entity_mentions=[],
            needs_cypher=True,
            needs_vector_search=True,
            sub_queries=[state["user_query"]],
            vector_query=state["user_query"],
        )

    sub_queries = plan.sub_queries[:3] if plan.sub_queries else (
        [state["user_query"]] if plan.needs_cypher else []
    )
    return {
        "entity_mentions": plan.entity_mentions,
        "needs_cypher": plan.needs_cypher,
        "needs_vector_search": plan.needs_vector_search,
        "sub_queries": sub_queries,
        "vector_query": plan.vector_query,
        "cypher_attempts": [],
        "cypher_retry_count": 0,
        "last_cypher_error": None,
    }


async def entity_resolver_node(
    state: AgentState, config: Optional[RunnableConfig] = None
) -> Dict[str, Any]:
    """Node 4: Resolve fuzzy player/team names via Neo4j full-text + optional vector search."""
    neo4j = get_neo4j_client()
    settings = get_settings()
    resolved: List[Dict[str, Any]] = []
    seen_keys = set()

    for mention in state.get("entity_mentions") or []:
        try:
            hits = await neo4j.fulltext_search_entities(mention, limit=3)
            for hit in hits:
                key = (tuple(hit.get("labels", [])), hit.get("id"))
                if key not in seen_keys:
                    seen_keys.add(key)
                    resolved.append({"mention": mention, **hit})
        except Exception as exc:
            logger.warning("Fulltext lookup failed for '%s': %s", mention, exc)

    vector_hits: List[Dict[str, Any]] = []
    if state.get("needs_vector_search") and state.get("vector_query"):
        try:
            embedder = get_embeddings()
            vec = await asyncio.to_thread(embedder.embed_query, state["vector_query"])
            vector_hits = await neo4j.vector_search_players(vec, limit=8)
        except Exception as exc:
            logger.warning("Vector search failed: %s", exc)

    return {"resolved_entities": resolved, "vector_hits": vector_hits}


def _extract_raw_cypher(text: str) -> str:
    """Extract a Cypher query from fenced code or MATCH ... RETURN text."""
    fence = re.search(r"```(?:cypher)?\s*(.*?)```", text, flags=re.IGNORECASE | re.DOTALL)
    if fence:
        return fence.group(1).strip()
    match = re.search(r"\bMATCH\b[\s\S]*\bRETURN\b[\s\S]*", text, flags=re.IGNORECASE)
    if match:
        return match.group(0).strip().rstrip(";")
    return text.strip()


async def cypher_generator_node(
    state: AgentState, config: Optional[RunnableConfig] = None
) -> Dict[str, Any]:
    """Node 5: Generate schema-aware read-only Cypher queries (supports self-correction retries)."""
    retry_count = state.get("cypher_retry_count", 0)
    entities_json = json.dumps(state.get("resolved_entities") or [], indent=2)
    sq = state.get("squad_context") or {}
    compact_squad = (
        {
            "bank_million": sq.get("bank_million"),
            "free_transfers": sq.get("free_transfers_available"),
            "free_hit_reverted_from_gw": sq.get("free_hit_reverted_from_gw"),
            "players": [
                {
                    "id": p.get("id"),
                    "name": p.get("web_name"),
                    "pos": p.get("position"),
                    "price": p.get("price_million"),
                }
                for p in (sq.get("players") or [])
            ],
        }
        if sq.get("players")
        else {}
    )
    squad_json = json.dumps(compact_squad)

    # On retry, only regenerate failed or empty sub-queries
    previous_attempts = state.get("cypher_attempts") or []
    if retry_count > 0:
        targets = [
            a for a in previous_attempts if a.get("error") or not a.get("rows")
        ]
        sub_query_specs = [
            {
                "sub_query": a["sub_query"],
                "previous_cypher": a.get("cypher"),
                "previous_error": a.get("error") or "Returned 0 rows — relax filters or verify property/relationship names.",
            }
            for a in targets
        ]
    else:
        sub_query_specs = [
            {"sub_query": sq, "previous_cypher": None, "previous_error": None}
            for sq in (state.get("sub_queries") or [state["user_query"]])
        ]

    generated: List[Dict[str, Any]] = []
    for spec in sub_query_specs:
        feedback_block = ""
        if spec["previous_cypher"]:
            feedback_block = (
                f"\nPREVIOUS ATTEMPT FAILED / RETURNED EMPTY:\n"
                f"Previous Cypher:\n{spec['previous_cypher']}\n"
                f"Error / Feedback:\n{spec['previous_error']}\n"
                f"Fix the Cypher query so it is valid, read-only, and returns relevant rows.\n"
            )

        prompt_messages = [
            SystemMessage(content=CYPHER_GEN_SYSTEM_PROMPT),
            HumanMessage(
                content=(
                    f"Resolved Entities from Neo4j:\n{entities_json}\n\n"
                    f"Manager Squad Context (if any):\n{squad_json}\n\n"
                    f"Sub-question to answer:\n{spec['sub_query']}\n"
                    f"{feedback_block}"
                )
            ),
        ]
        try:
            res: GeneratedCypher = await invoke_structured(
                GeneratedCypher,
                prompt_messages,
                tier="pro",
                temperature=0.0,
                config={"callbacks": _get_callbacks(config), "run_name": "cypher_generator_llm"},
            )
            cypher_text = res.cypher
        except Exception as exc:
            logger.warning("Structured Cypher parse failed, retrying as plain Cypher: %s", exc)
            plain_llm = get_chat_llm(tier="pro", temperature=0.0, disable_reasoning=True)
            plain_resp = await plain_llm.ainvoke(
                [
                    SystemMessage(
                        content=CYPHER_GEN_SYSTEM_PROMPT
                        + "\nReturn ONLY the raw Cypher query (no JSON, no explanation)."
                    ),
                    prompt_messages[1],
                ],
                config={"callbacks": _get_callbacks(config), "run_name": "cypher_generator_fallback"},
            )
            cypher_text = _extract_raw_cypher(_extract_text_content(plain_resp.content))

        generated.append(
            {
                "sub_query": spec["sub_query"],
                "cypher": cypher_text,
                "attempt_number": retry_count + 1,
            }
        )

    return {"pending_cypher_queries": generated}


async def cypher_executor_node(
    state: AgentState, config: Optional[RunnableConfig] = None
) -> Dict[str, Any]:
    """Node 6: Validate read-only safety + EXPLAIN syntax and execute Cypher against Neo4j."""
    neo4j = get_neo4j_client()
    retry_count = state.get("cypher_retry_count", 0)
    existing = [
        a for a in (state.get("cypher_attempts") or []) if not a.get("error") and a.get("rows")
    ]
    new_attempts: List[CypherAttempt] = []
    last_error: Optional[str] = None

    for item in state.get("pending_cypher_queries") or []:
        raw_cypher = item["cypher"]
        try:
            cleaned, rows = await neo4j.execute_read_only(raw_cypher, validate_explain=True)
            new_attempts.append(
                CypherAttempt(
                    sub_query=item["sub_query"],
                    cypher=cleaned,
                    rows=rows,
                    error=None,
                    attempt_number=item["attempt_number"],
                )
            )
            if not rows:
                last_error = f"Query for '{item['sub_query']}' returned 0 rows."
        except CypherSafetyError as exc:
            last_error = f"Safety violation: {exc}"
            new_attempts.append(
                CypherAttempt(
                    sub_query=item["sub_query"],
                    cypher=raw_cypher,
                    rows=[],
                    error=last_error,
                    attempt_number=item["attempt_number"],
                )
            )
        except Exception as exc:
            last_error = f"Neo4j execution error: {exc}"
            new_attempts.append(
                CypherAttempt(
                    sub_query=item["sub_query"],
                    cypher=raw_cypher,
                    rows=[],
                    error=last_error,
                    attempt_number=item["attempt_number"],
                )
            )

    all_attempts = existing + new_attempts
    return {
        "cypher_attempts": all_attempts,
        "cypher_retry_count": retry_count + 1,
        "last_cypher_error": last_error,
    }


async def synthesizer_node(
    state: AgentState, config: Optional[RunnableConfig] = None
) -> Dict[str, Any]:
    """Node 7: Synthesize retrieved graph rows, vector hits, and squad context into FPL advice."""
    llm = get_chat_llm(tier="pro", temperature=0.2)

    graph_context = [
        {
            "sub_query": a.get("sub_query"),
            "cypher": a.get("cypher"),
            "row_count": len(a.get("rows") or []),
            "rows": (a.get("rows") or [])[:25],
            "error": a.get("error"),
        }
        for a in (state.get("cypher_attempts") or [])
    ]

    context_payload = json.dumps(
        {
            "squad_context": state.get("squad_context"),
            "resolved_entities": state.get("resolved_entities") or [],
            "graph_results": graph_context,
            "semantic_vector_hits": state.get("vector_hits") or [],
        },
        indent=2,
    )

    response = await llm.ainvoke(
        [
            SystemMessage(content=SYNTHESIZER_SYSTEM_PROMPT),
            HumanMessage(
                content=(
                    f"User Question:\n{state['user_query']}\n\n"
                    f"Retrieved Knowledge Graph Context:\n{context_payload}"
                )
            ),
        ],
        config={"callbacks": _get_callbacks(config), "run_name": "synthesizer_llm"},
    )
    draft = _extract_text_content(response.content)
    return {"draft_answer": draft}


async def output_guard_node(
    state: AgentState, config: Optional[RunnableConfig] = None
) -> Dict[str, Any]:
    """Node 8: Output Guardrail Agent — blocks prompt leaks & indirect injection."""
    draft = state.get("draft_answer", "")
    verdict = await run_output_guardrail(
        state.get("user_query", ""), draft, callbacks=_get_callbacks(config)
    )
    trace_id = state.get("trace_id")
    if trace_id:
        log_trace_score(
            trace_id,
            "output_guard_safe",
            1.0 if verdict.get("allowed", True) else 0.0,
            comment=f"{verdict.get('risk_category')}: {verdict.get('reason')}",
        )

    final_answer = draft if verdict.get("allowed", True) else SAFE_OUTPUT_FALLBACK
    return {
        "output_guard": verdict,
        "final_answer": final_answer,
        "messages": [AIMessage(content=final_answer)],
    }
