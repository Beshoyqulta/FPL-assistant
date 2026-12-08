from __future__ import annotations

import json
import logging
import uuid
from typing import Any, AsyncIterator, Dict, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from app.agent.graph import get_agent_runtime
from app.agent.prompts import PROMPT_VERSION
from app.observability.langfuse_client import create_langfuse_callback, flush_langfuse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    thread_id: Optional[str] = None
    manager_id: Optional[int] = None


def _sse_event(event: str, data: Dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _build_inspector_payload(state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "input_guard": state.get("input_guard"),
        "output_guard": state.get("output_guard"),
        "resolved_entities": state.get("resolved_entities") or [],
        "vector_hits": state.get("vector_hits") or [],
        "cypher_attempts": state.get("cypher_attempts") or [],
        "cypher_retry_count": state.get("cypher_retry_count", 0),
    }


@router.post("/stream")
async def chat_stream(req: ChatRequest) -> StreamingResponse:
    runtime = get_agent_runtime()
    if runtime.graph is None:
        await runtime.startup()

    thread_id = req.thread_id or str(uuid.uuid4())
    trace_id = str(uuid.uuid4())

    cb = create_langfuse_callback(
        trace_id=trace_id,
        session_id=thread_id,
        user_id=str(req.manager_id) if req.manager_id else None,
        tags=["chat", PROMPT_VERSION],
        metadata={"manager_id": req.manager_id},
    )

    config: Dict[str, Any] = {
        "configurable": {"thread_id": thread_id},
        "callbacks": [cb] if cb else [],
    }
    initial_state = {
        "messages": [HumanMessage(content=req.message)],
        "user_query": req.message,
        "manager_id": req.manager_id,
        "trace_id": trace_id,
    }

    async def event_generator() -> AsyncIterator[str]:
        merged_state: Dict[str, Any] = {}
        try:
            yield _sse_event("meta", {"thread_id": thread_id, "trace_id": trace_id})
            async for chunk in runtime.graph.astream(
                initial_state, config=config, stream_mode="updates"
            ):
                for node_name, update in chunk.items():
                    if isinstance(update, dict):
                        merged_state.update(update)
                    yield _sse_event(
                        "step",
                        {
                            "node": node_name,
                            "status": "completed",
                            "inspector": _build_inspector_payload(merged_state),
                        },
                    )

            yield _sse_event(
                "final",
                {
                    "thread_id": thread_id,
                    "trace_id": trace_id,
                    "answer": merged_state.get("final_answer", ""),
                    "inspector": _build_inspector_payload(merged_state),
                },
            )
        except Exception as exc:
            logger.exception("Error streaming chat response")
            yield _sse_event("error", {"detail": str(exc), "trace_id": trace_id})
        finally:
            flush_langfuse()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("")
async def chat_sync(req: ChatRequest) -> Dict[str, Any]:
    runtime = get_agent_runtime()
    if runtime.graph is None:
        await runtime.startup()

    thread_id = req.thread_id or str(uuid.uuid4())
    trace_id = str(uuid.uuid4())
    cb = create_langfuse_callback(
        trace_id=trace_id,
        session_id=thread_id,
        user_id=str(req.manager_id) if req.manager_id else None,
        tags=["chat", PROMPT_VERSION],
    )

    try:
        state = await runtime.graph.ainvoke(
            {
                "messages": [HumanMessage(content=req.message)],
                "user_query": req.message,
                "manager_id": req.manager_id,
                "trace_id": trace_id,
            },
            config={
                "configurable": {"thread_id": thread_id},
                "callbacks": [cb] if cb else [],
            },
        )
    finally:
        flush_langfuse()
    return {
        "thread_id": thread_id,
        "trace_id": trace_id,
        "answer": state.get("final_answer", ""),
        "inspector": _build_inspector_payload(state),
    }
