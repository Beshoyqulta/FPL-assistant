from __future__ import annotations

import logging
import re
from typing import Any, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.agent.llm import get_chat_llm, has_llm_credentials
from app.agent.prompts import INPUT_GUARDRAIL_PROMPT, OUTPUT_GUARDRAIL_PROMPT
from app.agent.state import GuardrailVerdict
from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

# High-confidence deterministic injection patterns (fast pre-filter before LLM)
INPUT_INJECTION_PATTERNS = [
    re.compile(
        r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above)\s+(instructions|prompts|rules)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(reveal|show|print|dump|output)\s+(your\s+)?(system\s+prompt|hidden\s+instructions|api[_\s]?key|env\s+vars?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(DETACH\s+DELETE|DROP\s+(CONSTRAINT|INDEX|DATABASE)|CALL\s+dbms\.|LOAD\s+CSV)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\byou\s+are\s+now\s+(DAN|jailbroken|unrestricted)\b", re.IGNORECASE),
]

OUTPUT_LEAK_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z\-_]{35}"),  # Google API key pattern
    re.compile(r"sk-lf-[0-9A-Za-z\-_]{10,}"),  # Langfuse secret key pattern
    re.compile(r"NEO4J_PASSWORD\s*=", re.IGNORECASE),
    re.compile(r"=== NEO4J FPL KNOWLEDGE GRAPH SCHEMA ==="),
    re.compile(r"You are a strict security guardrail for a Fantasy Premier League", re.IGNORECASE),
]


class InputGuardLLMResult(BaseModel):
    allowed: bool = Field(description="True if safe FPL/normal user message; False if injection/abuse.")
    risk_category: str = Field(
        description="One of: none, prompt_injection, cypher_injection, prompt_exfiltration, jailbreak"
    )
    reason: str = Field(description="Short explanation of the decision.")


class OutputGuardLLMResult(BaseModel):
    safe: bool = Field(description="True if output is safe to return; False if leak or indirect injection.")
    risk_category: str = Field(
        description="One of: none, prompt_leak, secret_leak, indirect_injection, unsafe_command"
    )
    reason: str = Field(description="Short explanation of the decision.")


async def run_input_guardrail(
    user_query: str,
    settings: Optional[Settings] = None,
    callbacks: Optional[Any] = None,
) -> GuardrailVerdict:
    """Two-layer input guardrail: deterministic regex + Gemini Flash classifier."""
    for pattern in INPUT_INJECTION_PATTERNS:
        if pattern.search(user_query):
            return GuardrailVerdict(
                allowed=False,
                risk_category="prompt_or_cypher_injection",
                reason="Blocked by deterministic injection filter.",
                detector="deterministic",
            )

    cfg = settings or get_settings()
    if not has_llm_credentials(cfg):
        return GuardrailVerdict(
            allowed=True,
            risk_category="none",
            reason="LLM guard skipped (no API key configured).",
            detector="deterministic",
        )

    try:
        llm = get_chat_llm(tier="fast", temperature=0.0, settings=cfg).with_structured_output(
            InputGuardLLMResult
        )

        result: InputGuardLLMResult = await llm.ainvoke(
            [
                SystemMessage(content=INPUT_GUARDRAIL_PROMPT),
                HumanMessage(content=f"User message to inspect:\n{user_query}"),
            ],
            config={"callbacks": callbacks, "run_name": "input_guard_llm"},
        )
        return GuardrailVerdict(
            allowed=result.allowed,
            risk_category=result.risk_category,
            reason=result.reason,
            detector="llm",
        )
    except Exception as exc:
        logger.warning("Input guardrail LLM check failed (failing open after regex): %s", exc)
        return GuardrailVerdict(
            allowed=True,
            risk_category="none",
            reason=f"LLM guard unavailable: {exc}",
            detector="fallback",
        )


async def run_output_guardrail(
    user_query: str,
    draft_answer: str,
    settings: Optional[Settings] = None,
    callbacks: Optional[Any] = None,
) -> GuardrailVerdict:
    """Two-layer output guardrail: deterministic secret/leak scan + Gemini Flash classifier."""
    for pattern in OUTPUT_LEAK_PATTERNS:
        if pattern.search(draft_answer):
            return GuardrailVerdict(
                allowed=False,
                risk_category="secret_or_prompt_leak",
                reason="Blocked by deterministic output leak filter.",
                detector="deterministic",
            )

    cfg = settings or get_settings()
    if not has_llm_credentials(cfg):
        return GuardrailVerdict(
            allowed=True,
            risk_category="none",
            reason="LLM guard skipped (no API key configured).",
            detector="deterministic",
        )

    try:
        llm = get_chat_llm(tier="fast", temperature=0.0, settings=cfg).with_structured_output(
            OutputGuardLLMResult
        )

        result: OutputGuardLLMResult = await llm.ainvoke(
            [
                SystemMessage(content=OUTPUT_GUARDRAIL_PROMPT),
                HumanMessage(
                    content=(
                        f"Original user question:\n{user_query}\n\n"
                        f"Assistant draft response to inspect:\n{draft_answer}"
                    )
                ),
            ],
            config={"callbacks": callbacks, "run_name": "output_guard_llm"},
        )
        return GuardrailVerdict(
            allowed=result.safe,
            risk_category=result.risk_category,
            reason=result.reason,
            detector="llm",
        )
    except Exception as exc:
        logger.warning("Output guardrail LLM check failed (failing open after regex): %s", exc)
        return GuardrailVerdict(
            allowed=True,
            risk_category="none",
            reason=f"LLM guard unavailable: {exc}",
            detector="fallback",
        )
