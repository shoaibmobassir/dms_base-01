"""
Chat router: REST API for chat sessions with SSE streaming message endpoint.
Integrates the multi-round tool-use agent loop, citation verification, and
chat persistence.

Clean-room independent implementation for FirmOS legal assistant chatbot.
"""

from __future__ import annotations

import re
import time

import json
import logging
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.api.hits import hit_payload_highlighted
from app.api.routers import answers as ask_routes
from app.api.schemas import AskRequest
from app.audit import events as audit
from app.auth.deps import resolve_member
from app.chat import search_turns
from app.chat.agent import run_chat_agent, sse_done, sse_event
from app.chat.models import (
    ChatMessage,
    ChatMessageCreate,
    ChatSession,
    ChatSessionCreate,
    ChatSessionPatch,
    FileAttachment,
    InputAnswers,
    MessageRole,
    PlanChoices,
    SearchTurnCreate,
    SessionStatus,
)
from app.chat.store import (
    append_message,
    get_message,
    set_message_events,
    create_session,
    delete_session,
    get_messages,
    get_session,
    list_sessions,
    claim_resume_state,
    patch_session,
    set_plan_choices,
    set_resume_state,
    update_assistant_message,
)
from app.chat.skills import select_skill
from app.chat.timing import TurnTiming
from app.chat.title_generator import generate_chat_title
from app.chat.turn_plan import TurnPlan, plan_turn, previous_plan, turn_note
from app.api.acl import ACL_CLAUSE, doc_acl, doc_read
from app.chat.tools.document_tools import (
    DocIndex,
    add_documents_to_index,
    build_doc_index_from_hits,
    fetch_document_pages,
    paged_text,
)
from app.chat.tools.review_tools import EDIT_STATUSES, apply_accepted_edits, strip_page_markers
from pydantic import BaseModel
from app.config import settings
from app.db.connection import connect
from app.km import conversation
from app.km.answer import ask_the_firm_stream
from app.llm.chat_gateway import chat_configured, preferred_provider, writer_model
from app.observability.request_id import current_request_id
from app.resilience.rate_limit import check_rate_limit
from app.retrieval.engine import retrieve

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@router.get("/health")
def chat_health() -> dict:
    return {"status": "ok", "service": "chat"}


# ---------------------------------------------------------------------------
# Models and suggestions
# ---------------------------------------------------------------------------

def available_models(conn=None) -> list[dict[str, Any]]:
    """The writer models members may choose: the firm's approved list (plan 38), else the deployment's model."""
    from app.llm import approved

    if conn is None:
        with connect() as own:
            return available_models(own)
    default = approved.default_for(conn, "writer")
    return [{"id": m["model_id"], "label": m["label"], "provider": m["provider"], "default": m["model_id"] == default,
             "reasoning": bool(m.get("reasoning")), "region": m.get("region"), "retention": m.get("retention")}
            for m in approved.models_for(conn, "writer")]


def _check_choice(conn, requested: str | None) -> None:
    """A model a member picks must be one the firm approved for writing answers."""
    if requested and requested not in {m["id"] for m in available_models(conn)}:
        raise HTTPException(status_code=422, detail=f"{requested} is not a model your firm has approved")


def _turn_model(conn, session: ChatSession) -> tuple[str | None, str | None]:
    """(model, problem): the conversation's chosen model, or the firm default when none was chosen. A chosen model
    that was withdrawn is a problem to show, never silently replaced."""
    from app.llm import approved

    return approved.check_writer(conn, session.model)


@router.get("/models")
def list_models(member_id: str | None = Depends(resolve_member)) -> dict:
    models = available_models()
    return {"service": "chat", "models": models, "configured": bool(models)}


@router.get("/suggestions")
def chat_suggestions(member_id: str | None = Depends(resolve_member)) -> dict:
    """Starter questions drawn from the caller's most recent open matters."""
    from app.km.suggestions import starter_questions

    with connect() as conn:
        return {"service": "chat", "suggestions": starter_questions(conn, member_id)}


# ---------------------------------------------------------------------------
# Session CRUD
# ---------------------------------------------------------------------------

def _owned_session(conn, session_id: str, member_id: str | None) -> ChatSession:
    """Return the session if the caller owns it; 404 otherwise (never leak existence).

    An anonymous caller (dev mode, no X-Member-Id) may only reach unowned sessions.
    """
    session = get_session(conn, session_id)
    # Deleting archives the row; to the owner it is gone.
    if not session or session.member_id != member_id or session.status != SessionStatus.active:
        raise HTTPException(status_code=404, detail="Chat session not found")
    return session


def _require_matter(conn, matter_id: str, member_id: str | None) -> None:
    """A conversation can only be limited to a matter the caller may see (404 otherwise)."""
    row = conn.execute(
        f"""
        SELECT 1 FROM matters m LEFT JOIN permissions p ON p.matter_id = m.matter_id
        WHERE m.matter_id = %(matter_id)s AND {ACL_CLAUSE}
        """,
        {"matter_id": matter_id, "member_id": member_id},
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Matter not found")


def _matter_scope(conn, session: ChatSession) -> dict[str, str] | None:
    """The conversation's matter as the agent's tools need it, or None for firm-wide search."""
    if not session.matter_id:
        return None
    row = conn.execute(
        "SELECT matter_id, matter_code, title FROM matters WHERE matter_id = %s", (session.matter_id,)
    ).fetchone()
    return {"matter_id": row["matter_id"], "matter_code": row["matter_code"], "title": row["title"]} if row else None


def _workspace_scope(conn, session: ChatSession) -> dict[str, str] | None:
    """The conversation's workspace for the agent's tools, while the member can still reach it."""
    if not session.workspace_kind or not session.workspace_id:
        return None
    from app import access
    from app.workspaces import container_label

    if access.container_level(conn, session.member_id, session.workspace_kind, session.workspace_id) == "none":
        return None
    return {"kind": session.workspace_kind, "id": session.workspace_id,
            "label": container_label(conn, session.workspace_kind, session.workspace_id)}


def _search(conn, session: ChatSession, query: str) -> list[dict]:
    """Passages for this turn: inside the conversation's matter when it has one, else firm-wide."""
    if session.matter_id:
        from app.km.passages import scoped_passages

        return scoped_passages(conn, query, [session.matter_id], session.member_id, limit=14, per_doc=3)
    hits, _ = retrieve(conn, query, session.member_id)
    return hits


def _apply_choices(conn, session: ChatSession, sent: PlanChoices | None) -> ChatSession:
    """Save the chips the lawyer changed with this message; they stay for the rest of the conversation."""
    if not sent:
        return session
    choices = dict(session.plan_choices or {})
    matter_id: str | None | bool = False
    if sent.scope:
        choices.pop("scope", None)
        if sent.scope.kind == "matter" and sent.scope.value:
            _require_matter(conn, sent.scope.value, session.member_id)
            matter_id = sent.scope.value
        else:
            matter_id = None
            if sent.scope.kind != "auto":
                choices["scope"] = {"kind": sent.scope.kind, "value": sent.scope.value}
    for key in ("mode", "forum", "web"):
        value = getattr(sent, key)
        if value == "auto":
            choices.pop(key, None)
        elif value:
            choices[key] = value
    set_plan_choices(conn, session.id, choices, matter_id)
    update: dict[str, Any] = {"plan_choices": choices}
    if matter_id is not False:
        update["matter_id"] = matter_id
    return session.model_copy(update=update)


def _plan(conn, session: ChatSession, req: ChatMessageCreate, history: list[ChatMessage]) -> TurnPlan | None:
    """What this turn is about: scope, mode, forum (plan 38). None when planning is off or fails."""
    if not settings.turn_plan_enabled:
        return None
    choices = dict(session.plan_choices or {})
    if req.mode and not (req.plan and req.plan.mode):
        choices["mode"] = req.mode.value  # older clients send the mode with every message: this turn only
    earlier = history[:-1] if history and history[-1].role == MessageRole.user else history
    try:
        return plan_turn(
            conn, req.content, member_id=session.member_id, conversation_matter=session.matter_id,
            workspace=_workspace_scope(conn, session), attached_now=bool(req.files),
            attached_before=any(m.files for m in earlier if m.role == MessageRole.user),
            choices=choices, previous=previous_plan(earlier),
        )
    except Exception as exc:  # a failed plan must not stop the answer: fall back to the conversation's settings
        logger.warning("[chat] turn plan failed: %s, request_id=%s", exc, current_request_id() or "-")
        return None


def _for_retrieval(req: ChatMessageCreate, history: list[ChatMessage]) -> ChatMessageCreate:
    """Right after a Search turn, the Assistant plans and searches with a question that stands on its own ("the matter
    we just discussed" names nothing to look for). The model still reads the lawyer's own words. A message with
    attachments is left alone: "this" then means the attached document."""
    if req.files:
        return req
    earlier = history[:-1] if history and history[-1].role == MessageRole.user else history
    last = next((m for m in reversed(earlier) if m.role == MessageRole.assistant), None)
    if not last or not any(e.get("type") == search_turns.RESULT_EVENT for e in last.events or []):
        return req
    rewritten = conversation.rewrite(req.content, conversation.turns_from(earlier))
    return req.model_copy(update={"content": rewritten.question}) if rewritten.used_context else req


def _search_planned(conn, session: ChatSession, plan: TurnPlan | None, query: str) -> list[dict]:
    """Passages for this turn, from where the plan says to look."""
    if plan is None or plan.scope.kind == "workspace":
        return _search(conn, session, query)
    if plan.scope.kind == "attachments":
        return []
    if plan.scope.kind in ("matter", "client") and plan.scope.matter_ids:
        from app.km.passages import scoped_passages

        return scoped_passages(conn, query, plan.scope.matter_ids[:12], session.member_id, limit=14, per_doc=3)
    hits, _ = retrieve(conn, query, session.member_id)
    return hits


def _readable_playbook(conn, member_id: str | None, req: ChatMessageCreate) -> dict[str, Any] | None:
    """The playbook chosen with this message, if the member may use it (404 otherwise: it may have been revoked)."""
    if not req.playbook:
        return None
    from app.firm import FirmError
    from app.playbooks import get_playbook

    try:
        get_playbook(conn, member_id, req.playbook.playbook_id)
    except FirmError:
        raise HTTPException(status_code=404, detail="That playbook is not available to you") from None
    return {"playbook_id": req.playbook.playbook_id, "version": req.playbook.version}


def _web_for(plan: TurnPlan | None) -> dict[str, Any] | None:
    """The web tools for this turn, when the plan turned web research on."""
    if plan is None or plan.sources.get("web") != "on":
        return None
    return {"scope_ids": list(plan.scope.matter_ids), "legal_system": plan.forum.legal_system}


def _forum_for(plan: TurnPlan | None) -> dict[str, Any] | None:
    """The turn's forum for the research tools, also when the conversation is not limited to one matter."""
    if plan is None or not plan.forum.legal_system:
        return None
    return {"legal_system": plan.forum.legal_system, "court": plan.forum.court, "scope_ids": list(plan.scope.matter_ids)}


def _planned_matter(conn, session: ChatSession, plan: TurnPlan | None) -> dict[str, str] | None:
    if plan is None or plan.scope.kind == "workspace":
        return _matter_scope(conn, session)
    return plan.matter


class PlanPreview(BaseModel):
    content: str
    session_id: str | None = None
    files: list[FileAttachment] | None = None
    plan: PlanChoices | None = None


@router.post("/plan")
def preview_plan(req: PlanPreview, member_id: str | None = Depends(resolve_member)) -> dict:
    """The plan the Assistant would use for this question, for the composer chips. Changes nothing."""
    with connect() as conn:
        session = _owned_session(conn, req.session_id, member_id) if req.session_id else ChatSession(
            id="", member_id=member_id)
        history = get_messages(conn, req.session_id) if req.session_id else []
        choices = dict(session.plan_choices or {})
        matter_id = session.matter_id
        if req.plan and req.plan.scope:
            choices.pop("scope", None)
            matter_id = req.plan.scope.value if req.plan.scope.kind == "matter" else None
            if req.plan.scope.kind not in ("matter", "auto"):
                choices["scope"] = {"kind": req.plan.scope.kind, "value": req.plan.scope.value}
        for key in ("mode", "forum", "web"):
            value = getattr(req.plan, key) if req.plan else None
            if value == "auto":
                choices.pop(key, None)
            elif value:
                choices[key] = value
        plan = plan_turn(
            conn, req.content, member_id=member_id, conversation_matter=matter_id,
            workspace=_workspace_scope(conn, session) if req.session_id else None, attached_now=bool(req.files),
            attached_before=any(m.files for m in history if m.role == MessageRole.user),
            choices=choices, previous=previous_plan(history), classifier=None,
        )
    return plan.to_event()


@router.post("/sessions", response_model=ChatSession)
def create_chat_session(
    req: ChatSessionCreate,
    member_id: str | None = Depends(resolve_member),
):
    """Create a new chat session owned by the caller."""
    # Only an explicit choice is stored: a conversation without one follows the firm's default as it changes.
    owned = req.model_copy(update={"member_id": member_id, "model": req.model or None})
    if owned.workspace_kind == "library" and owned.workspace_id in (None, "me"):
        owned = owned.model_copy(update={"workspace_id": member_id})
    with connect() as conn:
        _check_choice(conn, owned.model)
        if owned.matter_id:
            _require_matter(conn, owned.matter_id, member_id)
        if owned.workspace_kind:
            from app import access

            if not owned.workspace_id or access.container_level(conn, member_id, owned.workspace_kind,
                                                                 owned.workspace_id) == "none":
                raise HTTPException(status_code=404, detail="Workspace not found or access denied")
        session = create_session(conn, owned)
    return session


@router.get("/sessions", response_model=list[ChatSession])
def list_chat_sessions(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    workspace_kind: str | None = Query(default=None, pattern="^(matter|project|library)$"),
    workspace_id: str | None = None,
    member_id: str | None = Depends(resolve_member),
):
    """List the caller's chat sessions, newest first (or only a workspace's, for the workbench's Assistant)."""
    if member_id is None:
        return []
    with connect() as conn:
        if workspace_kind:
            wid = member_id if workspace_kind == "library" and workspace_id in (None, "me") else workspace_id
            rows = conn.execute(
                """SELECT * FROM chat_sessions WHERE member_id = %s AND workspace_kind = %s AND workspace_id = %s
                   AND status = 'active' ORDER BY updated_at DESC LIMIT %s OFFSET %s""",
                (member_id, workspace_kind, wid, limit, offset)).fetchall()
            from app.chat.store import _row_to_session

            return [_row_to_session(r) for r in rows]
        sessions = list_sessions(conn, member_id=member_id, limit=limit, offset=offset)
    return sessions


@router.get("/sessions/{session_id}")
def get_chat_session(session_id: str, member_id: str | None = Depends(resolve_member)):
    """Get a chat session with all its messages."""
    with connect() as conn:
        session = _owned_session(conn, session_id, member_id)
        messages = get_messages(conn, session_id)
    return {"session": session, "messages": messages}


@router.get("/sessions/{session_id}/export.docx")
def export_chat_session(session_id: str, member_id: str | None = Depends(resolve_member)):
    """The conversation as a Word document (owner only)."""
    from urllib.parse import quote

    from fastapi.responses import Response

    from app.chat.export import conversation_to_docx

    with connect() as conn:
        session = _owned_session(conn, session_id, member_id)
        messages = get_messages(conn, session_id)
    title = (session.title or "Conversation").strip() or "Conversation"
    data = conversation_to_docx(title, list(messages))
    audit.record("chat.export", member_id=member_id, object_type="chat_session", object_id=session_id,
                 matter_id=getattr(session, "matter_id", None), detail={"format": "docx"})
    filename = re.sub(r"[^\w\s.-]", "", title).strip().replace(" ", "-")[:60] or "conversation"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}.docx"},
    )


@router.patch("/sessions/{session_id}", response_model=ChatSession)
def update_chat_session(
    session_id: str,
    patch: ChatSessionPatch,
    member_id: str | None = Depends(resolve_member),
):
    """Update session title, model, or status."""
    with connect() as conn:
        _owned_session(conn, session_id, member_id)
        if patch.matter_id:
            _require_matter(conn, patch.matter_id, member_id)
        _check_choice(conn, patch.model)
        updated = patch_session(conn, session_id, patch)
        if not updated:
            raise HTTPException(status_code=404, detail="Chat session not found")
    return updated


@router.delete("/sessions/{session_id}", status_code=204)
def delete_chat_session(session_id: str, member_id: str | None = Depends(resolve_member)):
    """Soft-delete a chat session."""
    with connect() as conn:
        _owned_session(conn, session_id, member_id)
        deleted = delete_session(conn, session_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Chat session not found")


# ---------------------------------------------------------------------------
# SSE streaming message endpoint
# ---------------------------------------------------------------------------

def _named_file_note(conn, content: str, member_id: str | None) -> str:
    """When the message names a file ("<title>.xlsx explain this sheet", "summarise DOC-…"), tell the model which
    document that is, or every copy when the same title is filed on several matters, so it reads the right one
    instead of searching for it (or opening one copy without saying there are others)."""
    from app.documents.exact_search import find_exact_documents, split_named_file

    named, _rest = split_named_file(content or "")
    if not named:
        return ""
    try:
        rows = find_exact_documents(conn, named, member_id)
    except Exception:  # noqa: BLE001 - the note is a help, never a reason to fail the turn
        return ""
    if not rows:
        return ""
    def line(r: dict) -> str:
        return f"{r['document_id']} on matter {r.get('matter_code') or r.get('matter_label')}"
    # Titles come from uploads, so they stay out of the system prompt: ids and matter codes only.
    if len(rows) == 1:
        return f"\n\nFile named in this message: {line(rows[0])}."
    copies = "; ".join(line(r) for r in rows)
    return (f"\n\nFile named in this message: one title, filed on {len(rows)} matters ({copies}). "
            "When the message does not say which matter, mention that there are several copies and say which one "
            "the answer comes from.")


def _page_note(conn, files, member_id: str | None, history: list[ChatMessage] | None = None,
               *, attachments_only: bool = False) -> str | None:
    """For the system prompt: the text of any page the lawyer dragged in, and the current headings of the documents
    in play (attached in this conversation or worked on in recent turns). None when there is neither."""
    from app.chat.context import carried_documents
    from app.chat.page_reference import outline_note, reference_note, resolve_references

    note = ""
    try:
        note += reference_note(resolve_references(conn, files, member_id))
    except Exception as exc:  # a failed lookup must not stop the answer
        logger.warning("[chat] page reference failed: %s", exc)
    try:
        ids = [f.document_id for f in files or [] if f.document_id]
        for msg in reversed(history or []):
            ids += [f.document_id for f in msg.files or [] if f.document_id]
        if not attachments_only:
            ids += [d["document_id"] for d in carried_documents(history or [])]
        note += outline_note(conn, ids, member_id)
    except Exception as exc:
        logger.warning("[chat] document outline failed: %s", exc)
    return note or None


def _with_attachments(conn, index: DocIndex, history: list[ChatMessage], member_id: str | None,
                      *, attachments_only: bool = False) -> DocIndex:
    """Documents attached anywhere in this conversation, and documents the Assistant worked on in
    recent turns, stay in scope ahead of search hits (a follow-up need not find them again)."""
    from app.chat.context import carried_documents

    ids: list[str] = []
    for msg in history:
        for f in msg.files or []:
            if f.document_id and f.document_id not in ids:
                ids.append(f.document_id)
    carried = ([] if attachments_only else
               [d["document_id"] for d in carried_documents(history) if d["document_id"] not in ids])
    ids += carried
    if not ids:
        return index
    rows = conn.execute(
        f"""
        SELECT d.document_id, d.title
        FROM documents d
        LEFT JOIN permissions p ON p.matter_id = d.matter_id
        WHERE d.document_id = ANY(%(ids)s) AND d.archived_at IS NULL AND {doc_read('d')}
        """,
        {"ids": ids, "member_id": member_id},
    ).fetchall()
    titles = {r["document_id"]: r["title"] for r in rows}
    index = add_documents_to_index(index, [(i, titles[i]) for i in carried if i in titles], attached=False)
    return add_documents_to_index(index, [(i, titles[i]) for i in ids if i in titles and i not in carried])


@router.post("/sessions/{session_id}/messages")
def send_message(
    session_id: str,
    req: ChatMessageCreate,
    member_id: str | None = Depends(resolve_member),
):
    """
    Send a user message and receive an SSE-streamed assistant response.
    The response includes text deltas, tool events, citations, and [DONE].
    """
    timing = TurnTiming("stream")
    check_rate_limit(
        f"chat:{member_id or 'anon'}",
        limit=settings.rate_limit_chat_per_minute,
        window_seconds=60.0,
    )
    with connect() as conn:
        session = _apply_choices(conn, _owned_session(conn, session_id, member_id), req.plan)
        chosen_playbook = _readable_playbook(conn, session.member_id, req)
        # Plan 40 S6: no playbook chosen → the router picks one (or none) while the turn is planned.
        auto_pick = None
        if chosen_playbook is None and req.auto_playbook and settings.skill_router_enabled and req.content.strip():
            from app.db.firm_context import ContextThreadPoolExecutor
            from app.playbooks.router import choose

            def _pick():
                with connect() as c2:
                    return choose(c2, session.member_id, req.content)
            auto_pick = ContextThreadPoolExecutor(max_workers=1).submit(_pick)

        audit.record("chat.prompt", member_id=member_id, object_type="chat_session", object_id=session_id,
                     matter_id=session.matter_id, detail={"prompt": req.content})
        # Persist the user message
        user_msg = append_message(
            conn,
            session_id,
            role=MessageRole.user,
            content=req.content,
            files=req.files,
        )

        # Load conversation history
        history = get_messages(conn, session_id)
        with timing.stage("planning"):
            asked = _for_retrieval(req, history)
            plan = _plan(conn, session, asked, history)
            skill = select_skill(plan.mode.value, plan.deliverable.value) if plan else None
        if auto_pick is not None:
            try:
                chosen_playbook = auto_pick.result(timeout=settings.skill_router_timeout + 1)
            except Exception:  # noqa: BLE001 - answer without a procedure
                chosen_playbook = None

        hits = []
        if not (plan and plan.ask):
            with timing.stage("retrieval"):
                try:
                    hits = _search_planned(conn, session, plan, asked.content)
                except Exception as exc:
                    logger.warning("[chat] retrieval failed: %s, request_id=%s", exc, timing.request_id)

        # Build document index from retrieval hits
        attachments_only = bool(plan and plan.scope.kind == "attachments")
        doc_index = _with_attachments(conn, build_doc_index_from_hits(hits), history, session.member_id,
                                      attachments_only=attachments_only)
        matter = _planned_matter(conn, session, plan)
        workspace = _workspace_scope(conn, session)
        page_note = ((_page_note(conn, req.files, session.member_id, history, attachments_only=attachments_only) or "")
                     + (turn_note(plan) if plan else "")
                     + _named_file_note(conn, req.content, session.member_id)
                     or None)

        # Reserve assistant message ID
        assistant_msg = append_message(
            conn,
            session_id,
            role=MessageRole.assistant,
            content="",  # Will be updated after streaming
            model=session.model,
        )
        model, model_problem = _turn_model(conn, session)

    def stream_response():
        """Generator that yields SSE events from the agent loop.

        If the client disconnects (the lawyer pressed Stop) the generator is closed
        at a ``yield``; the ``finally`` block still saves the partial answer.
        """
        # Emit session and message IDs
        yield sse_event("session_id", {
            "session_id": session_id,
            "assistant_message_id": assistant_msg.id,
        })

        full_text = ""
        all_events: list[dict[str, Any]] = []
        all_citations: list[dict[str, Any]] = []
        completed = False
        failed = False
        agent_timing = None
        # First: what the Assistant decided this turn is about. The composer chips show it; it is saved with the
        # answer so a reopened conversation shows what was used.
        plan_events = [plan.to_event()] if plan else []
        all_events.extend(plan_events)
        resume_state: dict[str, Any] | None = None
        if plan:
            yield sse_event("turn_plan", {k: v for k, v in plan_events[0].items() if k != "type"})
        if model and not model_problem:
            used = {"type": "model_used", "model": model, "chosen": bool(session.model)}
            plan_events.append(used)
            all_events.append(used)
            yield sse_event("model_used", {k: v for k, v in used.items() if k != "type"})

        with connect() as stream_conn:
            if model_problem:
                # The conversation's chosen model was withdrawn: say so; never answer with another model.
                yield sse_event("error", {"message": model_problem, "code": "model_not_approved"})
                yield sse_done()
                update_assistant_message(stream_conn, assistant_msg.id, content="",
                                         events=[*all_events, {"type": "error", "message": model_problem,
                                                               "code": "model_not_approved"}, timing.finish("model_unavailable")])
                return
            if plan and plan.ask:
                # Several matters fit and none is clearly meant: ask rather than answer from the wrong one.
                full_text = plan.ask["question"]
                timing.answer()
                all_events.append(timing.finish("clarify_scope"))
                yield sse_event("text_delta", {"text": full_text})
                yield sse_done()
                update_assistant_message(stream_conn, assistant_msg.id, content=full_text, events=all_events)
                audit.record("chat.answer", member_id=member_id, object_type="chat_session", object_id=session_id,
                             matter_id=session.matter_id, detail={"completed": True, "asked_scope": True,
                                                                  "chars": len(full_text)})
                return
            try:
                gen = run_chat_agent(
                    stream_conn,
                    req.content,
                    history,
                    doc_index,
                    model,
                    member_id=session.member_id,
                    mode=plan.mode.value if plan else (req.mode.value if req.mode else None),
                    hit_count=len(doc_index),
                    matter=matter,
                    workspace=workspace,
                    page_note=page_note,
                    web=_web_for(plan),
                    playbook=chosen_playbook,
                    open_document=req.open_document.model_dump() if req.open_document else None,
                    forum=_forum_for(plan),
                    skill=skill,
                    attachments_only=attachments_only,
                )
                try:
                    while True:
                        sse_chunk = next(gen)
                        # Parse SSE to collect full text
                        if sse_chunk.startswith("data: "):
                            data_str = sse_chunk[6:].strip()
                            if data_str and data_str != "[DONE]":
                                try:
                                    data = json.loads(data_str)
                                    if data.get("type") in ("text_delta", "text_final") and data.get("text"):
                                        timing.answer()
                                    if data.get("type") == "error":
                                        failed = True
                                    if data.get("type") == "text_delta":
                                        full_text += data.get("text", "")
                                    elif data.get("type") == "citation_data":
                                        all_citations.append(data)
                                    elif data.get("type") not in ("session_id", "done"):
                                        all_events.append(data)
                                except json.JSONDecodeError:
                                    pass
                        yield sse_chunk
                except StopIteration as e:
                    result = e.value or {}
                    full_text = result.get("full_text", full_text)
                    all_events = plan_events + list(result.get("events", all_events[len(plan_events):]))
                    all_citations = result.get("citations", all_citations)
                    resume_state = result.get("resume_state")
                    agent_timing = result.get("timings")
                    completed = True
                    outcome = "error" if failed else "needs_input" if resume_state else "completed"
                    all_events.append(timing.finish(outcome, agent_timing))

                # Auto-generate title if this is the first user message
                if not session.title:
                    try:
                        title = generate_chat_title(req.content)
                        patch_session(stream_conn, session_id, ChatSessionPatch(title=title))
                        yield sse_event("chat_title", {
                            "session_id": session_id,
                            "title": title,
                        })
                    except Exception as exc:
                        logger.warning("[chat] title generation failed: %s", exc)
            finally:
                if not completed:
                    all_events.extend([{"type": "stopped"}, timing.finish("interrupted", agent_timing)])
                audit.record("chat.answer", member_id=member_id, object_type="chat_session", object_id=session_id,
                             matter_id=session.matter_id, detail={
                                 "completed": completed and not failed,
                                 "timing": all_events[-1] if all_events[-1]["type"] == "turn_timing" else None,
                                 "cited_documents": sorted({str(c.get("document_id")) for c in all_citations if c.get("document_id")}),
                                 "chars": len(full_text),
                             })
                # Update the reserved assistant message with final (or partial) content
                try:
                    update_assistant_message(
                        stream_conn,
                        assistant_msg.id,
                        content=full_text,
                        events=all_events if all_events else None,
                        citations=all_citations if all_citations else None,
                    )
                    if resume_state:
                        set_resume_state(stream_conn, assistant_msg.id, resume_state)
                except Exception as exc:
                    logger.error("[chat] failed to save assistant message: %s", exc)

    return StreamingResponse(
        stream_response(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# Search mode: Ask the Firm inside a conversation, with the conversation's memory
# ---------------------------------------------------------------------------

def _require_ask() -> None:
    if not settings.feature_ask:
        raise HTTPException(status_code=404, detail="Search is not switched on")


def _search_scope(session: ChatSession) -> tuple[dict[str, str] | None, bool]:
    """What the conversation's search is limited to, and whether the lawyer chose it (else it may follow the topic)."""
    choice = (session.plan_choices or {}).get("scope") or {}
    if choice.get("kind") == "client" and choice.get("value"):
        return {"type": "client", "value": str(choice["value"])}, True
    if choice.get("kind") == "firm":
        return None, True
    if session.matter_id:
        return {"type": "matter", "value": session.matter_id}, True
    if session.workspace_kind == "matter" and session.workspace_id:
        return {"type": "matter", "value": session.workspace_id}, True
    return None, False


@router.post("/sessions/{session_id}/search")
def search_turn(session_id: str, req: SearchTurnCreate, member_id: str | None = Depends(resolve_member)):
    """Ask the firm's records inside a conversation, streamed: ``search_standalone``, ``search_evidence``,
    ``search_progress``, then ``search_result``. A follow-up is searched as a question that stands on its own."""
    _require_ask()
    with connect() as conn:
        _owned_session(conn, session_id, member_id)
    ask_routes._limit(member_id)
    with connect() as conn:
        session = _apply_choices(conn, _owned_session(conn, session_id, member_id), req.plan)
        audit.record("chat.prompt", member_id=member_id, object_type="chat_session", object_id=session_id,
                     matter_id=session.matter_id, detail={"prompt": req.content, "mode": "search"})
        earlier = get_messages(conn, session_id)
        append_message(conn, session_id, role=MessageRole.user, content=req.content,
                       events=[{"type": search_turns.QUESTION_EVENT}])
        answer_msg = append_message(conn, session_id, role=MessageRole.assistant, content="")
    turns = conversation.turns_from(earlier)

    def save(content: str, events: list[dict[str, Any]], citations: list[dict[str, Any]] | None = None) -> None:
        try:
            with connect() as conn:
                update_assistant_message(conn, answer_msg.id, content=content, events=events, citations=citations)
        except Exception as exc:
            logger.error("[chat] failed to save search answer: %s", exc)

    def stream():
        started = time.perf_counter()
        saved = failed = False
        try:
            yield sse_event("session_id", {"session_id": session_id, "assistant_message_id": answer_msg.id})
            rewritten = conversation.rewrite(req.content, turns)
            scope, chosen = _search_scope(session)
            if not chosen and rewritten.matter:
                scope = {"type": "matter", "value": rewritten.matter["matter_id"]}
            # "Searched for" is shown only when the words searched differ from the words typed.
            standalone = (rewritten.question if rewritten.used_context
                          and rewritten.question.casefold() != " ".join(req.content.split()).casefold() else "")
            yield sse_event("search_standalone", {"question": standalone})
            result: dict[str, Any] | None = None
            writing = False
            with connect() as search_conn:
                for step in ask_the_firm_stream(search_conn, rewritten.question, session.member_id, scope):
                    kind = step.get("type")
                    if kind == "evidence":
                        hits = step.get("hits") or []
                        found = {k: step.get(k) for k in ("resolved_scope", "people", "matter_cards", "panel")}
                        found["sources"] = [hit_payload_highlighted(h, rewritten.question, max_chars=380) for h in hits[:8]]
                        yield sse_event("search_evidence", found)
                    elif kind in ("key_finding", "delta") and not writing:
                        writing = True
                        yield sse_event("search_progress", {"phase": "writing"})
                    elif kind == "verifying":
                        yield sse_event("search_progress", {"phase": "verifying"})
                    elif kind == "final":
                        result = step["result"]
            if result is None:
                raise RuntimeError("search ended without an answer")
            result = ask_routes._publish(result, AskRequest(query=req.content), scope, session.member_id,
                                         time.perf_counter() - started, store=False)
            result["query"] = req.content
            if standalone:
                result["follow_up_query"] = turns[-1].question
                result["retrieval_query"] = standalone
            events = search_turns.events_for(result, standalone, [])
            save(search_turns.content_for(result), events, search_turns.citations_for(result) or None)
            saved = True
            yield sse_event("search_result", {"result": events[0]["result"], "standalone": standalone})
        except Exception as exc:  # the stream must end with a parseable event
            failed = True
            logger.warning("[chat] search turn failed: %s", type(exc).__name__)
            yield sse_event("error", {"message": "The firm's search did not finish. Try again in a few minutes."})
        finally:
            if not saved:
                save("", [{"type": "error", "message": "The firm's search did not finish."} if failed
                          else {"type": "stopped"}])
        yield sse_done()

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"})


@router.post("/sessions/{session_id}/messages/{message_id}/followups")
def search_followups(session_id: str, message_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Next questions to offer under a search answer; worked out once, after the answer is on screen."""
    _require_ask()
    with connect() as conn:
        _owned_session(conn, session_id, member_id)
        message = get_message(conn, session_id, message_id)
    if message is None:
        raise HTTPException(status_code=404, detail="Message not found")
    events = [dict(e) for e in message.events or []]
    found = next((e for e in events if e.get("type") == search_turns.RESULT_EVENT), None)
    if found is None:
        raise HTTPException(status_code=404, detail="Not a search answer")
    if found.get("followups"):
        return {"items": found["followups"]}
    result = found.get("result") or {}
    ideas = conversation.follow_up_ideas(found.get("standalone") or str(result.get("query") or ""), result)
    if ideas:
        found["followups"] = ideas
        with connect() as conn:
            set_message_events(conn, message_id, events)
    return {"items": ideas}


# ---------------------------------------------------------------------------
# Answers to a paused answer's questions: the same answer continues (plan 38, phase 3)
# ---------------------------------------------------------------------------

MAX_ANSWER_CHARS = 4000
MAX_PICKED_DOCUMENTS = 20


def _checked_answers(conn, items: list[dict[str, Any]], answers: dict[str, Any], member_id: str | None) -> list[dict]:
    """Each question answered, nothing else; choices among the offered ones; documents the member may open."""
    asked = {str(it.get("id")): it for it in items if isinstance(it, dict) and it.get("id") is not None}
    unknown = sorted(set(answers) - set(asked))
    if unknown:
        raise HTTPException(status_code=422, detail=f"Not a question that was asked: {', '.join(unknown)}")
    out: list[dict] = []
    for qid, item in asked.items():
        value = answers.get(qid)
        kind = item.get("kind") or "text"
        if kind == "documents":
            ids = [str(v) for v in value] if isinstance(value, list) else []
            if not ids or len(ids) > MAX_PICKED_DOCUMENTS:
                raise HTTPException(status_code=422, detail="Choose at least one document for every documents question.")
            rows = conn.execute(
                f"""SELECT d.document_id, d.title FROM documents d LEFT JOIN permissions p ON p.matter_id = d.matter_id
                    WHERE d.document_id = ANY(%(ids)s) AND {doc_read('d')}""",
                {"ids": ids, "member_id": member_id},
            ).fetchall()
            found = {r["document_id"]: r["title"] for r in rows}
            if set(ids) - set(found):  # unknown or not readable: the same answer either way
                raise HTTPException(status_code=404, detail="Document not found")
            out.append({"id": qid, "question": item.get("question"), "kind": kind,
                        "documents": [{"document_id": i, "title": found[i]} for i in ids]})
            continue
        text = str(value or "").strip()
        if not text:
            raise HTTPException(status_code=422, detail="Answer every question before continuing.")
        if len(text) > MAX_ANSWER_CHARS:
            raise HTTPException(status_code=422, detail="That answer is too long.")
        offered = [str(o.get("value")) for o in item.get("options") or [] if isinstance(o, dict)]
        if kind == "choice" and offered and text not in offered:
            raise HTTPException(status_code=422, detail="Choose one of the offered answers.")
        out.append({"id": qid, "question": item.get("question"), "kind": kind, "answer": text})
    return out


@router.post("/sessions/{session_id}/messages/{message_id}/inputs")
def answer_inputs(
    session_id: str,
    message_id: str,
    req: InputAnswers,
    member_id: str | None = Depends(resolve_member),
):
    """Continue an answer that paused for the lawyer's answers, streaming into the same message. 409 when it can no
    longer continue (a newer message was sent, or it was already continued): send the answers as a new message."""
    from app.chat.agent import index_from_state, resume_messages
    from app.chat.tools.document_tools import DocEntry

    timing = TurnTiming("resume")
    check_rate_limit(f"chat:{member_id or 'anon'}", limit=settings.rate_limit_chat_per_minute, window_seconds=60.0)
    with connect() as conn:
        session = _owned_session(conn, session_id, member_id)
        msg = get_message(conn, session_id, message_id)
        if not msg or msg.role != MessageRole.assistant:
            raise HTTPException(status_code=404, detail="Message not found")
        row = conn.execute("SELECT resume_state FROM chat_messages WHERE id = %s", (message_id,)).fetchone()
        saved = row["resume_state"] if row else None
        if not saved:
            raise HTTPException(status_code=409, detail="This answer can no longer continue. Send your answers as a message.")
        checked = _checked_answers(conn, saved.get("items") or [], req.answers, session.member_id)
        state = claim_resume_state(conn, session_id, message_id)
        if state is None:
            raise HTTPException(status_code=409, detail="This answer can no longer continue. Send your answers as a message.")
        index = index_from_state(state)
        picked = [(d["document_id"], d["title"]) for a in checked for d in a.get("documents", [])]
        # New labels after the saved ones: the saved messages already use doc-0 … doc-N.
        next_n = 1 + max((int(k.split("-")[1]) for k in index if k.split("-")[-1].isdigit()), default=-1)
        known = {e.document_id for e in index.values()}
        for document_id, title in picked:
            if document_id not in known:
                index[f"doc-{next_n}"] = DocEntry(f"doc-{next_n}", document_id, title, attached=True)
                known.add(document_id)
                next_n += 1
        slug_of = {e.document_id: slug for slug, e in index.items()}
        for_model = [{"id": a["id"], "question": a["question"],
                      "answer": a.get("answer") or [{"doc_id": slug_of[d["document_id"]], "title": d["title"]}
                                                    for d in a["documents"]]} for a in checked]
        shown = {"type": "inputs_answered", "answers": [
            {"id": a["id"], "question": a["question"],
             "answer": a.get("answer") or ", ".join(d["title"] for d in a["documents"])} for a in checked]}
        prior_events = [*(msg.events or []), shown]
        prior_text = msg.content or ""
        turn = state.get("turn") or {}
        audit.record("chat.inputs", member_id=member_id, object_type="chat_session", object_id=session_id,
                     matter_id=session.matter_id, detail={"message_id": message_id, "questions": len(checked),
                                                          "documents": [d for d, _ in picked]})
        model, model_problem = _turn_model(conn, session)
        if model_problem:
            raise HTTPException(status_code=409, detail=model_problem)

    def stream_response():
        yield sse_event("session_id", {"session_id": session_id, "assistant_message_id": message_id})
        yield sse_event("inputs_answered", {k: v for k, v in shown.items() if k != "type"})
        text, events, citations, completed, again = prior_text, [], [], False, None
        failed = False
        with connect() as stream_conn:
            try:
                gen = run_chat_agent(stream_conn, "", [], index, model, member_id=session.member_id,
                                     mode=turn.get("mode"), matter=turn.get("matter"), workspace=turn.get("workspace"),
                                     resume=resume_messages(state, for_model))
                try:
                    while True:
                        chunk = next(gen)
                        if chunk.startswith("data: ") and chunk[6:].strip() not in ("", "[DONE]"):
                            try:
                                data = json.loads(chunk[6:])
                            except json.JSONDecodeError:
                                data = {}
                            if data.get("type") in ("text_delta", "text_final") and data.get("text"):
                                timing.answer()
                            if data.get("type") == "error":
                                failed = True
                            if data.get("type") == "text_delta":
                                text += data.get("text", "")
                            elif data.get("type") not in ("session_id", "done", "citation_data", "text_final"):
                                events.append(data)
                        yield chunk
                except StopIteration as e:
                    result = e.value or {}
                    text = result.get("full_text") or text
                    events = list(result.get("events", events))
                    citations = list(result.get("citations") or [])
                    again = result.get("resume_state")
                    completed = True
                    outcome = "error" if failed else "needs_input" if again else "completed"
                    events.append(timing.finish(outcome, result.get("timings")))
            finally:
                if not completed:
                    events.extend([{"type": "stopped"}, timing.finish("interrupted")])
                audit.record("chat.answer", member_id=member_id, object_type="chat_session", object_id=session_id,
                             matter_id=session.matter_id, detail={"completed": completed and not failed, "resumed": True,
                                                                  "timing": events[-1],
                                                                  "chars": len(text)})
                try:
                    update_assistant_message(stream_conn, message_id, content=text, events=prior_events + events,
                                             citations=citations or None)
                    if again:
                        set_resume_state(stream_conn, message_id, again)
                except Exception as exc:
                    logger.error("[chat] failed to save the continued answer: %s", exc)

    return StreamingResponse(stream_response(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------------------
# Non-streaming convenience endpoint (for testing / simple clients)
# ---------------------------------------------------------------------------

@router.post("/sessions/{session_id}/ask")
def ask_sync(
    session_id: str,
    req: ChatMessageCreate,
    member_id: str | None = Depends(resolve_member),
):
    """
    Synchronous message endpoint — sends a message and returns the full
    assistant response as JSON (no streaming). Useful for testing.
    """
    from app.chat.agent import run_chat_agent_sync

    timing = TurnTiming("sync")
    with connect() as conn:
        session = _apply_choices(conn, _owned_session(conn, session_id, member_id), req.plan)
        chosen_playbook = _readable_playbook(conn, session.member_id, req)

        # Persist user message
        append_message(conn, session_id, role=MessageRole.user, content=req.content, files=req.files)
        history = get_messages(conn, session_id)
        sync_model, model_problem = _turn_model(conn, session)
        if model_problem:
            raise HTTPException(status_code=409, detail=model_problem)
        with timing.stage("planning"):
            asked = _for_retrieval(req, history)
            plan = _plan(conn, session, asked, history)
            skill = select_skill(plan.mode.value, plan.deliverable.value) if plan else None
        if plan and plan.ask:
            timing.answer()
            measured = timing.finish("clarify_scope")
            events = [plan.to_event(), measured]
            assistant_msg = append_message(conn, session_id, role=MessageRole.assistant, content=plan.ask["question"],
                                           events=events, model=session.model)
            return {"message": assistant_msg.model_dump(), "events": events, "citations": [], "timings": measured}

        with timing.stage("retrieval"):
            try:
                hits = _search_planned(conn, session, plan, asked.content)
            except Exception:
                hits = []

        attachments_only = bool(plan and plan.scope.kind == "attachments")
        doc_index = _with_attachments(conn, build_doc_index_from_hits(hits), history, session.member_id,
                                      attachments_only=attachments_only)
        note = ((_page_note(conn, req.files, session.member_id, history, attachments_only=attachments_only) or "")
                + (turn_note(plan) if plan else "")
                + _named_file_note(conn, req.content, session.member_id)
                or None)

        # Run agent synchronously
        result = run_chat_agent_sync(
            conn,
            req.content,
            history,
            doc_index,
            sync_model,
            member_id=session.member_id,
            mode=plan.mode.value if plan else (req.mode.value if req.mode else None),
            hit_count=len(doc_index),
            matter=_planned_matter(conn, session, plan),
            page_note=note,
            web=_web_for(plan),
            playbook=chosen_playbook,
            open_document=req.open_document.model_dump() if req.open_document else None,
            forum=_forum_for(plan),
            skill=skill,
            attachments_only=attachments_only,
        )
        if plan:
            result["events"] = [plan.to_event(), *(result.get("events") or [])]

        if result.get("full_text"):
            timing.answer()
        outcome = "needs_input" if result.get("resume_state") else "completed" if result.get("full_text") else "no_text"
        measured = timing.finish(outcome, result.get("timings"))
        result["events"] = [*(result.get("events") or []), measured]

        # Save assistant response
        assistant_msg = append_message(
            conn,
            session_id,
            role=MessageRole.assistant,
            content=result.get("full_text", ""),
            events=result.get("events"),
            citations=result.get("citations"),
            model=session.model,
        )
        if result.get("resume_state"):
            set_resume_state(conn, assistant_msg.id, result["resume_state"])

        # Auto-generate title
        if not session.title:
            try:
                title = generate_chat_title(req.content)
                patch_session(conn, session_id, ChatSessionPatch(title=title))
            except Exception:
                pass

    return {
        "message": assistant_msg.model_dump(),
        "events": result.get("events", []),
        "citations": result.get("citations", []),
        "timings": {**(result.get("timings") or {}), "request": measured},
    }


# ---------------------------------------------------------------------------
# Suggested edits: accept / reject, then export as tracked changes
# ---------------------------------------------------------------------------

class EditDecision(BaseModel):
    status: str


def _edit_groups(events: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [e for e in (events or []) if e.get("type") == "edit_proposals"]


@contextmanager
def _lock_edit_decisions(conn, message_id: str):
    # A version save commits independently. Keep the per-message lock across that commit so
    # concurrent accept/reject requests cannot overwrite the other request's decision list.
    key = f"chat-edit-decision:{message_id}"
    if not conn.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS locked", (key,)).fetchone()["locked"]:
        raise HTTPException(status_code=409, detail="Another edit decision is being saved. Try again shortly.")
    try:
        yield
    finally:
        conn.rollback()
        conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (key,))


def _apply_to_document(conn, group: dict[str, Any], edits: list[dict[str, Any]], member_id: str | None,
                       turn_id: str | None = None) -> dict | None:
    """Accepting writes the edits into the document as one clean version; each edit records the version it went into
    (``applied_version_id``) or why it could not be placed (``apply_error``)."""
    from app.documents.assistant_apply import apply_accepted
    from app.documents.editing import EditError

    try:
        out = apply_accepted(conn, group["document_id"], member_id, edits, group.get("instruction") or "",
                             turn_id=turn_id, proposed_version_id=group.get("version_id"))
    except EditError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)
    for edit in edits:
        if edit["id"] in out["applied"]:
            edit["applied_version_id"] = out["version_id"]
            edit["applied_version_number"] = out["version_number"]
            edit["applied_from_version_id"] = out["from_version_id"]
            edit.pop("apply_error", None)
        else:
            edit["apply_error"] = out["failed"].get(edit["id"], "it could not be placed")
    return out if out["version_id"] else None


@router.patch("/sessions/{session_id}/messages/{message_id}/edits/{edit_id}")
def decide_edit(
    session_id: str,
    message_id: str,
    edit_id: str,
    body: EditDecision,
    member_id: str | None = Depends(resolve_member),
):
    """Record the lawyer's decision on one suggested edit."""
    if body.status not in EDIT_STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {', '.join(EDIT_STATUSES)}")
    with connect() as conn, _lock_edit_decisions(conn, message_id):
        _owned_session(conn, session_id, member_id)
        msg = get_message(conn, session_id, message_id)
        if msg is None:
            raise HTTPException(status_code=404, detail="Message not found")
        events = list(msg.events or [])
        found = None
        found_group = None
        for group in _edit_groups(events):
            for edit in group.get("edits", []):
                if edit.get("id") == edit_id:
                    found, found_group = edit, group
        if found is None:
            raise HTTPException(status_code=404, detail="Edit not found")
        if found.get("applied_version_id") and body.status != "accepted":
            raise HTTPException(
                status_code=409,
                detail=f"This edit is already in the document (version {found.get('applied_version_number')}). "
                       "Restore an earlier version from History to undo it.")
        version = None
        # Edits to the document open in Word (no DMS id) are placed by the Word pane as tracked changes; the server
        # keeps the decision only (plan 38, phase 6.3).
        if body.status == "accepted" and not found.get("applied_version_id") and not found_group.get("read_only") \
                and found_group.get("document_id"):
            version = _apply_to_document(conn, found_group, [found], member_id, turn_id=message_id)
            if found.get("apply_error"):
                set_message_events(conn, message_id, events)
                raise HTTPException(status_code=409, detail=f"Could not apply this edit: {found['apply_error']}")
        found["status"] = body.status
        set_message_events(conn, message_id, events)
    audit.record("chat.edit_decision", member_id=member_id, object_type="chat_message", object_id=message_id,
                 detail={"edit_id": edit_id, "status": body.status, "version_id": (version or {}).get("version_id")})
    return found


class BulkEditDecision(BaseModel):
    status: str
    document_id: str


@router.patch("/sessions/{session_id}/messages/{message_id}/edits")
def decide_edits_bulk(
    session_id: str,
    message_id: str,
    body: BulkEditDecision,
    member_id: str | None = Depends(resolve_member),
):
    """Accept, reject or reset every edit to one document in this message (document-wide edits
    can number in the thousands)."""
    if body.status not in EDIT_STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {', '.join(EDIT_STATUSES)}")
    with connect() as conn, _lock_edit_decisions(conn, message_id):
        _owned_session(conn, session_id, member_id)
        msg = get_message(conn, session_id, message_id)
        if msg is None:
            raise HTTPException(status_code=404, detail="Message not found")
        events = list(msg.events or [])
        n = 0
        version = None
        failed: dict[str, str] = {}
        for group in _edit_groups(events):
            if group.get("document_id") != body.document_id:
                continue
            edits = group.get("edits", [])
            if body.status == "accepted" and not group.get("read_only") and group.get("document_id"):
                todo = [e for e in edits if not e.get("applied_version_id")]
                if todo:
                    version = _apply_to_document(conn, group, todo, member_id, turn_id=message_id) or version
                failed.update({e["id"]: e["apply_error"] for e in todo if e.get("apply_error")})
                for edit in edits:
                    if not edit.get("apply_error"):
                        edit["status"] = "accepted"
                        n += 1
                continue
            for edit in edits:
                if edit.get("applied_version_id"):
                    continue  # already in the document; History is where it is undone
                edit["status"] = body.status
                n += 1
        if not any(g.get("document_id") == body.document_id for g in _edit_groups(events)):
            raise HTTPException(status_code=404, detail="No edits for that document")
        set_message_events(conn, message_id, events)
        edits_out = [e for g in _edit_groups(events) if g.get("document_id") == body.document_id for e in g.get("edits", [])]
    audit.record("chat.edit_decision_bulk", member_id=member_id, object_type="chat_message", object_id=message_id,
                 detail={"document_id": body.document_id, "status": body.status, "count": n,
                         "version_id": (version or {}).get("version_id"), "failed": len(failed)})
    return {"updated": n, "status": body.status, "failed": failed, "edits": edits_out,
            "version_number": (version or {}).get("version_number")}


def _export_applied_redline(conn, document_id: str, accepted: list[dict], member_id: str | None) -> dict:
    """Edits already in the document: a Word redline of what they changed (before → after), for sharing. It does not
    touch the document."""
    from app.chat.tools.generation_tools import store_generated_bytes
    from app.documents import editing
    from app.editing.document import DOCX_MIME

    first = min(accepted, key=lambda e: e.get("applied_version_number") or 0)
    last = max(accepted, key=lambda e: e.get("applied_version_number") or 0)
    try:
        data, filename = editing.compare_docx(conn, document_id, member_id, first["applied_from_version_id"],
                                              last["applied_version_id"])
    except editing.EditError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)
    stored = store_generated_bytes(data, filename.rsplit(".", 1)[0], "docx", DOCX_MIME, member_id)
    return {**stored, "applied": len(accepted), "tracked_in_original": False, "redline": True,
            "version_id": last["applied_version_id"], "version_label": None}


def _export_paragraph_edits(conn, document_id: str, groups: list[dict], member_id: str | None) -> dict:
    """Accepted paragraph-anchored edits → tracked changes in the ORIGINAL Word file + a new version."""
    from app.chat.tools.generation_tools import store_generated_bytes
    from app.documents import create_version
    from app.drafting.docx_redline_generator import DocxRedlineGenerator
    from app.drafting.docx_tracked import apply_tracked_changes
    from app.editing.document import DOCX_MIME, load_editable
    from app.editing.engine import apply_plan

    doc = load_editable(conn, document_id, member_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    stale = [g for g in groups if g.get("version_id") and doc.version_id and g["version_id"] != doc.version_id]
    if stale:
        raise HTTPException(status_code=409, detail="The document has changed since these edits were proposed; ask again")
    ops = [{"op": e.get("op", "replace"), "pid": int(e["pid"]), "text": e.get("proposed") or ""}
           for g in groups for e in g.get("edits", []) if e.get("status") == "accepted" and isinstance(e.get("pid"), int)]
    if not ops:
        raise HTTPException(status_code=409, detail="Accept at least one edit first")
    title = f"{doc.title} (suggested edits)"
    if doc.source == "docx" and doc.docx:
        data, stats = apply_tracked_changes(doc.docx, ops, author="Precentis Assistant")
        applied = stats["replaced"] + stats["replaced_whole"] + stats["deleted"] + stats["inserted"]
    else:
        data = DocxRedlineGenerator().create_tracked_diff_docx(
            "\n\n".join(doc.paragraphs), "\n\n".join(apply_plan(doc.paragraphs, ops)), title=title)
        applied = len(ops)
    stored = store_generated_bytes(data, title, "docx", DOCX_MIME, member_id)
    storage_uri = None
    if doc.source == "docx":
        # The new version keeps a clean Word file of its own (changes accepted, formatting kept), so the
        # next edit reads paragraphs that match this version.
        from app.drafting.docx_tracked import accept_all
        from app.storage.blobs import store_file

        storage_uri = store_file(f"{document_id}.docx", accept_all(data), DOCX_MIME).storage_uri
    version = create_version(
        document_id, "\n\n".join(apply_plan(doc.paragraphs, ops)), source="assistant_edit",
        version_status="developing", storage_uri=storage_uri,
        change_summary=f"{applied} Assistant edits accepted: {groups[0].get('instruction', '')[:120]}",
        audit_event={"action": "document.edit", "member_id": member_id,
                     "detail": {"origin": "assistant", "mode": "export", "applied": applied}},
    )
    return {**stored, "applied": applied, "tracked_in_original": doc.source == "docx",
            "version_id": version.get("version_id"), "version_label": version.get("version_label")}


@router.post("/sessions/{session_id}/messages/{message_id}/edits/export")
def export_edits(
    session_id: str,
    message_id: str,
    document_id: str = Query(..., description="The edited document"),
    member_id: str | None = Depends(resolve_member),
):
    """Build a Word file showing the accepted edits as tracked changes."""
    from app.chat.tools.generation_tools import store_generated_bytes
    from app.drafting.docx_redline_generator import DocxRedlineGenerator

    with connect() as conn:
        _owned_session(conn, session_id, member_id)
        msg = get_message(conn, session_id, message_id)
        if msg is None:
            raise HTTPException(status_code=404, detail="Message not found")
        groups = [g for g in _edit_groups(msg.events) if g.get("document_id") == document_id]
        from app.documents.text_origin import source_info

        if source_info(conn, document_id)["format"] == "pdf":
            raise HTTPException(
                status_code=409,
                detail="This document is a PDF, which is read-only, so these suggestions are recommendations and "
                       "cannot be exported as tracked changes. Apply them in the Word original.")
        accepted = [e for g in groups for e in g.get("edits", []) if e.get("status") == "accepted"]
        if accepted and all(e.get("applied_version_id") for e in accepted):
            out = _export_applied_redline(conn, document_id, accepted, member_id)
            audit.record("chat.edit_export", member_id=member_id, object_type="chat_message", object_id=message_id,
                         detail={"document_id": document_id, "applied": out["applied"], "redline": True})
            return out
        if groups and all(g.get("anchoring") == "paragraph" for g in groups):
            out = _export_paragraph_edits(conn, document_id, groups, member_id)
            audit.record("chat.edit_export", member_id=member_id, object_type="chat_message", object_id=message_id,
                         detail={"document_id": document_id, "applied": out["applied"], "version_id": out["version_id"]})
            return out
        edits = [e for g in groups for e in g.get("edits", [])]
        if not any(e.get("status") == "accepted" for e in edits):
            raise HTTPException(status_code=409, detail="Accept at least one edit first")
        row = conn.execute("SELECT title FROM documents WHERE document_id = %s", (document_id,)).fetchone()
        pages = fetch_document_pages(conn, document_id)
    if not pages:
        raise HTTPException(status_code=404, detail="Document text not available")

    original = strip_page_markers(paged_text(pages))
    revised, applied = apply_accepted_edits(original, edits)
    if applied == 0:
        raise HTTPException(status_code=409, detail="None of the accepted edits could be placed in the document")
    title = f"{(row or {}).get('title') or document_id} (suggested edits)"
    data = DocxRedlineGenerator().create_tracked_diff_docx(original, revised, title=title)
    stored = store_generated_bytes(
        data, title, "docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        member_id,
    )
    audit.record("chat.edit_export", member_id=member_id, object_type="chat_message", object_id=message_id,
                 detail={"document_id": document_id, "applied": applied})
    return {**stored, "applied": applied}
