"""Search turns inside a conversation: what is stored with the message, and what may still be shown.

A Search answer is Ask the Firm's result kept on the assistant's message. Like a saved Ask answer, it is checked
again on every read: if the member can no longer open one of the matters or documents behind it, the answer, its
sources and its suggestions are withheld from the screen, the export, and the history given to the model.
"""
from __future__ import annotations

import json
import re
from typing import Any

from app.km import ask_answers

RESULT_EVENT = "search_result"
QUESTION_EVENT = "search_turn"
WITHDRAWN = "This answer is no longer shown because one or more of its sources is no longer available to you."


def stored_result(result: dict[str, Any]) -> dict[str, Any]:
    """The parts of an Ask result that are kept (the same ones a saved Ask answer keeps)."""
    kept = {k: result.get(k) for k in ask_answers._RESULT_KEYS if k in result}
    kept["query"] = result.get("query")
    # Matter cards and documents carry dates: stored (and streamed) as text, as a saved Ask answer is.
    return json.loads(json.dumps(kept, default=str))


# Record ids in brackets mean nothing to a reader, and the Assistant would copy them as if they were citations.
_RECORD_IDS = re.compile(r"\s*[(\[](?:DOC|MTR|MEM)-[^()\[\]]*[)\]]", re.I)


def content_for(result: dict[str, Any]) -> str:
    """The answer as plain conversation text: what later turns, the export and a download read."""
    parts = [str(result.get(k) or "").strip() for k in ("key_finding", "answer")]
    text = _RECORD_IDS.sub("", "\n\n".join(p for p in parts if p))
    if result.get("abstained") and not text:
        text = "No verified answer was found in the records you can open."
    return text


def citations_for(result: dict[str, Any]) -> list[dict[str, Any]]:
    return [] if result.get("abstained") else [c for c in result.get("span_citations") or [] if c.get("document_id")]


def working_set(result: dict[str, Any]) -> dict[str, Any] | None:
    """The cited documents, so the Assistant can open them on a later turn."""
    if result.get("abstained"):
        return None
    cited = [
        {"document_id": str(d["document_id"]), "filename": str(d.get("title") or d["document_id"])}
        for d in (result.get("panel") or {}).get("documents") or [] if d.get("cited") and d.get("document_id")
    ]
    if not cited:
        cited = [{"document_id": str(c["document_id"]), "filename": str(c.get("title") or c["document_id"])}
                 for c in citations_for(result)]
    unique = list({d["document_id"]: d for d in cited}.values())[:8]
    return {"type": "working_set", "documents": unique} if unique else None


def events_for(result: dict[str, Any], standalone: str, followups: list[str]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = [
        {"type": RESULT_EVENT, "result": stored_result(result), "standalone": standalone, "followups": followups},
    ]
    if carried := working_set(result):
        events.append(carried)
    return events


def _result_of(message: Any) -> dict[str, Any] | None:
    for event in getattr(message, "events", None) or []:
        if event.get("type") == RESULT_EVENT:
            return event.get("result") or {}
    return None


def _withdraw(message: Any) -> Any:
    result = {"status": "not_found", "reason": "source_access_changed", "abstained": True, "answer": WITHDRAWN}
    return message.model_copy(update={
        "content": WITHDRAWN, "citations": None,
        "events": [{"type": RESULT_EVENT, "result": result, "standalone": "", "followups": []}],
    })


def visible(conn, member_id: str | None, messages: list[Any]) -> list[Any]:
    """The messages as this member may read them now."""
    shown = []
    for message in messages:
        result = _result_of(message)
        if result is not None and not (
            ask_answers.member_can_see(conn, member_id, ask_answers.cited_matter_ids(result))
            and ask_answers._documents_still_visible(conn, member_id, result)
        ):
            message = _withdraw(message)
        shown.append(message)
    return shown
