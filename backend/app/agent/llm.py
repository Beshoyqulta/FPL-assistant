from __future__ import annotations

from typing import Any, Literal, Optional

from app.config import Settings, get_settings


def has_llm_credentials(settings: Optional[Settings] = None) -> bool:
    """Return True if the active LLM provider has an API key/token configured."""
    cfg = settings or get_settings()
    if cfg.llm_provider.lower() == "huggingface":
        return bool(cfg.hf_token and not cfg.hf_token.startswith("your-"))
    return bool(cfg.google_api_key and not cfg.google_api_key.startswith("your-"))


def get_chat_llm(
    tier: Literal["fast", "pro"] = "fast",
    temperature: float = 0.0,
    settings: Optional[Settings] = None,
) -> Any:
    """Return a LangChain ChatModel for either Google Gemini or Hugging Face Inference."""
    cfg = settings or get_settings()
    provider = cfg.llm_provider.lower().strip()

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
