"""Mailboxes through Nango, folders linked to matters, and the firm's administrator consent (plan 25, part B).

Mounted at /api/connectors when mailbox sync is switched on (``FEATURE_MAIL_SYNC``). Nango's webhook and Microsoft's
consent return are on ``public_router``: neither caller has a Precentis identity, so the webhook is checked by its
signature and the consent return by the one-time state we sent.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.access import AccessError
from app.audit import events as audit
from app.auth.deps import resolve_member
from app.connectors import ConnectorError, mailboxes, nango
from app.db.connection import connect

router = APIRouter(tags=["connectors"])
public_router = APIRouter(tags=["connectors"])
SERVICE = "connectors"


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except (ConnectorError, AccessError) as exc:
            conn.rollback()
            status = getattr(exc, "status", None) or getattr(exc, "status_code", 400)
            raise HTTPException(status_code=status, detail={"message": str(getattr(exc, "detail", None) or exc)}) from exc


class StartBody(BaseModel):
    provider: Literal["microsoft", "google"]


class LinkBody(BaseModel):
    connection_id: str = Field(min_length=4, max_length=40)
    folder_id: str = Field(min_length=1, max_length=500)
    folder_name: str = Field(min_length=1, max_length=300)
    matter_id: str = Field(min_length=1, max_length=64)


class GoogleTrusted(BaseModel):
    domain: str = Field(min_length=3, max_length=200)


@router.get("/health")
def connectors_health() -> dict:
    return {"service": SERVICE, "status": "ok", "nango": nango.configured()}


@router.get("/mailboxes")
def get_mailboxes(member_id: str | None = Depends(resolve_member)) -> dict:
    """Your connected mailboxes."""
    return {"items": _run(mailboxes.my_connections, member_id), "nango": nango.configured()}


@router.post("/mailboxes", status_code=201)
def post_mailbox(body: StartBody, member_id: str | None = Depends(resolve_member)) -> dict:
    """Start connecting your mailbox: open the returned ``connect_link`` to sign in to Microsoft or Google."""
    return _run(mailboxes.start_connection, member_id, body.provider)


@router.delete("/mailboxes/{connection_id}")
def delete_mailbox(connection_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Disconnect: Nango forgets the tokens, every folder link of this mailbox ends. Nothing filed is removed."""
    return _run(mailboxes.disconnect, member_id, connection_id)


@router.get("/mailboxes/{connection_id}/folders")
def get_folders(connection_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(mailboxes.folders, member_id, connection_id)}


@router.post("/links", status_code=201)
def post_link(body: LinkBody, member_id: str | None = Depends(resolve_member)) -> dict:
    """File what lands in this folder (or Gmail label) into this matter, as you."""
    return _run(mailboxes.link_folder, member_id, body.connection_id, body.folder_id, body.folder_name, body.matter_id)


@router.get("/matters/{matter_id}/links")
def get_matter_links(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(mailboxes.matter_links, member_id, matter_id)}


@router.delete("/links/{link_id}")
def delete_link(link_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(mailboxes.unlink, member_id, link_id)


@router.post("/links/{link_id}/sync")
def post_sync(link_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Sync this folder now instead of waiting for the next round."""
    return _run(mailboxes.sync_now, member_id, link_id)


@router.get("/consent")
def get_consent(member_id: str | None = Depends(resolve_member)) -> dict:
    """Whether the firm's Microsoft 365 / Google administrator has approved the app."""
    return _run(lambda conn: mailboxes.consent_status(conn))


@router.post("/microsoft/consent")
def post_microsoft_consent(member_id: str | None = Depends(resolve_member)) -> dict:
    """The one link the firm's Microsoft 365 administrator opens to approve the app for the whole firm."""
    return _run(mailboxes.microsoft_consent_url, member_id)


@router.post("/google/trusted")
def post_google_trusted(body: GoogleTrusted, member_id: str | None = Depends(resolve_member)) -> dict:
    """Record that the Workspace administrator has trusted the app in the Google Admin console."""
    return _run(mailboxes.google_trusted, member_id, body.domain)


# ── no Precentis identity: checked by signature, or by the state we sent ─────

@public_router.post("/nango/webhook")
async def nango_webhook(request: Request) -> dict:
    body = await request.body()
    if not nango.verify_webhook(body, request.headers.get("x-nango-hmac-sha256")):
        audit.record("mailbox.webhook", member_id=None, outcome="denied", detail={"reason": "bad signature"})
        raise HTTPException(status_code=401, detail="Bad signature")
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Not JSON") from exc
    payload = payload if isinstance(payload, dict) else {}
    # The webhook names a connection; it is handled as that connection's firm (unknown: no firm, finds nothing).
    from starlette.concurrency import run_in_threadpool

    from app.auth import public_firm
    from app.db.firm_context import use_firm

    tags = payload.get("tags") if isinstance(payload.get("tags"), dict) else {}
    firm = await run_in_threadpool(public_firm.firm_for_mail_connection, tags.get("precentis_connection"),
                                   payload.get("connectionId"))
    with use_firm(firm), connect() as conn:
        return mailboxes.handle_webhook(conn, payload)


@public_router.get("/microsoft/consent/callback")
def microsoft_consent_callback(request: Request) -> RedirectResponse:
    from app.auth import public_firm
    from app.db.firm_context import use_firm

    firm = public_firm.firm_for_consent_state(request.query_params.get("state"))
    with use_firm(firm), connect() as conn:
        target = mailboxes.microsoft_consent_returned(conn, dict(request.query_params))
    return RedirectResponse(target, status_code=302)
