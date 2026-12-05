"""Claim-level grounding for Ask the Firm and the Assistant.

``verify``  — decides, per displayed sentence, whether its cited text supports it
``compose`` — rewrites the answer from those verdicts (verified spans, removals)

The verifier runs on a different model from the answer generator, so one model's blind
spot is not both written and approved.
"""
from __future__ import annotations

from typing import Any

from app.grounding.compose import Grounded, ground_answer
from app.grounding.verify import Claim, Source, Span, verify_claims

__all__ = ["Claim", "Grounded", "Source", "Span", "ground_answer", "verifier_llm", "verifier_llms", "verify_claims"]


def verifier_llms() -> list:
    """The configured verifiers: the first supplies spans, the rest can only veto."""
    from app.config import settings

    extra = [m.strip() for m in (settings.grounding_consensus_models or "").split(",") if m.strip()]
    return [verifier_llm()] + [verifier_llm(m) for m in extra if m != settings.grounding_verifier_model]


def _firm_verifier() -> str | None:
    """The firm's default verifier from its approved models (plan 38), if it set one."""
    try:
        from app.db.connection import connect
        from app.llm import approved

        with connect() as conn:
            return approved.default_for(conn, "verifier")
    except Exception:  # no firm context or table yet: the configured verifier
        return None


def verifier_llm(model: str | None = None, timeout: float = 90.0):
    """A JSON-mode, temperature-0 call to the configured verifier model on Azure.

    Keep it on a different deployment from the answer writer.
    """
    from app.config import settings
    from app.llm.azure_openai_client import chat_complete as azure_chat

    chosen = model or _firm_verifier() or settings.grounding_verifier_model

    def call(messages: list[dict[str, Any]]) -> str:
        result = azure_chat(
            messages, model=chosen, temperature=0.0, max_tokens=6000,
            json_mode=True, timeout=timeout,
        )
        return str(result.get("content") or "")

    return call
