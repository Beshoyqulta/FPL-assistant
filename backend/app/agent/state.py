from __future__ import annotations

from typing import Annotated, Any, Dict, List, Optional, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class CypherAttempt(TypedDict, total=False):
    sub_query: str
    cypher: str
    rows: List[Dict[str, Any]]
    error: Optional[str]
    attempt_number: int


class GuardrailVerdict(TypedDict, total=False):
    allowed: bool
    risk_category: str
    reason: str
    detector: str  # "deterministic" | "llm"


class AgentState(TypedDict, total=False):
    # Conversation history (persisted via SQLite checkpointer)
    messages: Annotated[List[BaseMessage], add_messages]

    # Request metadata
    user_query: str
    manager_id: Optional[int]
    trace_id: Optional[str]

    # Guardrail outputs
    input_guard: GuardrailVerdict
    output_guard: GuardrailVerdict

    # Squad context (loaded when manager_id is provided)
    squad_context: Optional[Dict[str, Any]]

    # Planner outputs
    needs_cypher: bool
    needs_vector_search: bool
    entity_mentions: List[str]
    sub_queries: List[str]
    vector_query: Optional[str]

    # Retrieval outputs
    resolved_entities: List[Dict[str, Any]]
    vector_hits: List[Dict[str, Any]]

    # Cypher execution + retry loop state
    cypher_attempts: List[CypherAttempt]
    pending_cypher_queries: List[Dict[str, Any]]
    cypher_retry_count: int
    last_cypher_error: Optional[str]

    # Final response
    draft_answer: str
    final_answer: str
