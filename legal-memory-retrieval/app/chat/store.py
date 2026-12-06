"""
Chat store: PostgreSQL-backed CRUD for chat sessions and messages.
Clean-room independent implementation for FirmOS legal assistant chatbot.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from psycopg.types.json import Jsonb

from app.chat.models import (
    ChatMessage,
    ChatSession,
    ChatSessionCreate,
    ChatSessionPatch,
    FileAttachment,
    MessageRole,
    SessionStatus,
)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _gen_id() -> str:
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# Session CRUD
# ---------------------------------------------------------------------------

def create_session(conn, req: ChatSessionCreate) -> ChatSession:
    """Create a new chat session."""
    session_id = _gen_id()
    now = _now_utc()
    conn.execute(
        """
        INSERT INTO chat_sessions (id, title, matter_id, model, member_id, status, created_at, updated_at,
                                   workspace_kind, workspace_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (session_id, req.title, req.matter_id, req.model, req.member_id, "active", now, now,
         req.workspace_kind, req.workspace_id),
    )
    conn.commit()
    return ChatSession(
        id=session_id,
        title=req.title,
        matter_id=req.matter_id,
        workspace_kind=req.workspace_kind,
        workspace_id=req.workspace_id,
        model=req.model,
        member_id=req.member_id,
        status=SessionStatus.active,
        created_at=now,
        updated_at=now,
    )


def get_session(conn, session_id: str) -> ChatSession | None:
    """Fetch a single chat session by ID."""
    row = conn.execute(
        "SELECT * FROM chat_sessions WHERE id = %s", (session_id,)
    ).fetchone()
    if not row:
        return None
    return _row_to_session(row)


def list_sessions(
    conn,
    member_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[ChatSession]:
    """List chat sessions, optionally filtered by member_id, newest first."""
    listing = """
        SELECT s.*, m.matter_code,
               (SELECT left(cm.content, 300) FROM chat_messages cm
                 WHERE cm.session_id = s.id AND cm.role = 'user'
                 ORDER BY cm.created_at LIMIT 1) AS first_question
        FROM chat_sessions s LEFT JOIN matters m ON m.matter_id = s.matter_id
    """
    if member_id:
        rows = conn.execute(
            listing + """
            WHERE s.member_id = %s AND s.status = 'active'
            ORDER BY s.updated_at DESC
            LIMIT %s OFFSET %s
            """,
            (member_id, limit, offset),
        ).fetchall()
    else:
        rows = conn.execute(
            listing + """
            WHERE s.status = 'active'
            ORDER BY s.updated_at DESC
            LIMIT %s OFFSET %s
            """,
            (limit, offset),
        ).fetchall()
    return [_row_to_session(r) for r in rows]


def patch_session(conn, session_id: str, patch: ChatSessionPatch) -> ChatSession | None:
    """Update mutable fields on a chat session."""
    existing = get_session(conn, session_id)
    if not existing:
        return None
    updates: dict[str, Any] = {}
    if patch.title is not None:
        updates["title"] = patch.title
    if patch.model is not None:
        updates["model"] = patch.model
    if patch.status is not None:
        updates["status"] = patch.status.value
    if patch.matter_id is not None:
        updates["matter_id"] = patch.matter_id or None
    if not updates and patch.pinned is None:
        return existing
    if patch.pinned is not None:
        # Pinning is not an edit to the conversation: it leaves updated_at alone.
        conn.execute(
            "UPDATE chat_sessions SET pinned_at = CASE WHEN %s THEN coalesce(pinned_at, now()) END WHERE id = %s",
            (patch.pinned, session_id),
        )
        if not updates:
            conn.commit()
            return get_session(conn, session_id)
    updates["updated_at"] = _now_utc()
    set_clause = ", ".join(f"{k} = %s" for k in updates)
    values = list(updates.values()) + [session_id]
    conn.execute(
        f"UPDATE chat_sessions SET {set_clause} WHERE id = %s",  # noqa: S608
        values,
    )
    conn.commit()
    return get_session(conn, session_id)


def set_plan_choices(conn, session_id: str, choices: dict[str, Any], matter_id: str | None | bool = False) -> None:
    """Save the conversation's chip choices (and, when ``matter_id`` is not False, its matter)."""
    if matter_id is False:
        conn.execute("UPDATE chat_sessions SET plan_choices = %s WHERE id = %s", (Jsonb(choices), session_id))
    else:
        conn.execute("UPDATE chat_sessions SET plan_choices = %s, matter_id = %s WHERE id = %s",
                     (Jsonb(choices), matter_id, session_id))
    conn.commit()


def delete_session(conn, session_id: str) -> bool:
    """Soft-delete a session by setting status to 'archived'."""
    result = conn.execute(
        "UPDATE chat_sessions SET status = 'archived', updated_at = %s WHERE id = %s",
        (_now_utc(), session_id),
    )
    conn.commit()
    return result.rowcount > 0


# ---------------------------------------------------------------------------
# Message CRUD
# ---------------------------------------------------------------------------

def title_from(text: str, limit: int = 70) -> str:
    """A conversation name from its first question: one line, cut at a word near ``limit`` characters."""
    line = " ".join((text or "").split())
    if len(line) <= limit:
        return line
    cut = line[:limit].rsplit(" ", 1)[0]
    return (cut or line[:limit]).rstrip(",.;:") + "…"


def append_message(
    conn,
    session_id: str,
    role: MessageRole,
    content: str,
    *,
    files: list[FileAttachment] | None = None,
    events: list[dict[str, Any]] | None = None,
    citations: list[dict[str, Any]] | None = None,
    model: str | None = None,
) -> ChatMessage:
    """Append a new message to a chat session."""
    msg_id = _gen_id()
    now = _now_utc()
    files_json = json.dumps([f.model_dump() for f in files]) if files else None
    events_json = json.dumps(events) if events else None
    citations_json = json.dumps(citations) if citations else None
    conn.execute(
        """
        INSERT INTO chat_messages (id, session_id, role, content, files, events, citations, model, created_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (msg_id, session_id, role.value, content, files_json, events_json, citations_json, model, now),
    )
    # Touch session updated_at; a conversation with no name is named after its first question.
    conn.execute(
        """UPDATE chat_sessions SET updated_at = %s,
                  title = CASE WHEN (title IS NULL OR btrim(title) = '') AND %s = 'user' AND btrim(%s) <> ''
                               THEN %s ELSE title END
           WHERE id = %s""",
        (now, role.value, content, title_from(content), session_id),
    )
    conn.commit()
    return ChatMessage(
        id=msg_id,
        session_id=session_id,
        role=role,
        content=content,
        files=files,
        events=events,
        citations=citations,
        model=model,
        created_at=now,
    )


def update_assistant_message(
    conn,
    message_id: str,
    content: str,
    *,
    events: list[dict[str, Any]] | None = None,
    citations: list[dict[str, Any]] | None = None,
) -> None:
    """Update a reserved assistant message with final content."""
    events_json = json.dumps(events) if events else None
    citations_json = json.dumps(citations) if citations else None
    conn.execute(
        """
        UPDATE chat_messages SET content = %s, events = %s, citations = %s
        WHERE id = %s
        """,
        (content, events_json, citations_json, message_id),
    )
    conn.commit()


def set_resume_state(conn, message_id: str, state: dict[str, Any] | None) -> None:
    """Keep (or drop) what a paused answer needs to continue with the lawyer's answers."""
    conn.execute("UPDATE chat_messages SET resume_state = %s WHERE id = %s",
                 (Jsonb(state) if state else None, message_id))
    conn.commit()


def claim_resume_state(conn, session_id: str, message_id: str) -> dict[str, Any] | None:
    """Take a paused answer's saved state, once: it is cleared in the same statement, so two submissions of the same
    answers cannot both continue it. None when there is nothing to continue, or the conversation has moved on."""
    row = conn.execute(
        """
        WITH paused AS (
            SELECT m.id, m.resume_state FROM chat_messages m
            WHERE m.id = %(id)s AND m.session_id = %(session)s AND m.resume_state IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM chat_messages later
                              WHERE later.session_id = m.session_id AND later.created_at > m.created_at)
            FOR UPDATE
        )
        UPDATE chat_messages m SET resume_state = NULL FROM paused WHERE m.id = paused.id
        RETURNING paused.resume_state
        """,
        {"id": message_id, "session": session_id},
    ).fetchone()
    conn.commit()
    if not row:
        return None
    state = row["resume_state"] if isinstance(row, dict) else row[0]
    return json.loads(state) if isinstance(state, str) else state


def get_message(conn, session_id: str, message_id: str) -> ChatMessage | None:
    """One message of a session, or None."""
    row = conn.execute(
        "SELECT * FROM chat_messages WHERE id = %s AND session_id = %s",
        (message_id, session_id),
    ).fetchone()
    return _as_readable(conn, session_id, [_row_to_message(row)])[0] if row else None


def _as_readable(conn, session_id: str, messages: list[ChatMessage]) -> list[ChatMessage]:
    """Search answers whose sources the conversation's owner can no longer open are withheld (app/chat/search_turns)."""
    from app.chat import search_turns

    if not any(e.get("type") == search_turns.RESULT_EVENT for m in messages for e in m.events or []):
        return messages
    session = get_session(conn, session_id)
    return search_turns.visible(conn, session.member_id if session else None, messages)


def set_message_events(conn, message_id: str, events: list[dict[str, Any]]) -> None:
    """Replace a message's stored events (used when the lawyer accepts or rejects an edit)."""
    conn.execute(
        "UPDATE chat_messages SET events = %s WHERE id = %s",
        (json.dumps(events) if events else None, message_id),
    )
    conn.commit()


def get_messages(conn, session_id: str) -> list[ChatMessage]:
    """Fetch all messages for a session, in chronological order."""
    rows = conn.execute(
        """
        SELECT * FROM chat_messages
        WHERE session_id = %s
        ORDER BY created_at ASC
        """,
        (session_id,),
    ).fetchall()
    return _as_readable(conn, session_id, [_row_to_message(r) for r in rows])


# ---------------------------------------------------------------------------
# Row mappers
# ---------------------------------------------------------------------------

def _row_to_session(row: dict) -> ChatSession:
    return ChatSession(
        id=row["id"],
        title=row.get("title"),
        matter_id=row.get("matter_id"),
        workspace_kind=row.get("workspace_kind"),
        workspace_id=row.get("workspace_id"),
        model=row.get("model"),
        member_id=row.get("member_id"),
        pinned=row.get("pinned_at") is not None,
        plan_choices=row.get("plan_choices") or {},
        matter_code=row.get("matter_code"),
        first_question=row.get("first_question"),
        status=SessionStatus(row.get("status", "active")),
        created_at=row.get("created_at", _now_utc()),
        updated_at=row.get("updated_at", _now_utc()),
    )


def _row_to_message(row: dict) -> ChatMessage:
    files_raw = row.get("files")
    files = None
    if files_raw:
        parsed = json.loads(files_raw) if isinstance(files_raw, str) else files_raw
        files = [FileAttachment(**f) for f in parsed]
    events_raw = row.get("events")
    events = None
    if events_raw:
        events = json.loads(events_raw) if isinstance(events_raw, str) else events_raw
    citations_raw = row.get("citations")
    citations = None
    if citations_raw:
        citations = json.loads(citations_raw) if isinstance(citations_raw, str) else citations_raw
    return ChatMessage(
        id=row["id"],
        session_id=row["session_id"],
        role=MessageRole(row["role"]),
        content=row.get("content", ""),
        files=files,
        events=events,
        citations=citations,
        model=row.get("model"),
        resumable=row.get("resume_state") is not None,
        created_at=row.get("created_at", _now_utc()),
    )
