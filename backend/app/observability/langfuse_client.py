from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

_langfuse_client: Optional[Any] = None


def get_langfuse_client(settings: Optional[Settings] = None) -> Optional[Any]:
    """Return a singleton Langfuse client or None when disabled."""
    global _langfuse_client
    cfg = settings or get_settings()
    if not cfg.langfuse_enabled:
        return None
    if _langfuse_client is None:
        try:
            from langfuse import Langfuse

            _langfuse_client = Langfuse(
                public_key=cfg.langfuse_public_key,
                secret_key=cfg.langfuse_secret_key,
                host=cfg.langfuse_host,
            )
        except Exception as exc:
            logger.warning("Failed to initialize Langfuse client: %s", exc)
            return None
    return _langfuse_client


class LangfuseTraceCallbackHandler(BaseCallbackHandler):
    """LangChain 1.x compatible Langfuse callback handler for LangGraph nodes & LLM generations."""

    def __init__(
        self,
        client: Any,
        trace_id: Optional[str] = None,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        trace_name: str = "fpl-graphrag-chat",
        tags: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__()
        self._client = client
        self._trace = client.trace(
            id=trace_id,
            name=trace_name,
            session_id=session_id,
            user_id=user_id,
            tags=tags or ["fpl-graphrag"],
            metadata=metadata or {},
        )
        self._runs: Dict[str, Any] = {}

    def _parent(self, parent_run_id: Optional[UUID]) -> Any:
        if parent_run_id and str(parent_run_id) in self._runs:
            return self._runs[str(parent_run_id)]
        return self._trace

    def on_chain_start(
        self,
        serialized: Optional[Dict[str, Any]],
        inputs: Dict[str, Any],
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        tags: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        name: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        try:
            span_name = name or (serialized or {}).get("name") or "chain"
            span = self._parent(parent_run_id).span(
                name=span_name,
                input=_safe_preview(inputs),
                metadata=metadata or {},
            )
            self._runs[str(run_id)] = span
        except Exception as exc:
            logger.debug("Langfuse on_chain_start skipped: %s", exc)

    def on_chain_end(
        self,
        outputs: Dict[str, Any],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        span = self._runs.pop(str(run_id), None)
        if span is not None:
            try:
                span.end(output=_safe_preview(outputs))
                if not self._runs:
                    self._trace.update(output=_safe_preview(outputs))
                    self._client.flush()
            except Exception as exc:
                logger.debug("Langfuse on_chain_end skipped: %s", exc)

    def on_chain_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        span = self._runs.pop(str(run_id), None)
        if span is not None:
            try:
                span.end(level="ERROR", status_message=str(error))
                self._client.flush()
            except Exception:
                pass

    def on_chat_model_start(
        self,
        serialized: Optional[Dict[str, Any]],
        messages: List[List[Any]],
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        invocation_params: Optional[Dict[str, Any]] = None,
        name: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        try:
            model_name = (
                (invocation_params or {}).get("model")
                or (invocation_params or {}).get("model_name")
                or (serialized or {}).get("kwargs", {}).get("model")
                or name
                or "gemini"
            )
            gen = self._parent(parent_run_id).generation(
                name=name or model_name,
                model=str(model_name),
                input=_safe_preview(
                    [
                        [
                            {"role": getattr(m, "type", "msg"), "content": str(getattr(m, "content", m))[:2000]}
                            for m in batch
                        ]
                        for batch in messages
                    ]
                ),
            )
            self._runs[str(run_id)] = gen
        except Exception as exc:
            logger.debug("Langfuse on_chat_model_start skipped: %s", exc)

    def on_llm_end(
        self,
        response: LLMResult,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        gen = self._runs.pop(str(run_id), None)
        if gen is None:
            return
        try:
            output_text = ""
            usage: Optional[Dict[str, int]] = None
            if response.generations and response.generations[0]:
                first = response.generations[0][0]
                output_text = getattr(first, "text", "") or str(
                    getattr(getattr(first, "message", None), "content", "")
                )
                msg = getattr(first, "message", None)
                meta = getattr(msg, "usage_metadata", None) if msg else None
                if isinstance(meta, dict):
                    usage = {
                        "input": int(meta.get("input_tokens", 0)),
                        "output": int(meta.get("output_tokens", 0)),
                        "total": int(meta.get("total_tokens", 0)),
                    }
            gen.end(output=output_text[:4000], usage=usage)
        except Exception as exc:
            logger.debug("Langfuse on_llm_end skipped: %s", exc)

    def on_llm_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        gen = self._runs.pop(str(run_id), None)
        if gen is not None:
            try:
                gen.end(level="ERROR", status_message=str(error))
            except Exception:
                pass


def _safe_preview(obj: Any, max_len: int = 3000) -> Any:
    """Keep trace payloads compact and JSON-serializable."""
    if isinstance(obj, str):
        return obj[:max_len]
    if isinstance(obj, dict):
        return {
            str(k): _safe_preview(v, max_len=1500)
            for k, v in list(obj.items())[:25]
            if k != "embedding"
        }
    if isinstance(obj, list):
        return [_safe_preview(v, max_len=1000) for v in obj[:20]]
    if isinstance(obj, (int, float, bool)) or obj is None:
        return obj
    return str(obj)[:max_len]


def create_langfuse_callback(
    trace_id: Optional[str] = None,
    session_id: Optional[str] = None,
    user_id: Optional[str] = None,
    tags: Optional[List[str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
    trace_name: str = "fpl-graphrag-chat",
) -> Optional[BaseCallbackHandler]:
    """Create a LangChain 1.x compatible Langfuse callback handler for a single run."""
    client = get_langfuse_client()
    if client is None:
        return None
    try:
        return LangfuseTraceCallbackHandler(
            client=client,
            trace_id=trace_id,
            session_id=session_id,
            user_id=user_id,
            trace_name=trace_name,
            tags=tags,
            metadata=metadata,
        )
    except Exception as exc:
        logger.warning("Failed to create Langfuse callback handler: %s", exc)
        return None


def flush_langfuse() -> None:
    """Flush any pending Langfuse traces/scores immediately."""
    client = get_langfuse_client()
    if client is not None:
        try:
            client.flush()
        except Exception as exc:
            logger.debug("Langfuse flush failed: %s", exc)


def check_langfuse_auth() -> bool:
    """Verify Langfuse host + public/secret keys actually authenticate."""
    client = get_langfuse_client()
    if client is None:
        return False
    try:
        return bool(client.auth_check())
    except Exception as exc:
        logger.warning("Langfuse auth_check failed: %s", exc)
        return False


def log_trace_score(
    trace_id: str,
    name: str,
    value: float,
    comment: Optional[str] = None,
) -> bool:
    """Attach a numeric/boolean score to a Langfuse trace (e.g. guardrail or user feedback)."""
    client = get_langfuse_client()
    if client is None or not trace_id:
        return False
    try:
        client.score(trace_id=trace_id, name=name, value=value, comment=comment)
        client.flush()
        return True
    except Exception as exc:
        logger.warning("Failed to log Langfuse score %s on %s: %s", name, trace_id, exc)
        return False
