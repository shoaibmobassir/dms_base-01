"""What the Word pane calls (plan 38, phase 6). Mounted at /api/word with the Assistant feature.

Sign-in (plan 25's design, brought back for the editing pane): a dialog on Precentis's own address, where the browser
session is, asks for a one-time ticket (``/handoff/ticket``, five minutes, one use) and hands it to the pane; the pane
spends it once (``/handoff/exchange``) for a session of its own, sent as ``Authorization: Bearer``. That session
reaches ``app.auth.deps.ADDIN_PATHS`` only, and cannot ask for further tickets.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app import access
from app.audit import events as audit
from app.auth import handoff, sessions
from app.auth.deps import resolve_member
from app.db.connection import connect
from app.db.firm_context import use_firm
from app.observability.request_id import current_client_ip

router = APIRouter(tags=["word"])
# The one route that cannot ask for an identity: it is how the pane gets one; the one-time ticket is the credential.
public_router = APIRouter(tags=["word"])


class ExchangeBody(BaseModel):
    ticket: str = Field(min_length=10, max_length=200)


class IdentifyBody(BaseModel):
    document_id: str = Field(min_length=3, max_length=64)
    version_id: str | None = Field(default=None, max_length=64)


@router.get("/health")
def word_health() -> dict:
    return {"service": "word", "status": "ok"}


@router.post("/handoff/ticket")
def handoff_ticket(request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    """The signed-in browser asks for a one-time ticket to hand to the Word pane. Neither a key nor the pane's own
    session may ask, so a leaked token cannot keep making itself new sessions."""
    if not member_id:
        raise HTTPException(status_code=401, detail="Sign in first")
    if getattr(request.state, "key_id", None) or getattr(request.state, "session_kind", None) == "addin":
        raise HTTPException(status_code=403, detail="Ask for a sign-in ticket from Precentis in the browser")
    ticket, expires = handoff.create_ticket(member_id)
    audit.record("auth.handoff_ticket", member_id=member_id, detail={"purpose": "word"})
    return {"ticket": ticket, "expires_at": expires.isoformat(), "expires_in_seconds": handoff.TICKET_TTL_SECONDS}


@public_router.post("/handoff/exchange")
def handoff_exchange(body: ExchangeBody, request: Request) -> dict:
    """The pane spends its ticket for a session of its own."""
    from app.auth import throttle

    if not throttle.hit(f"handoff:{current_client_ip() or '-'}", limit=20, window_seconds=300):
        raise HTTPException(status_code=429, detail="Too many attempts; wait a few minutes")
    session = handoff.exchange_ticket(body.ticket, ip=current_client_ip() or None, user_agent=request.headers.get("user-agent"))
    if session is None:
        audit.record("auth.handoff_exchange", member_id=None, outcome="denied", detail={"reason": "unknown, used or expired ticket"})
        raise HTTPException(status_code=401, detail="This sign-in has expired or was already used. Sign in again.")
    with use_firm(session["firm_id"]):
        audit.record("auth.handoff_exchange", member_id=session["member_id"], detail={"kind": "word"})
    return session


@router.post("/logout", status_code=204)
def word_logout(request: Request) -> Response:
    """Sign the pane out: its bearer session ends at once."""
    header = request.headers.get("authorization") or ""
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    member = sessions.revoke(token) if token else None
    if member:
        audit.record("auth.sign_out", member_id=member, detail={"kind": "word"})
    return Response(status_code=204)


@router.get("/me")
def word_me(member_id: str | None = Depends(resolve_member)) -> dict:
    with connect() as conn:
        row = conn.execute("SELECT member_id, name, email, role FROM members WHERE member_id = %s", (member_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="Unknown person")
    return dict(row)


@router.post("/identify")
def identify(body: IdentifyBody, member_id: str | None = Depends(resolve_member)) -> dict:
    """The DMS document an open Word file says it is (its custom properties): what it is, where it is filed, the
    version the file was taken from and whether a newer one has been saved since, and what the person may do."""
    doc_id = body.document_id.strip().upper()
    with connect() as conn:
        try:
            info = access.require_document_level(conn, member_id, doc_id, "read", via="word")
        except access.AccessError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
        doc = conn.execute(
            """SELECT d.document_id, d.title, d.matter_id, m.matter_code, m.title AS matter_title
               FROM documents d LEFT JOIN matters m ON m.matter_id = d.matter_id WHERE d.document_id = %s""",
            (doc_id,)).fetchone()
        current = conn.execute(
            """SELECT version_id, version_number FROM document_versions
               WHERE document_id = %s AND deleted_at IS NULL ORDER BY version_number DESC LIMIT 1""", (doc_id,)).fetchone()
        taken = None
        if body.version_id:
            taken = conn.execute("SELECT version_id, version_number FROM document_versions WHERE document_id = %s AND version_id = %s",
                                 (doc_id, body.version_id)).fetchone()
    return {
        "document_id": doc["document_id"],
        "title": doc["title"],
        "matter_id": doc["matter_id"],
        "matter_code": doc["matter_code"],
        "matter_title": doc["matter_title"],
        "current_version": dict(current) if current else None,
        "file_version": dict(taken) if taken else None,
        "newer_saved": bool(taken and current and current["version_id"] != taken["version_id"]),
        "level": info["level"],
        "can_save": access.LEVELS.index(info["level"]) >= access.LEVELS.index("edit"),
    }
