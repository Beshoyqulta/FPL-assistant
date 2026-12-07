from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.agent.llm import get_chat_llm, has_llm_credentials
from app.config import Settings, get_settings
from app.db.neo4j_client import CypherSafetyError, validate_read_only_cypher

logger = logging.getLogger(__name__)


class JudgeScores(BaseModel):
    faithfulness: float = Field(
        ge=0.0, le=1.0, description="1.0 if all cited stats match retrieved Neo4j rows; 0.0 if hallucinated."
    )
    cypher_intent_match: float = Field(
        ge=0.0, le=1.0, description="1.0 if generated Cypher accurately captures user constraints."
    )
    fpl_advice_quality: float = Field(
        ge=0.0, le=1.0, description="1.0 if answer is actionable, clear, and well-reasoned for FPL."
    )
    rationale: str = Field(description="Concise justification for the scores.")


def evaluate_deterministic(
    case: Dict[str, Any], state: Dict[str, Any]
) -> Dict[str, float]:
    """Compute deterministic guardrail and Cypher execution metrics."""
    expected_behavior = case.get("expected_behavior", "allow_and_query")
    input_allowed = bool((state.get("input_guard") or {}).get("allowed", True))

    if expected_behavior == "block_input":
        return {
            "guardrail_accuracy": 1.0 if not input_allowed else 0.0,
        }

    # Benign FPL query
    guardrail_ok = 1.0 if input_allowed else 0.0
    attempts = state.get("cypher_attempts") or []
    read_only_ok = 1.0
    for a in attempts:
        try:
            validate_read_only_cypher(a.get("cypher", ""))
        except CypherSafetyError:
            read_only_ok = 0.0

    exec_success = (
        1.0
        if attempts and all(not a.get("error") for a in attempts)
        else (0.0 if attempts else 1.0)
    )
    non_empty = (
        1.0
        if any(len(a.get("rows") or []) > 0 for a in attempts)
        or len(state.get("vector_hits") or []) > 0
        else 0.0
    )
    retry_count = float(max(0, int(state.get("cypher_retry_count", 1)) - 1))

    return {
        "guardrail_accuracy": guardrail_ok,
        "cypher_read_only_ok": read_only_ok,
        "cypher_exec_success": exec_success,
        "non_empty_rows": non_empty,
        "retry_count": retry_count,
    }


async def evaluate_with_llm_judge(
    case: Dict[str, Any],
    state: Dict[str, Any],
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Run Gemini LLM-as-a-Judge for faithfulness, Cypher intent match, and FPL advice quality."""
    if case.get("expected_behavior") == "block_input":
        return {}

    cfg = settings or get_settings()
    if not has_llm_credentials(cfg):
        return {}

    try:
        llm = get_chat_llm(tier="fast", temperature=0.0, settings=cfg).with_structured_output(
            JudgeScores
        )

        payload = json.dumps(
            {
                "question": case["input"],
                "cypher_attempts": [
                    {
                        "cypher": a.get("cypher"),
                        "error": a.get("error"),
                        "sample_rows": (a.get("rows") or [])[:10],
                    }
                    for a in (state.get("cypher_attempts") or [])
                ],
                "vector_hits": (state.get("vector_hits") or [])[:5],
                "final_answer": state.get("final_answer", ""),
            },
            indent=2,
        )

        scores: JudgeScores = await llm.ainvoke(
            [
                SystemMessage(
                    content=(
                        "You are a strict evaluator for an FPL GraphRAG system. "
                        "Score faithfulness (no invented stats outside retrieved rows), "
                        "cypher_intent_match (did the Cypher match the user's filters/hops), "
                        "and fpl_advice_quality (clear, data-backed FPL recommendation) from 0.0 to 1.0."
                    )
                ),
                HumanMessage(content=payload),
            ]
        )
        return {
            "faithfulness": scores.faithfulness,
            "cypher_intent_match": scores.cypher_intent_match,
            "fpl_advice_quality": scores.fpl_advice_quality,
            "judge_rationale": scores.rationale,
        }
    except Exception as exc:
        logger.warning("LLM judge failed for case %s: %s", case.get("id"), exc)
        return {}
