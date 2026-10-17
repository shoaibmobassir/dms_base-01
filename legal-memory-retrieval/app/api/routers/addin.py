"""What the Outlook and Word add-ins call (plan 25, part C). Mounted at /api/addin.

An add-in signs in with a one-time ticket (``app.auth.handoff``) and its session reaches these routes only, so each
one here is shaped for the add-in and runs through the same rules as the web app: the same matter access, the same
upload path, the same audit trail.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from app import addin as addin_svc
from app.auth.deps import resolve_member
from app.db.connection import connect

router = APIRouter(tags=["addin"])
SERVICE = "addin"


@router.get("/health")
def addin_health() -> dict:
    return {"service": SERVICE, "status": "ok"}


@router.get("/me")
def addin_me(member_id: str | None = Depends(resolve_member)) -> dict:
    """Who the add-in is signed in as."""
    if not member_id:
        raise HTTPException(status_code=401, detail="Sign in from the add-in first")
    with connect() as conn:
        row = conn.execute("SELECT member_id, name, email, role, office FROM members WHERE member_id = %s", (member_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="Unknown person")
    return dict(row)


# ── Outlook: where a message is filed, where it should go, file it ───────────

def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except addin_svc.AddinError as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail={"message": str(exc)}) from exc


class FileBody(BaseModel):
    matter_id: str = Field(min_length=1, max_length=64)
    eml_base64: str = Field(min_length=8)


@router.get("/outlook/suggest")
def outlook_suggest(
    message_id: str | None = Query(default=None, max_length=1000),
    subject: str | None = Query(default=None, max_length=1000),
    people: list[str] = Query(default=[]),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """Where this message is already filed (that you can see), and matters it probably belongs to, with the reason."""
    return _run(addin_svc.suggest, member_id, message_id=message_id, subject=subject, people=people[:50])


@router.get("/outlook/matters")
def outlook_matters(q: str = Query(min_length=2, max_length=200), member_id: str | None = Depends(resolve_member)) -> dict:
    """Matters you can file into, by number, reference, title or client."""
    return {"items": _run(addin_svc.search_matters, member_id, q)}


@router.post("/outlook/file", status_code=201)
def outlook_file(body: FileBody, member_id: str | None = Depends(resolve_member)) -> dict:
    """File the open message (its MIME source, base64) into a matter, with its attachments beside it."""
    return _run(addin_svc.file_message, member_id, body.matter_id, body.eml_base64)
