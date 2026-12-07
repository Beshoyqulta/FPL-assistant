from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import aiosqlite
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph

from app.agent.nodes import (
    cypher_executor_node,
    cypher_generator_node,
    entity_resolver_node,
    input_guard_node,
    output_guard_node,
    planner_node,
    squad_loader_node,
    synthesizer_node,
)
from app.agent.state import AgentState
from app.config import get_settings


def _route_after_input_guard(state: AgentState) -> str:
    verdict = state.get("input_guard") or {}
    if not verdict.get("allowed", True):
        return END
    return "squad_loader"


def _route_after_entity_resolver(state: AgentState) -> str:
    needs_cypher = state.get("needs_cypher", True)
    vector_empty = not (state.get("vector_hits") or [])
    if (needs_cypher or vector_empty) and (
        state.get("sub_queries") or state.get("user_query")
    ):
        return "cypher_generator"
    return "synthesizer"


def _route_after_cypher_executor(state: AgentState) -> str:
    settings = get_settings()
    retries = state.get("cypher_retry_count", 0)
    attempts = state.get("cypher_attempts") or []
    has_failure = any(a.get("error") or not a.get("rows") for a in attempts)
    if has_failure and retries < settings.max_cypher_retries:
        return "cypher_generator"
    return "synthesizer"


def build_agent_graph(checkpointer: Optional[Any] = None) -> Any:
    """Compile the multi-node FPL GraphRAG LangGraph workflow."""
    workflow = StateGraph(AgentState)

    workflow.add_node("input_guard", input_guard_node)
    workflow.add_node("squad_loader", squad_loader_node)
    workflow.add_node("planner", planner_node)
    workflow.add_node("entity_resolver", entity_resolver_node)
    workflow.add_node("cypher_generator", cypher_generator_node)
    workflow.add_node("cypher_executor", cypher_executor_node)
    workflow.add_node("synthesizer", synthesizer_node)
    workflow.add_node("output_guard", output_guard_node)

    workflow.add_edge(START, "input_guard")
    workflow.add_conditional_edges(
        "input_guard",
        _route_after_input_guard,
        {"squad_loader": "squad_loader", END: END},
    )
    workflow.add_edge("squad_loader", "planner")
    workflow.add_edge("planner", "entity_resolver")
    workflow.add_conditional_edges(
        "entity_resolver",
        _route_after_entity_resolver,
        {"cypher_generator": "cypher_generator", "synthesizer": "synthesizer"},
    )
    workflow.add_edge("cypher_generator", "cypher_executor")
    workflow.add_conditional_edges(
        "cypher_executor",
        _route_after_cypher_executor,
        {"cypher_generator": "cypher_generator", "synthesizer": "synthesizer"},
    )
    workflow.add_edge("synthesizer", "output_guard")
    workflow.add_edge("output_guard", END)

    return workflow.compile(checkpointer=checkpointer)


class AgentRuntime:
    """Manages the SQLite checkpointer connection and compiled LangGraph instance."""

    def __init__(self) -> None:
        self._conn: Optional[aiosqlite.Connection] = None
        self._checkpointer: Optional[AsyncSqliteSaver] = None
        self.graph: Optional[Any] = None

    async def startup(self) -> Any:
        settings = get_settings()
        db_path = Path(settings.checkpoint_db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(str(db_path))
        self._checkpointer = AsyncSqliteSaver(self._conn)
        await self._checkpointer.setup()
        self.graph = build_agent_graph(checkpointer=self._checkpointer)
        return self.graph

    async def shutdown(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
            self._checkpointer = None
            self.graph = None


_runtime = AgentRuntime()


def get_agent_runtime() -> AgentRuntime:
    return _runtime
