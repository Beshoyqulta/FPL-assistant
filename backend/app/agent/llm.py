from __future__ import annotations

import json
import re
from typing import Any, List, Literal, Optional, Type, TypeVar

from langchain_core.messages import BaseMessage, SystemMessage
from pydantic import BaseModel

from app.config import Settings, get_settings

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
) -> Any:
    """Return a LangChain ChatModel for OpenRouter, Google Gemini, or Hugging Face."""
    cfg = settings or get_settings()
    provider = cfg.llm_provider.lower().strip()

    if provider == "openrouter":
        from langchain_openrouter import ChatOpenRouter

        model_name = (
            cfg.openrouter_model_pro if tier == "pro" else cfg.openrouter_model_fast
        )
        return ChatOpenRouter(
            model=model_name,
            api_key=cfg.openrouter_api_key or None,
            temperature=temperature,
            max_tokens=2048,
            max_retries=2,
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


async def invoke_structured(
    schema_cls: Type[T],
    messages: List[BaseMessage],
    tier: Literal["fast", "pro"] = "fast",
    temperature: float = 0.0,
    config: Optional[dict] = None,
    settings: Optional[Settings] = None,
) -> T:
    """Invoke the active LLM and parse into a Pydantic schema (works on OpenRouter, Gemini & HF)."""
    cfg = settings or get_settings()
    provider = cfg.llm_provider.lower().strip()
    llm = get_chat_llm(tier=tier, temperature=temperature, settings=cfg)

    if provider == "gemini":
        structured = llm.with_structured_output(schema_cls)
        return await structured.ainvoke(messages, config=config)

    # OpenRouter / Hugging Face: prompt with JSON schema + validate with Pydantic
    schema_json = json.dumps(schema_cls.model_json_schema(), indent=2)
    json_instruction = (
        "\n\nIMPORTANT: Respond with ONLY a single valid JSON object (no markdown fences, "
        "no extra commentary) that strictly conforms to this JSON schema:\n"
        f"{schema_json}"
    )

    patched_messages: List[BaseMessage] = list(messages)
    if patched_messages and isinstance(patched_messages[0], SystemMessage):
        patched_messages[0] = SystemMessage(
            content=f"{patched_messages[0].content}{json_instruction}"
        )
    else:
        patched_messages.insert(0, SystemMessage(content=json_instruction.strip()))

    response = await llm.ainvoke(patched_messages, config=config)
    raw = response.content if isinstance(response.content, str) else str(response.content)
    json_str = _extract_json_object(raw)
    return schema_cls.model_validate_json(json_str)
