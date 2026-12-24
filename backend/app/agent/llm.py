from __future__ import annotations

import json
import logging
import re
from typing import Any, List, Literal, Optional, Type, TypeVar

from langchain_core.messages import BaseMessage, SystemMessage
from pydantic import BaseModel

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


def has_llm_credentials(settings: Optional[Settings] = None) -> bool:
    """Return True if the active LLM provider has an API key/token configured."""
    cfg = settings or get_settings()
    provider = cfg.llm_provider.lower().strip()
    if provider == "openrouter":
        return bool(cfg.openrouter_api_key and not cfg.openrouter_api_key.startswith("your-"))
    if provider == "huggingface":
        return bool(cfg.hf_token and not cfg.hf_token.startswith("your-"))
    return bool(cfg.google_api_key and not cfg.google_api_key.startswith("your-"))


def get_chat_llm(
    tier: Literal["fast", "pro"] = "fast",
    temperature: float = 0.0,
    settings: Optional[Settings] = None,
    disable_reasoning: bool = False,
) -> Any:
    """Return a LangChain ChatModel for OpenRouter, Google Gemini, or Hugging Face."""
    cfg = settings or get_settings()
    provider = cfg.llm_provider.lower().strip()

    if provider == "openrouter":
        from langchain_openrouter import ChatOpenRouter

        model_name = (
            cfg.openrouter_model_pro if tier == "pro" else cfg.openrouter_model_fast
        )
        reasoning_cfg = (
            {"enabled": False}
            if (disable_reasoning or tier == "fast")
            else {"effort": "low"}
        )
        return ChatOpenRouter(
            model=model_name,
            api_key=cfg.openrouter_api_key or None,
            temperature=temperature,
            max_tokens=4096,
            max_retries=2,
            reasoning=reasoning_cfg,
        )

    if provider == "huggingface":
        from langchain_huggingface import ChatHuggingFace, HuggingFaceEndpoint

        repo_id = cfg.hf_model_pro if tier == "pro" else cfg.hf_model_fast
        endpoint = HuggingFaceEndpoint(
            repo_id=repo_id,
            task="text-generation",
            huggingfacehub_api_token=cfg.hf_token,
            temperature=max(temperature, 0.01),
            max_new_tokens=2048,
        )
        return ChatHuggingFace(llm=endpoint)

    from langchain_google_genai import ChatGoogleGenerativeAI

    model_name = cfg.gemini_model_pro if tier == "pro" else cfg.gemini_model_fast
    return ChatGoogleGenerativeAI(
        model=model_name,
        google_api_key=cfg.google_api_key,
        temperature=temperature,
    )


def _extract_json_object(raw_text: str) -> str:
    """Extract the first JSON object from an LLM text response."""
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _compact_schema_hint(schema_cls: Type[BaseModel]) -> str:
    """Build a compact JSON key/type hint (much easier for small 1.7B models than full JSON Schema)."""
    props = schema_cls.model_json_schema().get("properties", {})
    compact = {}
    for field_name, meta in props.items():
        ftype = meta.get("type")
        if not ftype and "anyOf" in meta:
            types = [t.get("type") for t in meta["anyOf"] if t.get("type")]
            ftype = " | ".join(types)
        if ftype == "array":
            item_t = (meta.get("items") or {}).get("type", "string")
            compact[field_name] = [item_t]
        else:
            compact[field_name] = ftype or "string"
    return json.dumps(compact)


async def invoke_structured(
    schema_cls: Type[T],
    messages: List[BaseMessage],
    tier: Literal["fast", "pro"] = "fast",
    temperature: float = 0.0,
    config: Optional[dict] = None,
    settings: Optional[Settings] = None,
) -> T:
    """Invoke the active LLM and parse into a Pydantic schema (with fast->pro fallback on empty/bad JSON)."""
    cfg = settings or get_settings()
    provider = cfg.llm_provider.lower().strip()

    if provider == "gemini":
        llm = get_chat_llm(tier=tier, temperature=temperature, settings=cfg)
        structured = llm.with_structured_output(schema_cls)
        return await structured.ainvoke(messages, config=config)

    # OpenRouter / Hugging Face: compact JSON instruction + automatic fast->pro fallback
    compact_hint = _compact_schema_hint(schema_cls)
    json_instruction = (
        "\n\nRespond with ONLY a single valid JSON object (no markdown fences, no extra text) "
        f"using these exact keys and types: {compact_hint}"
    )

    patched_messages: List[BaseMessage] = list(messages)
    if patched_messages and isinstance(patched_messages[0], SystemMessage):
        patched_messages[0] = SystemMessage(
            content=f"{patched_messages[0].content}{json_instruction}"
        )
    else:
        patched_messages.insert(0, SystemMessage(content=json_instruction.strip()))

    tiers_to_try: List[Literal["fast", "pro"]] = (
        ["fast", "pro"] if tier == "fast" else ["pro", "pro"]
    )
    last_exc: Optional[Exception] = None
    for idx, active_tier in enumerate(tiers_to_try):
        try:
            llm = get_chat_llm(
                tier=active_tier,
                temperature=temperature,
                settings=cfg,
                disable_reasoning=True,
            )
            response = await llm.ainvoke(patched_messages, config=config)
            raw = response.content if isinstance(response.content, str) else str(response.content)
            json_str = _extract_json_object(raw)
            if not json_str or not json_str.startswith("{"):
                raise ValueError(f"Model did not return a JSON object: {raw[:120]!r}")
            return schema_cls.model_validate_json(json_str)
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "Structured parse failed on tier=%s (attempt %d/%d): %s",
                active_tier,
                idx + 1,
                len(tiers_to_try),
                exc,
            )

    raise last_exc or RuntimeError("Structured LLM call failed.")
