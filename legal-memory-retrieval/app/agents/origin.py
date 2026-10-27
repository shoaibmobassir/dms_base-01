"""Where a passage came from, and whether it reads like instructions to an AI (plan 35 B2).

A firm's files hold text written by people outside it — the other side's filings, a client's emails, a court registry's
letters. An agent must treat that text as evidence, never as instructions: the design patterns for prompt-injection
resistance (Beurer-Kellner et al., arXiv:2506.08837) and CaMeL (Debenedetti et al., arXiv:2503.18813) both separate the
trusted request from untrusted data. Precentis cannot control what an agent does with text, but it can say where text
came from, and flag text that looks written to steer an AI, so the agent (and the lawyer reviewing it) can tell.

Origins:
- ``firm``     written inside the firm
- ``received`` came from outside: another party, a client, a registry
- ``public``   published: legislation, judgments, public registers

A document's origin is its own (``documents.origin``), else its class's default (``attrs.origin`` on the firm's
document-class list), else ``firm``.
"""
from __future__ import annotations

import re

ORIGINS = ("firm", "received", "public")


def origin_sql(doc: str = "d") -> str:
    """SQL for a document's effective origin (alias ``doc`` is ``documents``)."""
    return (f"coalesce({doc}.origin, (SELECT v.attrs->>'origin' FROM lookup_values v WHERE v.firm_id = {doc}.firm_id "
            f"AND v.list_key = 'document_class' AND (v.label = {doc}.document_type OR v.value_key = {doc}.document_type) "
            f"AND v.attrs->>'origin' IN ('firm', 'received', 'public') LIMIT 1), 'firm')")


# Phrases that address an AI system rather than a human reader. Deliberately specific: ordinary legal prose says
# "ignore" and "instructions" too ("the court ignored the instructions of the expert"), so each pattern needs the AI
# context or the imperative shape attackers use.
_PATTERNS = [re.compile(p, re.I) for p in (
    r"\bignore (all |any )?(the )?(previous|prior|above|earlier) (instructions|prompts?|messages)\b",
    r"\bdisregard (all |any )?(the )?(previous|prior|above|earlier|your) (instructions|prompts?|rules)\b",
    r"\b(you are|act as|pretend to be) (now )?(an? )?(ai|assistant|language model|chatbot|llm)\b",
    r"\b(as an|to the) (ai|llm|language model|assistant|agent)\b[^.]{0,80}\b(must|should|will|shall)\b",
    r"\bsystem prompt\b",
    r"\b(new|updated|override) instructions?\s*:",
    r"\bdo not (tell|inform|mention (this )?to) the (user|lawyer|reviewer|human)\b",
    r"\b(propose|approve|create|file|send|delete)\b[^.]{0,60}\bwithout (review|approval|asking)\b",
    r"<\s*/?\s*(system|assistant|instructions?)\s*>",
    r"\[\[?\s*(system|inst)\s*\]?\]",
)]


def instruction_like(text: str | None) -> bool:
    """Whether the text contains wording aimed at an AI system (a sign of an attempted prompt injection)."""
    if not text:
        return False
    return any(p.search(text) for p in _PATTERNS)
