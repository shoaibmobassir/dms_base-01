"""
Chat agent: Multi-round tool-use agent loop with SSE streaming.
Orchestrates the LLM, tool calls, citation extraction, and verification.

Clean-room independent implementation for FirmOS legal assistant chatbot.
"""

from __future__ import annotations

import json
import logging
import random
import re
import time
import uuid
from app.db.firm_context import ContextThreadPoolExecutor as ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Any, Generator

import httpx

from app.chat.citations import (
    ParsedCitation,
    extract_citations_text,
    parse_citations,
    parse_partial_citations,
)
from app.chat.models import (
    ChatMessage,
    MessageRole,
    SSEEventType,
)
from app.chat.spotlight import generate_nonce, spotlight
from app.chat.system_prompt import build_system_prompt
from app.chat.skills import Skill
from app.chat.events import is_declared
from app.chat.tools.document_tools import (
    DocEntry,
    DocIndex,
    DocStore,
    build_doc_availability,
    build_doc_index_from_hits,
    fetch_documents,
    find_in_document,
    get_outline,
    page_at,
    read_document,
    resolve_document_text,
    search_firm_records,
)
from app.chat.tools.batch_tools import review_documents_tool
from app.chat.tools.comment_tools import comment_on_document_tool
from app.chat.tools.edit_tools import edit_document_tool
from app.chat.context import carried_documents, fit_context, working_set, working_set_note
from app.chat.tools.precedents import find_precedents_tool
from app.chat.tools.firm_tools import (
    ask_firm_tool,
    find_people_tool,
    get_matter_profile_tool,
    resolve_matter_tool,
)
from app.chat.tools.generation_tools import generate_docx, generate_excel
from app.chat.tools.edit_guard import scan_only_words, scrub_scan_claims
from app.chat.tools.research_tools import RESEARCH_TOOLS
from app.chat.tools.review_tools import propose_edits
from app.chat.tools.schema import ALL_TOOLS
from app.chat.tools import practice_tools
from app.chat.verify_citations import verify_document_citation
from app.config import settings
from app.chat.outside_text import flag as flag_outside_text, guard_answer
from app.grounding import Source, ground_answer, verifier_llms
from app.db.connection import connect
from app.llm.azure_openai_client import ContentFiltered
from app.llm.chat_gateway import chat_complete, chat_configured, preferred_provider, writer_model
from app.observability.metrics import (
    CHAT_CITATION_RESULTS,
    CHAT_TOOL_CALLS,
    CHAT_TOOL_TIMEOUTS,
    CHAT_TURNS,
)
from app.observability.request_id import current_request_id

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 10
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
_DB_TOOLS = frozenset({
    "list_workflows",
    "read_workflow",
    "search_workspace",
    "read_review_cells",
    "find_precedents",
    "review_documents",
    "edit_document",
    "comment_on_document",
    "ask_firm",
    "resolve_matter",
    "get_matter_profile",
    "find_people",
    "read_document",
    "get_outline",
    "review_documents",
    "edit_document",
    "search_firm_records",
    "fetch_documents",
    "find_in_document",
    "propose_edits",
    "create_presentation",  # reads the firm's template and name
    "draft_from_template",
    "search_web",
    "read_web_page",
}) | frozenset(RESEARCH_TOOLS) | frozenset(practice_tools.PREFIX + n for n in practice_tools.ops_assistant.TOOLS)
_KNOWN_TOOLS = _DB_TOOLS | frozenset({
    "generate_docx",
    "generate_excel",
    "ask_inputs",
    "present_view",
})


class _DeadlineExceeded:
    """Sentinel: the tool did not finish before the wall clock."""


DEADLINE_EXCEEDED = _DeadlineExceeded()


# ---------------------------------------------------------------------------
# SSE helpers
# ---------------------------------------------------------------------------

def sse_event(event_type: str, data: dict[str, Any]) -> str:
    """Format a single SSE event string. The type must be declared in app/chat/events.py."""
    if not is_declared(event_type):
        logger.error("[chat] undeclared event type %r: add it to app/chat/events.py", event_type)
        if settings.chat_event_contract_strict:
            raise ValueError(f"undeclared chat event type: {event_type}")
    payload = json.dumps({"type": event_type, **data}, default=str)
    return f"data: {payload}\n\n"


def sse_done() -> str:
    return "data: [DONE]\n\n"


# ---------------------------------------------------------------------------
# Tool dispatcher
# ---------------------------------------------------------------------------

def dispatch_tool_call(
    name: str,
    arguments: dict[str, Any],
    doc_index: DocIndex,
    doc_store: DocStore,
    conn: Any,
    nonce: str,
    member_id: str | None = None,
    matter: dict[str, str] | None = None,
    workspace: dict[str, str] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """
    Execute a single tool call and return (result, events).
    Events are SSE-serializable dicts emitted to the client.

    ``matter`` ({matter_id, matter_code}) is the conversation's matter: search
    tools then look only inside it, whatever scope the model asks for.
    """
    from app.chat.tools.web_tools import blocked_after_web

    refused = blocked_after_web(name, nonce)
    if refused:
        return {"error": refused}, []
    events: list[dict[str, Any]] = []
    if matter and name == "ask_firm":
        arguments = {**arguments, "scope": matter["matter_code"]}

    if name == "read_document":
        cursor = arguments.get("cursor")
        result = read_document(
            arguments.get("doc_id", ""),
            doc_index, doc_store, conn, nonce,
            member_id=member_id,
            section_id=arguments.get("section_id") or None,
            pages=str(arguments["pages"]) if arguments.get("pages") else None,
            cursor=int(cursor) if isinstance(cursor, (int, float, str)) and str(cursor).isdigit() else None,
        )
        if "event" in result:
            events.append(result.pop("event"))
        return result, events

    elif name == "get_outline":
        return get_outline(arguments.get("doc_id", ""), doc_index, doc_store, conn, member_id=member_id), events

    elif name == "search_firm_records":
        result = search_firm_records(
            arguments.get("query", ""),
            doc_index,
            conn,
            member_id=member_id,
            k=arguments.get("k", 8),
            matter_id=matter["matter_id"] if matter else None,
        )
        if "event" in result:
            events.append(result.pop("event"))
        return result, events

    elif name == "fetch_documents":
        result = fetch_documents(
            arguments.get("doc_ids", []),
            doc_index, doc_store, conn, nonce,
            member_id=member_id,
        )
        events.extend(result.pop("events", []))
        return result, events

    elif name == "find_in_document":
        result = find_in_document(
            arguments.get("doc_id", ""),
            arguments.get("query", ""),
            doc_index, doc_store, conn,
            max_results=arguments.get("max_results", 20),
            context_chars=arguments.get("context_chars", 80),
            member_id=member_id,
        )
        if "event" in result:
            events.append(result.pop("event"))
        return result, events

    elif name == "generate_docx":
        result = generate_docx(
            arguments.get("title", "Document"),
            arguments.get("sections", []),
            owner_member_id=member_id,
        )
        if "event" in result:
            events.append(result.pop("event"))
        return result, events

    elif name == "search_web":
        from app.chat.tools.web_tools import search_web

        return search_web(arguments, conn, member_id, matter, nonce)

    elif name == "read_web_page":
        from app.chat.tools.web_tools import read_web_page

        return read_web_page(arguments, doc_index, doc_store, conn, member_id, matter, nonce)

    elif name == "draft_from_template":
        from app.chat.tools.template_tools import draft_from_template

        result, template_events = draft_from_template(arguments, doc_index, conn, member_id, matter)
        events.extend(template_events)
        return result, events

    elif name == "create_presentation":
        from app.chat.tools.presentation_tools import create_presentation

        result = create_presentation(arguments, doc_index, conn, member_id)
        if "event" in result:
            events.append(result.pop("event"))
        return result, events

    elif name == "generate_excel":
        result = generate_excel(
            arguments.get("title", "Workbook"),
            arguments.get("sheets", []),
            owner_member_id=member_id,
        )
        if "event" in result:
            events.append(result.pop("event"))
        return result, events

    elif name == "edit_document":
        result, edit_events = edit_document_tool(arguments, doc_index, conn, member_id)
        events.extend(edit_events)
        return result, events

    elif name == "comment_on_document":
        result, comment_events = comment_on_document_tool(arguments, doc_index, conn, member_id)
        events.extend(comment_events)
        return result, events

    elif name == "review_documents":
        result, review_events = review_documents_tool(arguments, doc_index, conn, member_id, matter)
        events.extend(review_events)
        return result, events

    elif name == "propose_edits":
        result = propose_edits(
            arguments.get("doc_id", ""),
            arguments.get("edits", []),
            doc_index, doc_store, conn,
            member_id=member_id,
        )
        if "event" in result:
            events.append(result.pop("event"))
        return result, events

    elif name in RESEARCH_TOOLS:
        result, research_events = RESEARCH_TOOLS[name](arguments, doc_index, doc_store, conn, member_id, matter, nonce)
        events.extend(research_events)
        return result, events

    elif name in _FIRM_TOOLS:
        result = _FIRM_TOOLS[name](arguments, doc_index, conn, member_id)
        if "event" in result:
            events.append(result.pop("event"))
        if name in ("ask_firm", "find_precedents"):
            _load_passage_documents(result, doc_index, doc_store, conn, member_id)
        return result, events

    elif name == "list_workflows":
        # The user-facing name is "playbooks" (plan 22, W5): shipped, firm and the member's own.
        from app.playbooks import for_assistant_list

        return {"workflows": for_assistant_list(conn, member_id)}, events

    elif name == "read_workflow":
        from app.firm import FirmError
        from app.playbooks import for_assistant_read

        try:
            return for_assistant_read(conn, member_id, str(arguments.get("workflow_id") or ""), nonce), events
        except FirmError:
            return {"error": f"Unknown playbook: {arguments.get('workflow_id')}"}, events

    elif name == "search_workspace":
        if not workspace:
            return {"error": "This conversation has no workspace; use search_firm_records."}, events
        from app.firm import FirmError
        from app.workspaces.documents import search_workspace

        try:
            found = search_workspace(conn, member_id, workspace["kind"], workspace["id"], str(arguments.get("query") or ""),
                                     limit=min(int(arguments.get("limit") or 10), 25))
        except FirmError as exc:
            return {"error": exc.detail}, events
        from app.chat.tools.firm_tools import _register

        hits = [{"doc_id": _register(doc_index, h["document_id"], h["title"]), "title": h["title"], "page": h["page_number"],
                 "snippet": (h["snippet"] or "").replace("{MARK_START}", "").replace("{MARK_END}", "")}
                for h in found["results"]]
        return {"query": found["query"], "results": hits}, events

    elif name == "read_review_cells":
        from app.firm import FirmError
        from app.tabular.runner import cells_for_assistant

        try:
            result = cells_for_assistant(conn, member_id, str(arguments.get("review_id") or ""),
                                         arguments.get("row_ids") or None, arguments.get("column_ids") or None)
        except FirmError as exc:
            return {"error": exc.detail}, events
        _cite_review_cells(result, doc_index, doc_store, conn, member_id)
        return result, events

    elif practice_tools.is_practice_tool(name):
        if not settings.feature_matter_ops:
            return {"error": "Practice records are not switched on for this firm."}, events
        result, ui_events = practice_tools.run_practice_tool(name, arguments, conn, member_id, nonce)
        events.extend(ui_events)
        return result, events

    elif name == "present_view":
        result, ui_events = practice_tools.present_view(arguments, practice_tools.known_for(nonce))
        for ev in ui_events:   # doc-N labels the model used become the documents' names, as in its prose
            ev["program"] = _DOC_LABEL_RE.sub(
                lambda m: (doc_index[f"doc-{m.group(1)}"].filename.replace('"', "'").replace("\\", "/")
                           if f"doc-{m.group(1)}" in doc_index else m.group(0)),
                ev["program"])
        events.extend(ui_events)
        return result, events

    elif name == "ask_inputs":
        items = _named_items(arguments.get("items", []), doc_index)
        event = {"type": "ask_inputs", "items": items}
        events.append(event)
        return {"status": "waiting_for_user_input", "items": items}, events

    else:
        return {"error": f"Unknown tool: {name}"}, events


def _load_passage_documents(
    result: dict[str, Any],
    doc_index: DocIndex,
    doc_store: DocStore,
    conn: Any,
    member_id: str | None,
) -> None:
    """Put the full text of every document ask_firm quoted into the turn's store.

    Without this, a citation to an ask_firm passage had no source text and was shown
    without any check at all.
    """
    for slug in dict.fromkeys(p.get("doc_id") for p in result.get("passages") or []):
        entry = doc_index.get(slug) if slug else None
        if entry is None or slug in doc_store:
            continue
        try:
            resolve_document_text(entry, doc_store, conn, member_id)
        except Exception as exc:  # the answer can still be checked against the passage text
            logger.warning("[chat/agent] could not load %s for verification: %s", entry.document_id, exc)
            text = "\n\n".join(p.get("text") or "" for p in result.get("passages") or [] if p.get("doc_id") == slug)
            if text:
                doc_store[slug] = text


def _attach_playbook(messages: list[dict[str, Any]], choice: dict[str, Any], member_id: str | None,
                     nonce: str) -> dict[str, Any] | None:
    """Add the chosen playbook to the conversation as a read the model made itself (read_workflow), so it is fenced
    with this turn's nonce. Returns the event to show, or None when it cannot be read (access ended)."""
    from app.db.connection import connect
    from app.firm import FirmError
    from app.playbooks import for_assistant_read

    try:
        with connect() as conn:
            read = for_assistant_read(conn, member_id, choice["playbook_id"], nonce, choice.get("version"))
    except FirmError:
        return None
    call_id = f"pb-{uuid.uuid4().hex[:8]}"
    messages.append({"role": "assistant", "content": "", "tool_calls": [{
        "id": call_id, "type": "function",
        "function": {"name": "read_workflow", "arguments": json.dumps({"workflow_id": choice["playbook_id"]})}}]})
    messages.append({"role": "tool", "tool_call_id": call_id, "name": "read_workflow",
                     "content": json.dumps({**read, "chosen_by_user": not choice.get("auto"),
                                            "chosen_automatically": bool(choice.get("auto"))}, default=str)})
    return {"type": "playbook_used", "playbook_id": read["id"], "title": read["title"], "version": read.get("version"),
            "lawyer_approved": str(read.get("lawyer_review", "")).startswith("Approved"), "auto": bool(choice.get("auto"))}


REVIEW_CITE_DOCUMENTS = 20


def _cite_review_cells(result: dict[str, Any], doc_index: DocIndex, doc_store: DocStore, conn: Any,
                       member_id: str | None) -> None:
    """A cell's quote was verified against its document when the review ran. Each source document joins the turn's
    documents (doc-N) with its full text, so a citation of a cell checks the quote against the document again and
    opens the passage in the document, not only the cell (plan 38, phase 5.3)."""
    from app.chat.tools.firm_tools import _register

    loaded: set[str] = set()
    for cell in result.get("cells") or []:
        doc = cell.get("source_document_id")
        if not doc or not cell.get("quote"):
            continue
        slug = _register(doc_index, doc, str(cell.get("row") or doc))
        cell["doc_id"] = slug
        if slug not in doc_store and slug not in loaded and len(loaded) < REVIEW_CITE_DOCUMENTS:
            loaded.add(slug)
            try:
                resolve_document_text(doc_index[slug], doc_store, conn, member_id)
            except Exception as exc:  # the cell can still be used; its citation then shows as unchecked
                logger.warning("[chat/agent] could not load %s for review citations: %s", doc, exc)
    result["note"] = ("To rely on a cell, cite its doc_id with the cell's quote copied exactly (the answer is the "
                      "review's summary, not a quote). Flags are AI assessments unless flag_by is lawyer; say so.")


_RECORD_TOOLS = frozenset({"ask_firm", "resolve_matter", "get_matter_profile", "find_people", "review_documents",
                           "read_review_cells", "search_workspace"})


# Research results carry the authority's citation, binding label and status: facts the lawyer
# must see, which come from rules and lookups, not from a quoted passage. They ground like firm
# records. Passage text is left out: quotes must still verify against the authority itself.
_RESEARCH_TEXT_KEYS = frozenset({"text", "snippet", "context", "preamble", "operative_paragraphs", "next", "cite_as", "rule"})


def _research_metadata(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _research_metadata(v) for k, v in value.items() if k not in _RESEARCH_TEXT_KEYS}
    if isinstance(value, list):
        return [_research_metadata(v) for v in value]
    return value


def _record_text(value: Any, indent: str = "") -> str:
    """Flatten a firm-record tool result into readable "key: value" lines."""
    if isinstance(value, dict):
        lines = []
        for k, v in value.items():
            if k in {"passages", "draft_answer", "key_finding", "note", "event"} or v in (None, "", [], {}):
                continue
            if isinstance(v, (dict, list)):
                lines.append(f"{indent}{k}:\n{_record_text(v, indent + '  ')}")
            else:
                lines.append(f"{indent}{k}: {v}")
        return "\n".join(lines)
    if isinstance(value, list):
        return "\n".join(_record_text(v, indent) for v in value)
    return f"{indent}{value}"


def _preload_search_sources(history, doc_index: DocIndex, doc_store: DocStore, conn: Any, member_id: str | None) -> None:
    """After a Search answer, load the documents it cited into this turn's sources.

    "Draft a note on those commitments" is written from the answer just shown; the source check then needs the
    documents behind it, or every sentence is removed as unsupported (6 Dec 2026: both lines of a two-line note).
    The answer's documents were access-checked when the conversation was read; ``resolve_document_text`` checks
    again for this member.
    """
    last = next((m for m in reversed(history or []) if getattr(getattr(m, "role", None), "value", None) == "assistant"), None)
    events = getattr(last, "events", None) or []
    if not any(e.get("type") == "search_result" for e in events):
        return
    cited = [d["document_id"] for e in events if e.get("type") == "working_set" for d in e.get("documents") or []]
    by_document = {entry.document_id: slug for slug, entry in doc_index.items()}
    for document_id in cited[:6]:
        slug = by_document.get(document_id)
        if not slug or slug in doc_store:
            continue
        try:
            resolve_document_text(doc_index[slug], doc_store, conn, member_id)
        except Exception as exc:  # noqa: BLE001 - the turn still runs; the check simply has less to go on
            logger.warning("[chat/agent] could not preload %s for the source check: %s", document_id, exc)


def grounding_sources(doc_index: DocIndex, doc_store: DocStore, records: list[str]) -> list[Source]:
    from app.chat.doc_nav import _heading

    sources = []
    for slug, text in doc_store.items():
        entry = doc_index.get(slug)
        if entry is None or not text or text == "Document could not be read.":
            continue
        sources.append(Source(key=slug, document_id=entry.document_id, title=entry.filename, text=text))
        # The document's headings together, each line verbatim: a statement about its structure ("sections 1, 2, 5,
        # 7, 8 and 9") is stated by the headings as a set, which no single retrieved passage holds.
        heads = [line.strip() for line in text.split("\n") if _heading(line)][:80]
        if len(heads) >= 2:
            sources.append(Source(key=f"{slug}#headings", document_id=entry.document_id, title=entry.filename,
                                  text="\n".join(heads)))
    for i, text in enumerate(records):
        sources.append(Source(key=f"record:{i}", document_id=None, title="Firm records", text=text))
    return sources


# The Assistant reporting what it did, or asking the lawyer to review the edit cards. These describe its own actions,
# not what a document says, so they are not checked against sources (the cards carry the edits themselves).
_ACTION_REPORT = re.compile(
    r"^\W*(?:I(?:['’]ll|['’]ve|['’]m| will| have| am|\s+(?:read|renumbered|fixed|proposed|changed|updated|corrected|"
    r"revised|replaced|prepared|made|found|checked|looked))\b"
    r"|(?:please|you can|you may|just)\s+(?:accept|review|reject|use)\b"
    r"|(?:summary of (?:the )?(?:changes?|edits?)|changes? (?:made|proposed)|proposed (?:changes?|edits?))\b"
    r"|(?:the |these |each |all )?(?:edits?|changes?|cards?)\b.{0,40}\b(?:shown|ready|below|above|proposed|apply|applied|accept))",
    re.IGNORECASE,
)


_ACTION_ANYWHERE = re.compile(
    r"\bI(?:['’](?:ll|ve|m)|\s+(?:will|have|need|should|can|am|renumber\w*|fix\w*|propos\w*|chang\w*|updat\w*|correct\w*|"
    r"revis\w*|replac\w*))\b|\b(?:edit|suggested|proposed|change)\s+cards?\b|\baccept\s+(?:the|these|each|all)\b"
    r"|\b(?:once|after|when)\s+(?:the\s+\w+\s+(?:is\s+)?)?(?:accepted|applied)\b|\bif you accept\b",
    re.IGNORECASE,
)


# About the product, not a document: how edit cards, accepting and tracked changes work.
_APP_STATEMENT = re.compile(
    r"\b(?:edit cards?|the cards?|accept(?:ing|s)? (?:the|a|an|each|these|all)\b.{0,20}\bcards?|tracked changes|"
    r"crossed[- ]out|struck[- ]through)\b",
    re.IGNORECASE,
)
_CHANGE_ARROW = re.compile(r"→|->|⇒")


def is_question(text: str) -> bool:
    return text.rstrip(" *_)\"'”").endswith("?")


def edit_report_detector(edits: list[dict[str, Any]]):
    """True for a sentence that is not a statement about the documents, so it is kept as written instead of checked.

    In every answer: a question to the lawyer, and a sentence about how edit cards or tracked changes work. In an
    answer that made edit cards, also: the Assistant reporting its actions, and a line describing one of the proposed
    changes (it quotes the new wording, or shows the change with an arrow).
    """
    proposed = [str(e.get("proposed") or "").strip() for e in edits]
    proposed = [p for p in proposed if len(p) >= 6]

    def is_report(text: str) -> bool:
        if is_question(text) or _APP_STATEMENT.search(text):
            return True
        if not edits:
            return False
        return bool(_ACTION_REPORT.search(text) or _ACTION_ANYWHERE.search(text) or _CHANGE_ARROW.search(text)) \
            or any(p in text for p in proposed)

    return is_report


def ground_chat_text(
    full_text: str,
    doc_index: DocIndex,
    doc_store: DocStore,
    records: list[str],
    edits: list[dict[str, Any]] | None = None,
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """Verify every statement of the final answer; return (text, citations, report)."""
    prose = extract_citations_text(full_text)
    by_ref = {c.ref: c for c in parse_citations(full_text)}

    def refs(unit) -> list[Any]:
        return [by_ref[int(r)] for r in unit.refs if int(r) in by_ref]

    grounded = ground_answer(
        prose,
        ref_style="markers",
        cited_keys=lambda u: [c.doc_id for c in refs(u)],
        offered_quotes=lambda u: [q.quote for c in refs(u) for q in (getattr(c, "quotes", None) or [])],
        sources=grounding_sources(doc_index, doc_store, records),
        llm=verifier_llms(),
        non_claim=edit_report_detector(edits or []),
    )
    citations = []
    for c in grounded.citations:
        entry = doc_index.get(c["doc_id"])
        if entry is not None:
            # The version the quote was read from, so the citation opens those words after newer versions (plan 38).
            c = {**c, "document_id": entry.document_id, "title": entry.filename,
                 "version_id": entry.version_id, "version_number": entry.version_number}
        citations.append(c)
    return name_documents(grounded.text, doc_index), citations, {**grounded.report(), "timings": grounded.timings}


_FIRM_TOOLS = {
    "find_precedents": lambda a, idx, conn, mid: find_precedents_tool(a, idx, conn, mid),
    "ask_firm": lambda a, idx, conn, mid: ask_firm_tool(
        str(a.get("question") or ""), a.get("scope") or None, idx, conn, mid,
    ),
    "resolve_matter": lambda a, idx, conn, mid: resolve_matter_tool(str(a.get("query") or ""), conn, mid),
    "get_matter_profile": lambda a, idx, conn, mid: get_matter_profile_tool(
        str(a.get("matter") or ""), idx, conn, mid,
    ),
    "find_people": lambda a, idx, conn, mid: find_people_tool(
        str(a.get("query") or ""), a.get("matter") or None, conn, mid,
    ),
}


def _named_items(items: Any, doc_index: DocIndex) -> list[dict[str, Any]]:
    """Clarifying questions are shown to the lawyer: replace internal doc labels with names."""
    if not isinstance(items, list):
        return []
    named: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        item = dict(item)
        if isinstance(item.get("question"), str):
            item["question"] = name_documents(item["question"], doc_index)
        if isinstance(item.get("options"), list):
            item["options"] = [
                {**o, "value": name_documents(str(o.get("value", "")), doc_index)} if isinstance(o, dict) else o
                for o in item["options"]
            ]
        named.append(item)
    return named


def tool_step_label(name: str, arguments: dict[str, Any], doc_index: DocIndex) -> str:
    """Plain-English description of a tool call for the step timeline. No tool names."""
    entry = doc_index.get(str(arguments.get("doc_id") or ""))
    doc_name = entry.filename if entry else "a document"
    query = str(arguments.get("query") or "").strip()
    if name == "present_view":
        return "Laying out the answer"
    if practice_tools.is_practice_tool(name):
        return {
            "receivables": "Checking unpaid bills", "unbilled_work": "Checking time not yet billed",
            "matters": "Looking up matters", "invoices": "Looking up bills", "client_billing": "Checking the client's billing",
            "deadlines": "Checking upcoming dates", "my_time": "Adding up your time",
        }.get(name[len(practice_tools.PREFIX):], "Checking the firm's records")
    if name == "search_firm_records":
        return f"Searching firm records for “{query}”" if query else "Searching firm records"
    if name == "read_document":
        part = arguments.get("section_id") or (f"pages {arguments['pages']}" if arguments.get("pages") else "")
        return f"Reading {doc_name}" + (f" ({part})" if part else "")
    if name == "get_outline":
        return f"Opening the contents of {doc_name}"
    if name == "edit_document":
        return f"Planning edits to {doc_name}"
    if name == "comment_on_document":
        return f"Adding comments to {doc_name}"
    if name == "review_documents":
        n = len(arguments.get("doc_ids") or [])
        what = f"{n} documents" if n else (f"the documents of {arguments['matter']}" if arguments.get("matter") else "the documents")
        return f"Reviewing {what} ({len(arguments.get('questions') or [])} questions each)"
    if name == "fetch_documents":
        count = len(arguments.get("doc_ids") or [])
        return f"Reading {count} document{'s' if count != 1 else ''}"
    if name == "find_in_document":
        return f"Looking for “{query}” in {doc_name}"
    if name == "generate_docx":
        return f"Drafting {arguments.get('title') or 'a Word document'}"
    if name == "generate_excel":
        return f"Building {arguments.get('title') or 'a spreadsheet'}"
    if name == "search_web":
        return f"Searching the web for “{arguments.get('query') or ''}”"
    if name == "read_web_page":
        return f"Reading web page {arguments.get('hit_id') or ''}".strip()
    if name == "draft_from_template":
        return f"Drafting “{arguments.get('title') or 'a new document'}” from {arguments.get('template') or 'a template'}"
    if name == "create_presentation":
        return f"Building the slides “{arguments.get('title') or 'Presentation'}”"
    if name == "propose_edits":
        return f"Preparing suggested edits to {doc_name}"
    if name == "ask_inputs":
        return "Asking you to clarify"
    if name == "ask_firm":
        question = str(arguments.get("question") or "").strip()
        return f"Checking the firm's records: “{question}”" if question else "Checking the firm's records"
    if name == "resolve_matter":
        return f"Identifying the matter for “{query}”" if query else "Identifying the matter"
    if name == "get_matter_profile":
        return f"Opening the matter record for {arguments.get('matter') or 'the matter'}"
    if name == "find_people":
        if arguments.get("matter"):
            return f"Looking up the team on {arguments['matter']}"
        return f"Finding colleagues for “{query}”" if query else "Finding colleagues"
    if name in {"list_workflows", "read_workflow"}:
        return "Checking the firm's playbooks"
    if name == "find_precedents":
        return "Looking for the firm's precedents on this clause"
    authority = entry.filename if entry else str(arguments.get("authority") or "").strip()
    if authority in doc_index:
        authority = doc_index[authority].filename
    if name == "search_authority":
        return f"Searching legal authorities for “{query}”" if query else "Searching legal authorities"
    if name == "read_authority":
        return f"Reading {authority or 'an authority'}"
    if name == "resolve_citation":
        return f"Checking the citation {str(arguments.get('citation') or '').strip()}".rstrip()
    if name == "get_citing_authorities":
        return f"Finding later authorities citing {authority or 'the authority'}"
    if name == "check_authority_status":
        return f"Checking the status of {authority or 'the authority'}"
    if name == "verify_citations":
        return "Cite-checking the citations"
    return "Working"


def tool_deadline_seconds(name: str) -> float:
    """Wall-clock bound for one tool. Find-in-document is shorter than retrieve."""
    if name == "find_in_document":
        return settings.chat_find_timeout_seconds
    if name in ("review_documents", "edit_document"):  # many model calls in parallel
        return settings.review_tool_timeout_seconds
    if name == "ask_firm":  # retrieval plus its own grounded LLM answer
        return max(settings.chat_tool_timeout_seconds, 75.0)
    if name == "verify_citations":  # one resolve + status lookup per citation
        return max(settings.chat_tool_timeout_seconds, 60.0)
    return settings.chat_tool_timeout_seconds


def tool_metric_label(name: str) -> str:
    return name if name in _KNOWN_TOOLS else "unknown"


def run_with_deadline(fn, timeout: float, *args, **kwargs):
    """Run fn on a worker thread and stop waiting after timeout seconds.

    shutdown(wait=False) so a hung tool does not block the SSE response.
    The worker is not cancelled; callers must not share mutable DB state with it.
    """
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="chat-tool")
    future = executor.submit(fn, *args, **kwargs)
    try:
        return future.result(timeout=timeout)
    except FuturesTimeoutError:
        return DEADLINE_EXCEEDED
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def _invoke_tool(
    name: str,
    arguments: dict[str, Any],
    doc_index: DocIndex,
    doc_store: DocStore,
    nonce: str,
    member_id: str | None,
    timeout: float,
    matter: dict[str, str] | None = None,
    workspace: dict[str, str] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run a tool on a connection this worker created, so the request conn stays put."""
    if name not in _DB_TOOLS:
        return dispatch_tool_call(
            name, arguments, doc_index, doc_store, None, nonce, member_id=member_id, matter=matter, workspace=workspace,
        )
    with connect() as tool_conn:
        try:
            tool_conn.execute(
                "SELECT set_config('statement_timeout', %s, false)",
                (str(int(timeout * 1000)),),
            ).fetchone()
        except Exception:
            logger.debug("statement_timeout not set for tool %s", name)
        return dispatch_tool_call(
            name, arguments, doc_index, doc_store, tool_conn, nonce, member_id=member_id, matter=matter, workspace=workspace,
        )


def dispatch_tool_call_bounded(
    name: str,
    arguments: dict[str, Any],
    doc_index: DocIndex,
    doc_store: DocStore,
    nonce: str,
    member_id: str | None = None,
    timeout: float | None = None,
    matter: dict[str, str] | None = None,
    workspace: dict[str, str] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Execute a tool with a wall-clock deadline. Does not retry the tool."""
    bound = tool_deadline_seconds(name) if timeout is None else timeout
    label = tool_metric_label(name)
    CHAT_TOOL_CALLS.labels(tool=label).inc()
    outcome = run_with_deadline(
        _invoke_tool,
        bound,
        name,
        arguments,
        doc_index,
        doc_store,
        nonce,
        member_id,
        bound,
        matter,
        workspace,
    )
    if outcome is DEADLINE_EXCEEDED:
        CHAT_TOOL_TIMEOUTS.labels(tool=label).inc()
        logger.warning(
            "[chat/agent] tool %s timed out after %.0fs, request_id=%s",
            name,
            bound,
            current_request_id() or "-",
        )
        return (
            {"error": f"Tool {name} timed out after {bound:.0f}s", "timed_out": True},
            [],
            True,
        )
    result, events = outcome
    return result, events, False


def select_history_messages(
    history: list[ChatMessage],
    user_message: str,
    max_pairs: int | None = None,
) -> list[ChatMessage]:
    """Drop the duplicated current user turn and keep the last N pairs."""
    pairs = settings.chat_history_max_pairs if max_pairs is None else max_pairs
    kept: list[ChatMessage] = []
    for msg in history:
        if msg.role == MessageRole.system:
            continue
        if msg.role == MessageRole.assistant and not (msg.content or "").strip():
            continue
        kept.append(msg)
    if (
        user_message
        and kept
        and kept[-1].role == MessageRole.user
        and kept[-1].content == user_message
    ):
        kept = kept[:-1]
    limit = max(0, pairs) * 2
    if len(kept) > limit:
        kept = kept[-limit:]
    return kept


_DOC_LABEL_RE = re.compile(r"\(?\bdoc-(\d+)\b\)?")


def name_documents(text: str, doc_index: DocIndex) -> str:
    """Replace chat-local labels such as "doc-3" in prose with the document's name."""
    def swap(match: re.Match[str]) -> str:
        entry = doc_index.get(f"doc-{match.group(1)}")
        if entry is None:
            return match.group(0)
        name = entry.filename
        return f"({name})" if match.group(0).startswith("(") and match.group(0).endswith(")") else name
    return _DOC_LABEL_RE.sub(swap, text) if text else text


def correct_quote_pages(citation: dict[str, Any], source_text: str) -> dict[str, Any]:
    """Replace the model's page guess with the page where a verified quote was found."""
    quotes = []
    for q in citation.get("quotes") or []:
        start = (q.get("verification") or {}).get("start_char")
        found = page_at(source_text, start) if isinstance(start, int) else None
        quotes.append({**q, "page": found} if found else q)
    if not quotes:
        return citation
    return {**citation, "quotes": quotes, "page": quotes[0].get("page", citation.get("page"))}


def citation_result_label(citation: dict[str, Any], had_source: bool) -> str:
    if not had_source:
        return "no_source"
    if citation.get("verified") is True:
        return "verified"
    return "unverified"


# ---------------------------------------------------------------------------
# Build LLM messages from chat history + context
# ---------------------------------------------------------------------------

def reasoning_status(mode: str | None, document_count: int) -> str:
    """One plain sentence the lawyer sees while the answer is prepared."""
    if not document_count:
        return "Working on it"
    scope = f"{document_count} document{'s' if document_count != 1 else ''} in scope"
    lines = {
        "reason": f"Reasoning over {scope}.",
        "research": f"Researching authorities across {scope}.",
        "review": f"Reviewing the documents in {scope}.",
        "cite": f"Preparing citations from {scope}.",
    }
    return lines.get(mode or "", f"Reading {scope}.")


def build_llm_messages(
    history: list[ChatMessage],
    user_message: str,
    doc_index: DocIndex,
    nonce: str,
    max_pairs: int | None = None,
    mode: str | None = None,
    matter: dict[str, str] | None = None,
    workspace: dict[str, str] | None = None,
    page_note: str | None = None,
) -> list[dict[str, Any]]:
    """Build the LLM message array: system + windowed history + current user."""
    doc_availability = build_doc_availability(doc_index)
    attached = [d for d in doc_availability if d.get("attached")]
    found = [d for d in doc_availability if not d.get("attached")]

    system_content = build_system_prompt(mode)
    if workspace:
        system_content += (
            f"\n\nTHIS CONVERSATION BELONGS TO A WORKSPACE: {workspace.get('label') or workspace['id']} "
            f"({'a project' if workspace['kind'] == 'project' else 'a matter' if workspace['kind'] == 'matter' else 'the user\'s own library'})."
            " Its own documents are not in the firm-wide search: use search_workspace to find words in them, and"
            " read_review_cells to read a tabular review of this workspace when the user refers to a review or table."
            " The documents open in the user's workbench are attached below."
        )
    if matter:
        system_content += (
            f"\n\nTHIS CONVERSATION IS LIMITED TO ONE MATTER: {matter['matter_code']}"
            f" ({matter.get('title') or matter['matter_id']}). Searches return only this matter's records."
            " If the question needs other matters, say so and suggest widening the search to all matters."
        )
    if attached:
        system_content += (
            "\n\nDOCUMENTS THE USER ATTACHED (when the user says \"this document\", \"this note\", "
            "or similar, they mean these; work on these, not on similarly named search results):\n"
            + "\n".join(f"- {d['doc_id']}: {d['filename']}" for d in attached)
        )
    if page_note:
        system_content += page_note
    if found:
        heading = "OTHER DOCUMENTS FOUND BY SEARCH" if attached else "AVAILABLE DOCUMENTS"
        system_content += f"\n\n{heading}:\n" + "\n".join(f"- {d['doc_id']}: {d['filename']}" for d in found)

    carried = carried_documents(history)
    if carried:
        system_content += working_set_note(carried, {e.document_id: slug for slug, e in doc_index.items()})

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_content},
    ]

    for msg in select_history_messages(history, user_message, max_pairs=max_pairs):
        messages.append({
            "role": msg.role.value,
            "content": msg.content,
        })

    messages.append({
        "role": "user",
        "content": spotlight(user_message, nonce) if user_message else "",
    })

    return messages


# ---------------------------------------------------------------------------
# LLM call abstraction
# ---------------------------------------------------------------------------

RETRY_AFTER_CAP_SECONDS = 20.0


def _retry_wait(resp: httpx.Response) -> float:
    """How long to wait before the one retry. A rate limit (429) says how long in its headers (Azure sends
    ``retry-after-ms`` and ``retry-after``); retrying sooner only fails again. Capped, so a turn is not held long."""
    if resp.status_code == 429:
        for header, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
            try:
                value = float(resp.headers.get(header, ""))
            except ValueError:
                continue
            if value > 0:
                return min(value * scale, RETRY_AFTER_CAP_SECONDS)
        return 2.0 + random.random()
    return 0.2 + random.random() * 0.4


def _http_post(url: str, **kwargs: Any) -> httpx.Response:
    """POST once, and once more on 429/5xx. Does not retry tool calls."""
    timeout = kwargs.pop("timeout", 120.0)
    resp = httpx.post(url, timeout=timeout, **kwargs)
    if resp.status_code in _RETRYABLE_STATUS:
        time.sleep(_retry_wait(resp))
        resp = httpx.post(url, timeout=timeout, **kwargs)
    resp.raise_for_status()
    return resp


def _filter_fallback(model: str | None) -> str | None:
    """The model to retry on when a provider filter refuses ``model``: the overflow model, else the default."""
    current = model or settings.azure_openai_deployment
    for candidate in (settings.llm_overflow_to, settings.azure_openai_deployment, settings.chat_composer_writer_model):
        if candidate and candidate != current:
            return candidate
    return None


def _call_llm(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    model: str | None = None,
) -> dict[str, Any]:
    """
    Call the LLM with tool support.
    Preference: Azure → Gemini → Groq → local stub.
    """
    if chat_configured():
        return _call_gateway(messages, tools, model)
    if settings.gemini_api_key:
        return _call_gemini(messages, tools, model)
    if settings.groq_api_key:
        return _call_groq(messages, tools, model)
    return {
        "content": "I apologise, but I cannot process your request at the moment. No LLM API key is configured.",
        "tool_calls": [],
    }


def _call_gateway(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    model: str | None = None,
) -> dict[str, Any]:
    """Call Azure OpenAI with OpenAI-compatible tool calling."""
    model_id = model or writer_model()
    # OpenAI-compatible backends need tool-calling linkage preserved across rounds.
    clean_messages: list[dict[str, Any]] = []
    for msg in messages:
        role = str(msg.get("role") or "user")
        content = msg.get("content")
        if content is None:
            content = ""
        if not isinstance(content, str):
            content = json.dumps(content)
        clean: dict[str, Any] = {"role": role, "content": content}
        if role == "assistant" and msg.get("tool_calls"):
            clean["tool_calls"] = msg["tool_calls"]
        if role == "tool":
            clean["tool_call_id"] = msg.get("tool_call_id") or str(uuid.uuid4())
            if msg.get("name"):
                clean["name"] = msg["name"]
        clean_messages.append(clean)

    def call() -> dict[str, Any]:
        return chat_complete(
            clean_messages,
            model=model_id,
            temperature=0.3,
            max_tokens=settings.chat_agent_max_tokens,
            tools=tools or None,
            timeout=120.0,
        )

    try:
        result = call()
    except httpx.HTTPStatusError as exc:
        # The model occasionally emits a malformed tool call ("Unterminated string"), which
        # the endpoint rejects as a 400. Sampling again usually produces a valid one.
        if exc.response is None or exc.response.status_code != 400 or "Unterminated" not in exc.response.text:
            raise
        logger.warning(
            "[chat/agent] malformed tool call from %s (%s); retrying once",
            model_id,
            preferred_provider(),
        )
        result = call()
    return {
        "content": strip_reasoning(result.get("content") or ""),
        "tool_calls": result.get("tool_calls") or [],
    }


_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_reasoning(text: str) -> str:
    """Drop a model's reasoning that leaked into its answer: whole <think>…</think> blocks, and everything before a
    closing </think> whose opening tag was not sent (the reasoning then starts the text)."""
    text = _THINK_BLOCK.sub("", text)
    end = text.lower().rfind("</think>")
    if end >= 0:
        text = text[end + len("</think>"):]
    return text.lstrip() if text.strip() else ""


def _call_gemini(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    model: str | None = None,
) -> dict[str, Any]:
    """Call Gemini via the REST API with function-calling support."""
    api_key = settings.gemini_api_key
    model_id = model or settings.gemini_model or "gemini-1.5-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent?key={api_key}"

    # Convert messages to Gemini format
    contents = []
    system_instruction = None
    for msg in messages:
        role = msg["role"]
        if role == "system":
            system_instruction = msg["content"]
            continue
        gemini_role = "user" if role == "user" else "model"
        parts = [{"text": msg["content"]}]
        # Handle tool results
        if role == "tool":
            parts = [{"functionResponse": {"name": msg.get("name", ""), "response": {"result": msg["content"]}}}]
            gemini_role = "user"
        contents.append({"role": gemini_role, "parts": parts})

    # Build request
    body: dict[str, Any] = {"contents": contents}
    if system_instruction:
        body["systemInstruction"] = {"parts": [{"text": system_instruction}]}
    if tools:
        gemini_tools = []
        for tool in tools:
            func = tool.get("function", {})
            gemini_tools.append({
                "name": func.get("name"),
                "description": func.get("description", ""),
                "parameters": func.get("parameters", {}),
            })
        body["tools"] = [{"functionDeclarations": gemini_tools}]

    body["generationConfig"] = {
        "temperature": 0.3,
        "maxOutputTokens": 8192,
    }

    resp = _http_post(url, json=body, timeout=120.0)
    data = resp.json()

    # Parse response
    candidates = data.get("candidates", [])
    if not candidates:
        return {"content": "", "tool_calls": []}

    parts = candidates[0].get("content", {}).get("parts", [])
    content_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []

    for part in parts:
        if "text" in part:
            content_parts.append(part["text"])
        elif "functionCall" in part:
            fc = part["functionCall"]
            tool_calls.append({
                "id": str(uuid.uuid4()),
                "type": "function",
                "function": {
                    "name": fc.get("name", ""),
                    "arguments": json.dumps(fc.get("args", {})),
                },
            })

    return {
        "content": "\n".join(content_parts),
        "tool_calls": tool_calls,
    }


def _call_groq(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    model: str | None = None,
) -> dict[str, Any]:
    """Call Groq with tool support."""
    api_key = settings.groq_api_key
    model_id = model or settings.groq_model or "llama3-70b-8192"

    body: dict[str, Any] = {
        "model": model_id,
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": 8192,
    }
    if tools:
        body["tools"] = tools

    resp = _http_post(
        "https://api.groq.com/openai/v1/chat/completions",
        json=body,
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=120.0,
    )
    data = resp.json()

    choice = data.get("choices", [{}])[0]
    message = choice.get("message", {})
    return {
        "content": message.get("content", ""),
        "tool_calls": message.get("tool_calls", []),
    }


# ---------------------------------------------------------------------------
# Main agent loop (streaming generator)
# ---------------------------------------------------------------------------

# Read-only tools that may run side by side within one round (no index or session writes).
PARALLEL_SAFE_TOOLS = frozenset({
    "read_document", "get_outline", "find_in_document", "fetch_documents",
    "resolve_matter", "get_matter_profile", "find_people",
})
WRAP_UP_PROMPT = (
    "Stop using tools now. Answer the request from the information already gathered above, with citations "
    "for what you rely on, and say plainly which parts you could not check."
)


def drop_scan_claims(text: str, doc_index: DocIndex, doc_store: DocStore) -> tuple[str, int]:
    """Remove answer lines that call a scanned page's OCR reading a spelling/spacing error (see edit_guard)."""
    words: set[str] = set()
    texts: list[str] = []
    for slug, entry in doc_index.items():
        if entry.scanned_pages and doc_store.get(slug):
            words |= scan_only_words(doc_store[slug], entry.scanned_pages)
            texts.append(doc_store[slug])
    cleaned, removed = scrub_scan_claims(text, words, "\n".join(texts))
    if removed:
        logger.info("[chat/agent] removed %d line(s) reporting OCR artifacts as errors", len(removed))
    return cleaned, len(removed)


def guard_outside_text(text: str, doc_index: DocIndex, doc_store: DocStore) -> tuple[str, int]:
    """Keep wording aimed at an AI, found in what this turn read, out of the answer as fact or task (outside_text)."""
    cleaned, removed = guard_answer(text, doc_store, {slug: e.filename for slug, e in doc_index.items()})
    if removed:
        logger.info("[chat/agent] removed %d line(s) repeating wording aimed at an AI", removed)
    return cleaned, removed


def _record_working_set(all_events: list[dict[str, Any]]) -> None:
    """Persist (with the message, not streamed) which documents this turn read or searched."""
    docs = working_set(all_events)
    if docs:
        all_events.append({"type": "working_set", "documents": docs})


# Task types the composer writes even when the turn may also search the matter: the attached text is what they act on.
_COMPOSER_ON_ATTACHMENTS = {"edit", "review", "quote", "triage", "draft_precedent"}


def _chosen_playbook_text(messages: list[dict[str, Any]]) -> str:
    """The lawyer's chosen playbook, as _attach_playbook put it in the conversation (empty when none)."""
    for msg in reversed(messages):
        if msg.get("role") == "tool" and msg.get("name") == "read_workflow":
            try:
                read = json.loads(msg.get("content") or "{}")
            except json.JSONDecodeError:
                return ""
            if read.get("chosen_by_user") or read.get("chosen_automatically"):
                return str(read.get("body_md") or read.get("instructions") or "")
    return ""


def _composer_citations(text: str, sources: list, entries: list[DocEntry]) -> list[dict[str, Any]]:
    """One citation per bracketed source reference that names an attached document. A quotation just before the
    reference is located in that document's text; the citation is marked verified only when it is found there."""
    from app.chat import composer
    from app.chat.verify_citations import locate_quote

    out: list[dict[str, Any]] = []
    for ref, (i, pin) in enumerate(composer.cited_sources(text, sources), start=1):
        entry, src = entries[i], sources[i]
        quote, located = "", None
        before = text.split(f"[{src.title}", 1)[0][-700:]
        quotes = re.findall(r"[\u201c\"]([^\u201d\"]{12,600})[\u201d\"]", before)
        if quotes:
            located = locate_quote(src.text, quotes[-1].strip())
            quote = located.excerpt if located else ""
        out.append({"kind": "document", "ref": ref, "doc_id": entry.doc_id, "page": None, "quote": quote,
                    "quotes": [{"page": None, "quote": quote}] if quote else [], "pinpoint": pin or None,
                    "verified": bool(located), "document_id": entry.document_id, "title": entry.filename,
                    "version_id": entry.version_id, "version_number": entry.version_number})
    return out


def _composer_turn(user_message, doc_index, doc_store, messages, member_id, mode, attachments_only, all_events,
                   timings, finish_timings):
    """Plan 41 design A5 for a turn over attached documents: route, one written answer, code checks, one repair.

    Returns the turn result, or None to let the agent loop handle the turn (nothing attached, documents too long to
    send whole, open research, or the composer failed)."""
    from app.chat import composer

    entries = [e for e in doc_index.values() if getattr(e, "attached", False)]
    if not entries:
        return None
    t0 = time.perf_counter()
    try:
        with connect() as conn:
            texts = [resolve_document_text(e, doc_store, conn, member_id) for e in entries]
    except Exception as exc:
        logger.warning("[chat/composer] could not read the attached documents: %s", exc)
        return None
    if sum(len(t) for t in texts) > settings.chat_composer_max_chars:
        timings["composer"] = "documents_too_long"
        return None
    # A single-page document's "[Page 1]" marker is not a pinpoint a lawyer can use; longer documents keep theirs.
    texts = [re.sub(r"^\[Page 1\]\s*\n?", "", t, flags=re.M) if len(re.findall(r"^\[Page \d+\]", t, re.M)) <= 1 else t
             for t in texts]
    sources = [composer.Source(title=composer.display_title(e.filename), text=t) for e, t in zip(entries, texts)]
    try:
        intent, route_call = composer.route(user_message)
    except Exception as exc:
        logger.warning("[chat/composer] routing failed, using the agent loop: %s", exc)
        return None
    # Research over attached sources only is written like any other task (the agent loop could read nothing else);
    # research that may need the matter, the firm's records or the web stays with the agent loop.
    if not attachments_only and intent not in _COMPOSER_ON_ATTACHMENTS:
        timings["composer"] = f"routed_to_agent:{intent}"
        return None
    status = {"type": "reasoning", "text": f"Reading {len(entries)} attached document{'s' if len(entries) != 1 else ''}"
              " and writing", "mode": mode or "answer"}
    all_events.append(status)
    yield sse_event("reasoning", {"text": status["text"], "mode": status["mode"]})
    for e in entries:
        read = {"type": "doc_read", "filename": e.filename, "document_id": e.document_id,
                "version_id": e.version_id, "version_number": e.version_number}
        all_events.append(read)
        yield sse_event("doc_read", read)
    try:
        out = composer.compose(user_message, sources, intent, skill=_chosen_playbook_text(messages),
                               route_call=route_call)
    except Exception as exc:
        logger.error("[chat/composer] writing failed, using the agent loop: %s", exc)
        timings["composer"] = "write_failed"
        return None
    for call in out.calls:
        if call.get("ms") is not None:
            timings["llm_ms"].append(call["ms"])
    text = out.text

    # Edits become the product's edit cards (located in the document, accepted or rejected by the lawyer).
    shown_edits = False
    by_title = {s.title.lower(): (e, s) for e, s in zip(entries, sources)}
    grouped: dict[str, list[dict[str, Any]]] = {}
    for ed in (composer.edits(text) if out.intent in ("edit", "review") else []):
        target = by_title.get(composer.display_title(ed.get("document", "")).lower())
        if target is None:
            target = next(((e, s) for e, s in zip(entries, sources)
                           if composer.norm(ed["before"]) in composer.norm(s.text)), None)
        if target is not None:
            grouped.setdefault(target[0].doc_id, []).append(
                {"original": ed["before"], "proposed": ed["after"], "reason": "Requested change"})
    for slug, items in grouped.items():
        call_id = f"cmp-{uuid.uuid4().hex[:8]}"
        started = {"type": "tool_started", "call_id": call_id, "tool": "propose_edits",
                   "label": f"Preparing changes to {doc_index[slug].filename}"}
        all_events.append(started)
        yield sse_event("tool_started", started)
        with connect() as conn:
            result = propose_edits(slug, items, doc_index, doc_store, conn, member_id=member_id)
        event = result.pop("event", None)
        if event:
            event["call_id"] = call_id
            all_events.append(event)
            yield sse_event("edit_proposals", event)
            shown_edits = True
        finished = {"type": "tool_finished", "call_id": call_id, "tool": "propose_edits", "ok": not result.get("error")}
        all_events.append(finished)
        yield sse_event("tool_finished", finished)

    # A draft the lawyer asked for as a Word document is saved as one.
    draft = composer.draft_text(text)
    if draft and out.intent in composer.DRAFTS and composer.wants_word_file(user_message):
        call_id = f"cmp-{uuid.uuid4().hex[:8]}"
        started = {"type": "tool_started", "call_id": call_id, "tool": "generate_docx", "label": "Saving the draft as Word"}
        all_events.append(started)
        yield sse_event("tool_started", started)
        first = draft.strip().splitlines()[0].strip("#* ") if draft.strip() else "Draft"
        title = first if len(first) <= 80 and not first.endswith(".") else "Draft"
        result = generate_docx(title, [{"content": draft}], owner_member_id=member_id)
        event = result.pop("event", None)
        if event:
            event["call_id"] = call_id
            all_events.append(event)
            yield sse_event(event.get("type", "doc_created"), event)
        finished = {"type": "tool_finished", "call_id": call_id, "tool": "generate_docx", "ok": not result.get("error")}
        all_events.append(finished)
        yield sse_event("tool_finished", finished)

    shown = composer.for_display(text, out.intent)
    citations = _composer_citations(text, sources, entries)
    trace = {**out.trace(), "documents": [{"document_id": e.document_id, "version_id": e.version_id} for e in entries],
             "ms": round((time.perf_counter() - t0) * 1000, 1)}
    all_events.append(trace)
    timings["composer"] = out.intent
    timings["composer_repaired"] = out.repaired
    yield sse_event("text_delta", {"text": shown})
    yield sse_event("text_final", {"text": shown})
    for cit in citations:
        CHAT_CITATION_RESULTS.labels(result="verified" if cit["verified"] else "unchecked").inc()
        yield sse_event("citation_data", cit)
    CHAT_TURNS.labels(outcome="completed").inc()
    _record_working_set(all_events)
    yield sse_done()
    return {"full_text": shown, "events": all_events, "citations": citations, "timings": finish_timings()}


def run_chat_agent(
    conn,
    user_message: str,
    history: list[ChatMessage],
    doc_index: DocIndex,
    model: str | None = None,
    member_id: str | None = None,
    mode: str | None = None,
    hit_count: int | None = None,
    matter: dict[str, str] | None = None,
    workspace: dict[str, str] | None = None,
    page_note: str | None = None,
    resume: dict[str, Any] | None = None,
    web: dict[str, Any] | None = None,
    playbook: dict[str, Any] | None = None,
    open_document: dict[str, Any] | None = None,
    forum: dict[str, Any] | None = None,
    skill: Skill | None = None,
    attachments_only: bool = False,
) -> Generator[str, None, dict[str, Any]]:
    """
    Execute the multi-round tool-use agent loop.
    Yields SSE event strings. Returns the final result dict
    with {full_text, events, citations}.

    ``web`` ({"scope_ids": [...]}) gives this turn the web tools (the turn plan turned web research on).

    ``resume`` continues a turn that paused for the lawyer's answers (``resume_messages``): the saved messages,
    documents read and records are used as they were, so nothing is read twice. ``events`` then holds only what
    this part added.

    Tool calls open their own database connection so a timeout cannot race
    the request connection. `conn` is accepted for caller compatibility.
    """
    if conn is None:
        logger.debug("[chat/agent] no request connection, request_id pending")
    all_events: list[dict[str, Any]] = []
    if resume:
        attachments_only = bool((resume.get("turn") or {}).get("attachments_only"))
        nonce = resume["nonce"]
        doc_store: DocStore = dict(resume.get("store") or {})
        opening = {"type": "reasoning", "text": "Continuing with your answers", "mode": mode or "answer"}
        messages = list(resume["messages"])
    else:
        nonce = generate_nonce()
        doc_store = {}
        _preload_search_sources(history, doc_index, doc_store, conn, member_id)
        document_count = hit_count if hit_count is not None else len(doc_index)
        opening = {
            "type": "reasoning",
            "text": reasoning_status(mode, document_count),
            "mode": mode or "answer",
        }
        open_event = None
        if open_document:
            from app.chat.open_document import add_to_turn

            _slug, open_note, open_event = add_to_turn(open_document, doc_index, doc_store, nonce)
            page_note = (page_note or "") + open_note
        messages = build_llm_messages(history, user_message, doc_index, nonce, mode=mode, matter=matter, workspace=workspace, page_note=page_note)
        if skill:
            messages[0]["content"] += (
                f"\n\nPROCEDURE FOR THIS TURN ({skill.title}, v{skill.version})\n{skill.instructions}"
            )
    all_events.append(opening)
    yield sse_event("reasoning", {"text": opening["text"], "mode": opening["mode"]})
    if skill and not resume:
        used_skill = {"id": skill.id, "title": skill.title, "version": skill.version, "digest": skill.digest}
        all_events.append({"type": "skill_used", **used_skill})
        yield sse_event("skill_used", used_skill)
    if not resume and open_event:
        all_events.append(open_event)
        yield sse_event("open_document", {k: v for k, v in open_event.items() if k != "type"})
    if playbook and not resume:
        # The lawyer chose a playbook: the model starts as if it had read it, fenced like any playbook it reads.
        used = _attach_playbook(messages, playbook, member_id, nonce)
        if used:
            all_events.append(used)
            yield sse_event("playbook_used", {k: v for k, v in used.items() if k != "type"})
    tools = ALL_TOOLS if workspace else [t for t in ALL_TOOLS if t["function"]["name"] != "search_workspace"]
    if attachments_only:
        readable = {"read_document", "find_in_document", "get_outline", "fetch_documents", "propose_edits",
                    "edit_document", "generate_docx", "generate_excel", "ask_inputs",
                    "list_workflows", "read_workflow"}
        tools = [tool for tool in tools if tool["function"]["name"] in readable]
        messages[0]["content"] += (
            "\n\nThe lawyer limited this turn to attached documents. Use those documents and facts "
            "explicitly supplied by the lawyer. Ask for missing material or state that it is absent."
        )
    if resume and not web:
        web = (resume.get("turn") or {}).get("web")
    if resume and not forum:
        forum = (resume.get("turn") or {}).get("forum")
    if forum:
        # The turn plan's forum, so research tools weigh authorities for it (and use US case law for a US forum).
        from app.chat.tools.us_caselaw import set_turn_forum

        set_turn_forum(nonce, forum)
    if web and not attachments_only:
        from app.chat.tools.web_tools import READ_WEB_PAGE, SEARCH_WEB, turn_state

        tools = [*tools, SEARCH_WEB, READ_WEB_PAGE]
        turn_state(nonce).scope_ids = list(web.get("scope_ids") or [])
        turn_state(nonce).legal_system = web.get("legal_system")
    if not attachments_only:
        # Generated views always; live practice records when MatterOps is on (plan 48: OpenUI in the Assistant).
        tools = [*tools, practice_tools.PRESENT_VIEW, *(practice_tools.tool_specs() if settings.feature_matter_ops else [])]
    request_id = current_request_id() or "-"
    allowed_tools = {tool["function"]["name"] for tool in tools}

    full_text = str((resume or {}).get("full_text") or "")
    records: list[str] = list((resume or {}).get("records") or [])
    grounding = settings.grounding_enabled
    started_at = time.perf_counter()
    # Per-stage wall time for this turn (returned to callers; read by evals/grounding_eval.py).
    timings: dict[str, Any] = {"llm_ms": [], "tool_ms": [], "tool_calls_per_round": []}

    def finish_timings() -> dict[str, Any]:
        timings["rounds"] = len(timings["llm_ms"])
        timings["total_ms"] = round((time.perf_counter() - started_at) * 1000, 1)
        return timings

    if not resume and settings.chat_composer_enabled and not web and chat_configured():
        composed = yield from _composer_turn(user_message, doc_index, doc_store, messages, member_id, mode,
                                             attachments_only, all_events, timings, finish_timings)
        if composed is not None:
            return composed

    turn_deadline = started_at + settings.chat_turn_deadline_seconds
    paused_tools: set[str] = set()
    answered = False
    for round_num in range(MAX_TOOL_ROUNDS):
        logger.info(
            "[chat/agent] round %d, messages=%d, request_id=%s",
            round_num + 1,
            len(messages),
            request_id,
        )

        evicted = fit_context(messages, settings.chat_context_max_chars)
        if evicted:
            timings["evicted_tool_outputs"] = timings.get("evicted_tool_outputs", 0) + evicted
            logger.info("[chat/agent] stubbed %d old tool outputs to fit context, request_id=%s", evicted, request_id)
        remaining = turn_deadline - time.perf_counter()
        if remaining < 5:
            timings["deadline_hit"] = True
            break
        try:
            t = time.perf_counter()
            try:
                response = run_with_deadline(_call_llm, remaining, messages, tools, model)
            except ContentFiltered:
                # The provider's filter refused this turn; another approved model usually answers it.
                fallback = _filter_fallback(model)
                if not fallback:
                    raise
                logger.warning("[chat/agent] content filter refused model=%s; retrying on %s, request_id=%s",
                               model or settings.azure_openai_deployment, fallback, request_id)
                all_events.append({"type": "model_used", "model": fallback, "chosen": False, "reason": "content_filter"})
                model = fallback
                response = run_with_deadline(_call_llm, max(5.0, turn_deadline - time.perf_counter()), messages, tools, model)
            timings["llm_ms"].append(round((time.perf_counter() - t) * 1000, 1))
            if response is DEADLINE_EXCEEDED:
                timings["deadline_hit"] = True
                logger.warning("[chat/agent] turn deadline reached in an LLM call, request_id=%s", request_id)
                break
        except Exception as exc:
            logger.error(
                "[chat/agent] LLM call failed: %s, request_id=%s",
                exc,
                request_id,
            )
            CHAT_TURNS.labels(outcome="llm_error").inc()
            yield sse_event("error", {"message": "Failed to generate response. Please try again."})
            yield sse_done()
            return {"full_text": "", "events": all_events, "citations": [], "timings": finish_timings()}

        content = response.get("content", "")
        tool_calls = response.get("tool_calls", [])

        # Narration written before a tool call ("Let me check…") is the model thinking aloud, not the answer:
        # it goes to the step list, and only the text of the final round becomes the reply.
        if content and tool_calls:
            note = name_documents(extract_citations_text(content), doc_index).strip()
            if note:
                step = {"type": "reasoning", "text": note[:200], "mode": mode or "answer"}
                all_events.append(step)
                yield sse_event("reasoning", {"text": step["text"], "mode": step["mode"]})
            content = ""
        # Stream text content. Separate rounds so text does not run into the next sentence.
        if content:
            if full_text and not full_text.endswith("\n"):
                content = "\n\n" + content.lstrip()
            full_text += content
            clean_text = name_documents(extract_citations_text(content), doc_index)
            # With grounding on, the final answer is shown only after it is verified.
            if clean_text and not (grounding and not tool_calls):
                yield sse_event("text_delta", {"text": clean_text})

        # An empty reply with nothing to do is a failed call, not an answer: ask once more (6 Dec 2026: a note saved
        # empty). A second empty reply ends the turn and the caller says no answer was produced.
        # A reply that is only a citation list has no answer in it either.
        if not tool_calls and not extract_citations_text(str(response.get("content") or "")).strip() \
                and not extract_citations_text(full_text).strip() and not timings.get("empty_retry"):
            timings["empty_retry"] = True
            # The same model tends to repeat an empty reply; the other approved model is asked instead.
            fallback = _filter_fallback(model)
            logger.warning("[chat/agent] empty reply from %s; asking %s, request_id=%s",
                           model or settings.azure_openai_deployment, fallback or "it again", request_id)
            if fallback:
                all_events.append({"type": "model_used", "model": fallback, "chosen": False, "reason": "empty_reply"})
                model = fallback
            continue
        # If no tool calls, we're done
        if not tool_calls:
            answered = True
            break
        timings["tool_calls_per_round"].append(len(tool_calls))

        # Process tool calls
        messages.append({
            "role": "assistant",
            "content": content or "",
            "tool_calls": tool_calls,
        })

        calls = []
        for tc in tool_calls:
            func = tc.get("function", {})
            try:
                args = json.loads(func.get("arguments", "{}"))
            except json.JSONDecodeError:
                args = {}
            calls.append((tc, func.get("name", ""), args, str(tc.get("id") or uuid.uuid4())))
            logger.info("[chat/agent] tool call: %s(%s), request_id=%s", calls[-1][1], list(args.keys()), request_id)

        def run_call(call) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
            _tc, name, args, _cid = call
            if name not in allowed_tools:
                return {"error": "This tool is not available in the current scope"}, [], False
            if name in paused_tools:
                return {"error": f"{name} is paused for this turn after a timeout"}, [], False
            bound = min(tool_deadline_seconds(name), max(1.0, turn_deadline - time.perf_counter()))
            return dispatch_tool_call_bounded(name, args, doc_index, doc_store, nonce, member_id=member_id,
                                              timeout=bound, matter=matter, workspace=workspace)

        # Independent read-only calls in one round run side by side; their steps are still
        # reported in the order the model asked for them.
        parallel = len(calls) > 1 and all(c[1] in PARALLEL_SAFE_TOOLS for c in calls)
        outcomes: dict[int, tuple[dict[str, Any], list[dict[str, Any]], bool]] = {}
        if parallel:
            for _tc, name, args, cid in calls:
                started = {"type": "tool_started", "call_id": cid, "tool": name, "label": tool_step_label(name, args, doc_index)}
                all_events.append(started)
                yield sse_event("tool_started", started)
            t = time.perf_counter()
            with ThreadPoolExecutor(max_workers=min(len(calls), 8), thread_name_prefix="chat-round") as pool:
                for i, out in enumerate(pool.map(run_call, calls)):
                    outcomes[i] = out
            wall = round((time.perf_counter() - t) * 1000, 1)
            timings["tool_ms"].append({"tool": "+".join(c[1] for c in calls), "ms": wall, "parallel": len(calls)})

        for i, call in enumerate(calls):
            tc, tool_name, args, call_id = call
            if not parallel:
                started = {"type": "tool_started", "call_id": call_id, "tool": tool_name,
                           "label": tool_step_label(tool_name, args, doc_index)}
                all_events.append(started)
                yield sse_event("tool_started", started)
                t = time.perf_counter()
                outcomes[i] = run_call(call)
                timings["tool_ms"].append({"tool": tool_name, "ms": round((time.perf_counter() - t) * 1000, 1)})
            result, events, timed_out = outcomes[i]
            if timed_out:
                paused_tools.add(tool_name)

            # Stream tool events, then close the step
            for event in events:
                event.setdefault("call_id", call_id)
                all_events.append(event)
                yield sse_event(event.get("type", "tool_event"), event)
            finished = {
                "type": "tool_finished",
                "call_id": call_id,
                "tool": tool_name,
                "ok": not result.get("error"),
            }
            if result.get("error"):
                finished["error"] = str(result["error"])[:200]
            all_events.append(finished)
            yield sse_event("tool_finished", finished)

            # If ask_inputs was called, stop the loop and keep what the turn has so far, so the lawyer's answers
            # continue this same answer (resume_messages) instead of starting a new one.
            if tool_name == "ask_inputs" and not result.get("error"):
                CHAT_TURNS.labels(outcome="waiting_input").inc()
                state = pause_state(
                    messages, [str(c[0].get("id") or c[3]) for c in calls[i + 1:]],
                    str(tc.get("id") or call_id), nonce, doc_index, doc_store, records, full_text,
                    result.get("items") or [], {"mode": mode, "matter": matter, "workspace": workspace, "web": web,
                     "forum": forum, "attachments_only": attachments_only},
                )
                yield sse_done()
                return {
                    "full_text": full_text,
                    "events": all_events,
                    "citations": [],
                    "waiting_for_input": True,
                    "resume_state": state,
                    "timings": finish_timings(),
                }

            if (tool_name in _RECORD_TOOLS or practice_tools.is_practice_tool(tool_name)) and not result.get("error"):
                # Live practice records (bills, time, dates) are firm records too: statements drawn from them are
                # supported, so the citation check must see them.
                records.append(_record_text(result))
            elif tool_name in RESEARCH_TOOLS and not result.get("error"):
                records.append(_record_text(_research_metadata(result)))

            # Add tool result to messages (marked when outside text in it reads like instructions to an AI)
            messages.append({
                "role": "tool",
                "tool_call_id": tc.get("id", str(uuid.uuid4())),
                "name": tool_name,
                "content": json.dumps(flag_outside_text(result), default=str),
            })

    if not answered:
        # Out of time or rounds while still gathering: one tool-free call answers from what is in hand.
        timings["wrap_up"] = True
        messages.append({"role": "user", "content": WRAP_UP_PROMPT})
        t = time.perf_counter()
        try:
            response = run_with_deadline(_call_llm, settings.chat_wrap_up_seconds, messages, [], model)
        except Exception as exc:
            logger.error("[chat/agent] wrap-up call failed: %s, request_id=%s", exc, request_id)
            response = DEADLINE_EXCEEDED
        timings["llm_ms"].append(round((time.perf_counter() - t) * 1000, 1))
        content = "" if response is DEADLINE_EXCEEDED else str(response.get("content") or "")
        if not content:
            content = ("I ran out of time before finishing this task. The steps above show what was checked; "
                       "please narrow the request or ask me to continue.")
        full_text = (full_text + "\n\n" if full_text and not full_text.endswith("\n") else full_text) + content
        if not grounding:
            yield sse_event("text_delta", {"text": name_documents(extract_citations_text(content), doc_index)})

    if answered and not extract_citations_text(full_text).strip():
        # Two empty replies: say so, instead of saving a blank answer.
        CHAT_TURNS.labels(outcome="empty_reply").inc()
        content = "No answer was produced this time. Please send your message again."
        all_events.append({"type": "error", "message": content, "code": "empty_reply"})
        yield sse_event("text_delta", {"text": content})
        return {"full_text": content, "events": all_events, "citations": [], "timings": finish_timings()}

    if grounding and full_text.strip():
        step = {"type": "reasoning", "text": "Checking each statement against its source", "mode": mode or "answer"}
        all_events.append(step)
        yield sse_event("reasoning", {"text": step["text"], "mode": step["mode"]})
        t = time.perf_counter()
        try:
            turn_edits = [e for ev in all_events if ev.get("type") == "edit_proposals" for e in ev.get("edits", [])]
            clean_text, verified_citations, report = ground_chat_text(full_text, doc_index, doc_store, records, turn_edits)
        except Exception as exc:  # never show an unchecked answer as if it were checked
            logger.error("[chat/agent] grounding failed: %s, request_id=%s", exc, request_id)
            clean_text = ("The answer could not be checked against its sources, so it is not shown. "
                          "Please try again.")
            verified_citations, report = [], {"error": "grounding_failed"}
        clean_text, scan_claims = drop_scan_claims(clean_text, doc_index, doc_store)
        if scan_claims:
            timings["scan_claims_removed"] = scan_claims
        clean_text, planted = guard_outside_text(clean_text, doc_index, doc_store)
        if planted:
            timings["planted_lines_removed"] = planted
        timings["grounding_ms"] = round((time.perf_counter() - t) * 1000, 1)
        timings["grounding"] = report.pop("timings", {})
        all_events.append({"type": "grounding", **report})
        yield sse_event("grounding", report)
        yield sse_event("text_final", {"text": clean_text})
        for cit in verified_citations:
            CHAT_CITATION_RESULTS.labels(result="verified").inc()
            yield sse_event("citation_data", cit)
        CHAT_TURNS.labels(outcome="completed").inc()
        _record_working_set(all_events)
        yield sse_done()
        return {"full_text": clean_text, "events": all_events, "citations": verified_citations,
                "timings": finish_timings()}

    # Parse and verify citations
    citations = parse_citations(full_text)
    verified_citations: list[dict[str, Any]] = []
    for cit in citations:
        cit_dict = cit.to_dict()
        doc_id = cit_dict.get("doc_id", "")
        source_text = doc_store.get(doc_id, "")
        had_source = bool(source_text)
        if had_source:
            verified = correct_quote_pages(verify_document_citation(cit_dict, source_text), source_text)
        else:
            verified = cit_dict
        CHAT_CITATION_RESULTS.labels(
            result=citation_result_label(verified, had_source),
        ).inc()
        # doc_id is a per-turn alias ("doc-0"); attach the real document for the UI.
        entry = doc_index.get(doc_id)
        if entry is not None:
            verified = {**verified, "document_id": entry.document_id, "title": entry.filename,
                        "version_id": entry.version_id, "version_number": entry.version_number}
        verified_citations.append(verified)
        # Stream citation data
        yield sse_event("citation_data", verified)

    # Clean response text (strip CITATIONS block, never show internal doc labels)
    clean_text = name_documents(extract_citations_text(full_text), doc_index)
    clean_text, _ = drop_scan_claims(clean_text, doc_index, doc_store)
    clean_text, _ = guard_outside_text(clean_text, doc_index, doc_store)

    CHAT_TURNS.labels(outcome="completed").inc()
    _record_working_set(all_events)
    yield sse_done()
    return {
        "full_text": clean_text,
        "events": all_events,
        "citations": verified_citations,
        "timings": finish_timings(),
    }


# ---------------------------------------------------------------------------
# Pausing for the lawyer's answers, and continuing (plan 38, phase 3)
# ---------------------------------------------------------------------------

RESUME_STATE_MAX_BYTES = 2_000_000


def pause_state(
    messages: list[dict[str, Any]],
    unrun_call_ids: list[str],
    call_id: str,
    nonce: str,
    doc_index: DocIndex,
    doc_store: DocStore,
    records: list[str],
    full_text: str,
    items: list[dict[str, Any]],
    turn: dict[str, Any],
) -> dict[str, Any] | None:
    """What a paused turn needs to continue: the model's messages up to the question, the documents in play and
    their text already read. None when it would be too large to keep (the answers then start a new turn)."""
    # Calls the model asked for in the same round after the question were not run: say so, so every call has a reply.
    skipped = [{"role": "tool", "tool_call_id": cid, "content": json.dumps({"error": "Not run: waiting for the "
                                                                             "user's answers. Ask again if needed."})}
               for cid in unrun_call_ids]
    state = {
        "v": 1,
        "messages": messages + skipped,
        "call_id": call_id,
        "nonce": nonce,
        "index": [[slug, e.document_id, e.filename, e.version_id, e.version_number, e.attached]
                  for slug, e in doc_index.items()],
        "store": doc_store,
        "records": records,
        "full_text": full_text,
        "items": items,
        "turn": turn,  # mode, matter, workspace the turn ran with
    }
    size = len(json.dumps(state, default=str))
    if size > RESUME_STATE_MAX_BYTES:
        logger.info("[chat/agent] paused turn not kept for resuming: %d bytes", size)
        return None
    return state


def index_from_state(state: dict[str, Any]) -> DocIndex:
    """The paused turn's documents, under the same doc-N labels the saved messages use."""
    index: DocIndex = {}
    for slug, document_id, filename, version_id, version_number, attached in state.get("index") or []:
        index[slug] = DocEntry(doc_id=slug, document_id=document_id, filename=filename, version_id=version_id,
                               version_number=version_number, attached=bool(attached))
    return index


def resume_messages(state: dict[str, Any], answers: list[dict[str, Any]]) -> dict[str, Any]:
    """The saved state with the lawyer's answers given back to the model as the reply to its question."""
    reply = {"role": "tool", "tool_call_id": state["call_id"], "name": "ask_inputs",
             "content": json.dumps({"status": "answered", "answers": answers}, default=str)}
    return {**state, "messages": [*state["messages"], reply]}


# ---------------------------------------------------------------------------
# Synchronous wrapper for non-streaming use
# ---------------------------------------------------------------------------

def run_chat_agent_sync(
    conn,
    user_message: str,
    history: list[ChatMessage],
    doc_index: DocIndex,
    model: str | None = None,
    member_id: str | None = None,
    mode: str | None = None,
    hit_count: int | None = None,
    matter: dict[str, str] | None = None,
    workspace: dict[str, str] | None = None,
    page_note: str | None = None,
    resume: dict[str, Any] | None = None,
    web: dict[str, Any] | None = None,
    playbook: dict[str, Any] | None = None,
    open_document: dict[str, Any] | None = None,
    forum: dict[str, Any] | None = None,
    skill: Skill | None = None,
    attachments_only: bool = False,
) -> dict[str, Any]:
    """
    Run the agent loop synchronously, collecting all SSE events.
    Returns the final result dict with full_text, events, citations,
    and the collected sse_events list.
    """
    sse_events: list[str] = []
    gen = run_chat_agent(
        conn,
        user_message,
        history,
        doc_index,
        model,
        member_id=member_id,
        mode=mode,
        hit_count=hit_count,
        matter=matter, workspace=workspace,
        page_note=page_note,
        resume=resume,
        web=web,
        playbook=playbook,
        open_document=open_document,
        forum=forum,
        skill=skill,
        attachments_only=attachments_only,
    )

    result = {"full_text": "", "events": [], "citations": []}
    try:
        while True:
            sse_chunk = next(gen)
            sse_events.append(sse_chunk)
    except StopIteration as e:
        result = e.value or result

    result["sse_events"] = sse_events
    return result
