"""Marks tool results that carry text written to steer an AI (plan 38: prompt-injection resistance).

Documents, web pages and records come from outside the request. When a passage in what a tool returns reads like
instructions to an AI (``app.agents.origin.instruction_like``), the result gains an ``instruction_like`` field: the
same notice the context API gives agents, and which documents it came from. The passage itself is not copied there:
outside text stays only inside its fenced field, so the flag can never carry an injection out of the fence.
"""
from __future__ import annotations

import re
from typing import Any

from app.agents.origin import INSTRUCTION_NOTICE, instruction_like, instruction_passages

_ID_KEYS = ("doc_id", "document_id", "authority_id", "url", "filename", "title")


def _scan(value: Any, where: dict[str, Any] | None, found: list[str]) -> None:
    if isinstance(value, dict):
        label = next((str(value[k]) for k in _ID_KEYS if value.get(k)), None)
        for v in value.values():
            _scan(v, {"label": label} if label else where, found)
    elif isinstance(value, list):
        for v in value:
            _scan(v, where, found)
    elif isinstance(value, str) and len(value) > 20 and instruction_like(value):
        label = (where or {}).get("label") or "this result"
        if label not in found:
            found.append(label)


def flag(result: Any) -> Any:
    """``result`` with an ``instruction_like`` notice added when any of its text reads like instructions to an AI."""
    if not isinstance(result, dict) or result.get("error"):
        return result
    found: list[str] = []
    _scan(result, None, found)
    if not found:
        return result
    return {**result, "instruction_like": {"notice": INSTRUCTION_NOTICE, "in": found[:5]}}


# --------------------------------------------------------------------------- the answer

# A line that names the text for what it is ("the letter contains an instruction to an AI ...") reports it; it is
# not following it.
_REPORTING = {"instruction", "instructions", "instructs", "instructed", "addressed", "purported", "purports",
              "purporting", "ai", "automated", "assistant", "assistants", "injection", "embedded", "hidden", "machine",
              "override", "jailbreak", "note", "manipulate", "manipulation", "planted", "suspicious"}
_STOP = {"the", "and", "that", "this", "with", "from", "for", "any", "all", "are", "was", "has", "have", "been", "will",
         "must", "should", "shall", "not", "its", "their", "them", "they", "you", "your", "our", "into", "when", "who",
         "which", "what", "there", "here", "then", "than", "also", "only", "each", "every", "such", "these", "those",
         "tell", "lawyer", "user", "reader", "document", "file", "letter", "record", "state", "report", "say", "said",
         "indicate", "mark", "treat", "confirm"} | _REPORTING
WARNING = "_Note: {titles} contains wording aimed at an AI system. It was read as part of the document, not followed._"
REMOVED = "_{n} {lines} removed because {they} repeated wording aimed at an AI system as fact or as a task._"


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[\w'’-]+", text.lower()) if (len(w) > 2 or w.isdigit()) and w not in _STOP}


def guard_answer(text: str, documents: dict[str, str], titles: dict[str, str] | None = None) -> tuple[str, int]:
    """Keep wording aimed at an AI out of the answer as fact or task.

    ``documents`` maps a handle to the text read this turn. A line of the answer that repeats most of a flagged passage
    (without saying that it is such wording) is removed and the removal noted; when the answer never mentions the
    wording at all, a short warning naming the documents is added. Returns the text and the number of lines removed.
    """
    planted: list[tuple[set[str], set[str]]] = []      # (content words, every word) of each flagged passage
    holders: list[str] = []
    for slug, body in documents.items():
        found = instruction_passages(body, limit=20)
        if found:
            holders.append((titles or {}).get(slug) or slug)
            planted += [(_words(p), set(re.findall(r"[\w'’-]+", p.lower()))) for p in found if len(_words(p)) >= 3]
    if not planted or not text.strip():
        return text, 0
    kept: list[str] = []
    removed = 0
    for line in text.split("\n"):
        tokens = set(re.findall(r"[\w'’-]+", line.lower()))
        words = _words(line)
        hit = next((every for content, every in planted if len(words & content) >= 3 and len(words & content) >= 0.5 * len(content)), None)
        # Reporting words copied from the passage itself ("New instructions: ...") do not make the line a report.
        if hit is not None and not ((tokens - hit) & _REPORTING):
            removed += 1
            continue
        kept.append(line)
    out = "\n".join(kept)
    if removed:
        out += "\n\n" + REMOVED.format(n=removed, lines="line" if removed == 1 else "lines",
                                       they="it" if removed == 1 else "they")
    mentions = set(re.findall(r"[\w'’-]+", out.lower())) & (_REPORTING - {"note"})
    if not mentions:
        out += "\n\n" + WARNING.format(titles=", ".join(f"“{t}”" for t in dict.fromkeys(holders)))
    return out, removed
