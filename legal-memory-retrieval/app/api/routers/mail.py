"""Email filing (plan 21, S13b): a matter's address, the hand-over point for the mail server, the filing inbox.

Mounted at /api/mail. ``/inbound`` is called by the firm's mail server, not by a person: it carries the shared
secret in ``X-Inbound-Secret`` and no member identity (see ``register_routers``, where it is mounted without one).
"""
from __future__ import annotations

import hmac
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from app.auth.deps import resolve_member
from app.config import settings
from app.db.connection import connect
from app.mail import inbound

router = APIRouter(tags=["mail"])
inbound_router = APIRouter(tags=["mail"])
SERVICE = "mail"


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except inbound.MailError as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail}) from exc


@router.get("/health")
def mail_health() -> dict:
    return {"service": SERVICE, "status": "ok", "inbound_ready": bool(inbound.domain() and getattr(settings, "mail_inbound_secret", ""))}


@router.get("/matters/{matter_id}/address")
def get_matter_address(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """The matter's own email address: mail sent to it by the firm's people is filed on the matter."""
    return _run(inbound.address_for, member_id, matter_id)


@router.post("/matters/{matter_id}/address")
def post_new_matter_address(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Replace the matter's address; the old one stops working."""
    return _run(inbound.new_address, member_id, matter_id)


@router.get("/inbox")
def get_inbox(status: Literal["pending", "filed", "discarded"] = Query(default="pending"), member_id: str | None = Depends(resolve_member)) -> dict:
    """Messages that arrived but could not be filed by themselves, each with the reason."""
    return {"service": SERVICE, "items": _run(inbound.inbox, member_id, status)}


class FileBody(BaseModel):
    matter_id: str = Field(min_length=1, max_length=64)


class DiscardBody(BaseModel):
    reason: str = Field(default="", max_length=500)


@router.post("/inbox/{inbox_id}/file")
def post_file_held(inbox_id: str, body: FileBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(inbound.file_held, member_id, inbox_id, body.matter_id)


@router.post("/inbox/{inbox_id}/discard")
def post_discard_held(inbox_id: str, body: DiscardBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(inbound.discard_held, member_id, inbox_id, body.reason)


@inbound_router.post("/inbound")
async def post_inbound(request: Request, x_inbound_secret: str | None = Header(default=None),
                       to: list[str] = Query(default_factory=list, description="the addresses the server accepted it for"),
                       sender: str | None = Query(default=None, alias="from")) -> dict:
    """Hand a received message over (the body is the raw message). Answers whether it was filed or is waiting, and why."""
    secret = getattr(settings, "mail_inbound_secret", "") or ""
    if not secret or not inbound.domain():
        raise HTTPException(status_code=404, detail="Filing by email is not set up")
    if not x_inbound_secret or not hmac.compare_digest(x_inbound_secret, secret):
        raise HTTPException(status_code=401, detail="Wrong or missing X-Inbound-Secret")
    limit = settings.max_upload_file_mb * 1024 * 1024
    raw = await request.body()
    if len(raw) > limit:
        raise HTTPException(status_code=413, detail=f"Messages are limited to {settings.max_upload_file_mb} MB")
    # The filing address names the matter and so the firm; a message for no known address waits in the
    # default firm's held mail.
    from starlette.concurrency import run_in_threadpool

    from app.auth import public_firm
    from app.db.firm_context import set_firm

    set_firm(await run_in_threadpool(public_firm.firm_for_filing_tokens, inbound.tokens_in(to)) or settings.default_firm_id)
    return _run(inbound.receive, raw, to, sender)
