"""What the Word pane calls (plan 38, phase 6). Mounted at /api/word with the Assistant feature.

Sign-in (plan 25's design, brought back for the editing pane): a dialog on Precentis's own address, where the browser
session is, asks for a one-time ticket (``/handoff/ticket``, five minutes, one use) and hands it to the pane; the pane
spends it once (``/handoff/exchange``) for a session of its own, sent as ``Authorization: Bearer``. That session
reaches ``app.auth.deps.ADDIN_PATHS`` only, and cannot ask for further tickets.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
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
            """SELECT v.version_id, v.version_number FROM documents d JOIN document_versions v
               ON v.version_id = d.current_version_id WHERE d.document_id = %s AND v.deleted_at IS NULL""", (doc_id,)).fetchone()
        taken = None
        if body.version_id:
            taken = conn.execute("SELECT version_id, version_number FROM document_versions "
                                 "WHERE document_id = %s AND version_id = %s AND deleted_at IS NULL",
                                 (doc_id, body.version_id)).fetchone()
    return {
        "document_id": doc["document_id"],
        "title": doc["title"],
        "matter_id": doc["matter_id"],
        "matter_code": doc["matter_code"],
        "matter_title": doc["matter_title"],
        "current_version": dict(current) if current else None,
        "file_version": dict(taken) if taken else None,
        "newer_saved": bool(body.version_id and current and current["version_id"] != body.version_id),
        "level": info["level"],
        "can_save": access.LEVELS.index(info["level"]) >= access.LEVELS.index("edit"),
    }


# ── saving back (plan 38, phase 6.4) ─────────────────────────────────────────

def _bytes(upload: UploadFile) -> bytes:
    from app.config import settings

    data = upload.file.read(settings.max_upload_file_mb * 1024 * 1024 + 1)
    if len(data) > settings.max_upload_file_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"Files are limited to {settings.max_upload_file_mb} MB")
    return data


@router.post("/save")
def save_version(
    document_id: str = Form(min_length=3, max_length=64),
    base_version_id: str | None = Form(default=None, max_length=64),
    confirm_stale_stamp: bool = Form(default=False),
    note: str = Form(default="", max_length=2000),
    file: UploadFile = File(...),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """The open Word file becomes the next version of its DMS document, through the same path as any new version
    (edit right, check-out lock, file type, tracked changes and comments read). If someone saved a newer version
    since this copy was taken, 409 says so; an explicit confirmation must name the current version."""
    from app.documents import editing

    doc_id = document_id.strip().upper()
    data = _bytes(file)
    with connect() as conn:
        title = conn.execute("SELECT title FROM documents WHERE document_id = %s", (doc_id,)).fetchone()
        name = file.filename or (title["title"] if title else "document.docx")
        if not name.lower().endswith(".docx"):
            name = f"{name}.docx"
        try:
            out = editing.upload_version(conn, doc_id, member_id, name, data, base_version_id,
                                         note=note.strip() or "Saved from Word", confirm_stale_stamp=confirm_stale_stamp)
        except editing.EditError as exc:
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail, **(getattr(exc, "extra", None) or {})}) from exc
    return {"document_id": doc_id, "version_id": out.get("version_id"), "version_number": out.get("version_number")}


@router.get("/matters")
def matters(q: str = Query(default="", max_length=200), member_id: str | None = Depends(resolve_member)) -> dict:
    """Matters this person can see, to file the open document in."""
    from app.context.tools import list_matters

    with connect() as conn:
        return {"items": list_matters(conn, member_id, {"query": q, "limit": 20})["matters"]}


@router.post("/file", status_code=201)
def file_document(
    matter_id: str = Form(min_length=3, max_length=64),
    file: UploadFile = File(...),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """File the open Word document in a matter, through the normal upload path (same rules, same indexing). The pane
    then writes the new document's identity into the file, so saving later makes versions of it."""
    import io

    from app.api.routers.uploads import _require_matter_access
    from app.ingest.upload_batch import create_upload_batch, process_upload_batch

    _require_matter_access(matter_id, member_id)
    name = file.filename or "document.docx"
    batch = create_upload_batch(matter_id=matter_id, files=[(name, io.BytesIO(_bytes(file)))], created_by=member_id,
                                container_kind="matter", container_id=matter_id)
    result = process_upload_batch(batch["batch_id"], created_by=member_id)
    row = ((result.get("batch") or {}).get("files") or [{}])[0]
    if not row.get("document_id"):
        raise HTTPException(status_code=422, detail=row.get("error") or "The document could not be filed")
    with connect() as conn:
        version = conn.execute("SELECT current_version_id FROM documents WHERE document_id = %s", (row["document_id"],)).fetchone()
    audit.record("word.file", member_id=member_id, object_type="document", object_id=row["document_id"], matter_id=matter_id,
                 detail={"status": row.get("status")})
    return {"document_id": row["document_id"], "version_id": version["current_version_id"] if version else None,
            "status": row.get("status")}
