"""Integrations (plan 23, pile 2). Mounted at /api/integrations.

Webhooks: an administrator registers an address and the events it wants; deliveries are signed and retried.
Practice system: a service account brings clients and matters in, and asks what a record is called here.
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.auth import step_up
from app.auth.deps import resolve_member
from app.db.connection import connect
from app.integrations import webhooks

router = APIRouter(tags=["integrations"])


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except webhooks.WebhookError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


class EndpointCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    url: str = Field(min_length=8, max_length=2000)
    events: list[str] = Field(min_length=1, max_length=60)
    include_detail: bool = False


class EndpointUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    url: str | None = Field(default=None, max_length=2000)
    events: list[str] | None = Field(default=None, max_length=60)
    include_detail: bool | None = None
    active: bool | None = None


@router.get("/health")
def integrations_health() -> dict:
    return {"service": "integrations", "status": "ok"}


@router.get("/webhooks/events")
def get_webhook_events(member_id: str | None = Depends(resolve_member)) -> dict:
    """The kinds of event an endpoint can ask for."""
    return webhooks.catalog()


@router.get("/webhooks")
def get_webhooks(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(webhooks.list_endpoints, member_id)}


@router.post("/webhooks", status_code=201, dependencies=[Depends(step_up.required)])
def post_webhook(body: EndpointCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    """Register an endpoint. The answer carries its signing secret, which is not shown again."""
    return _run(webhooks.create, member_id, body.model_dump())


@router.patch("/webhooks/{endpoint_id}", dependencies=[Depends(step_up.required)])
def patch_webhook(endpoint_id: str, body: EndpointUpdate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(webhooks.update, member_id, endpoint_id, body.model_dump(exclude_unset=True))


@router.delete("/webhooks/{endpoint_id}", status_code=204)
def delete_webhook(endpoint_id: str, member_id: str | None = Depends(resolve_member)):
    _run(webhooks.delete, member_id, endpoint_id)
    return Response(status_code=204)


@router.post("/webhooks/{endpoint_id}/secret", dependencies=[Depends(step_up.required)])
def post_webhook_secret(endpoint_id: str, overlap: bool = Query(default=True), member_id: str | None = Depends(resolve_member)) -> dict:
    """Replace the signing secret. By default the old one still signs beside the new for 24 hours while the receiver
    switches; ``overlap=false`` (a leaked secret) stops it at once."""
    return _run(webhooks.replace_secret, member_id, endpoint_id, overlap=overlap)


@router.post("/webhooks/{endpoint_id}/test")
def post_webhook_test(endpoint_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Send a test message now and report what the receiver answered."""
    return _run(webhooks.send_test, member_id, endpoint_id)


@router.get("/webhooks/{endpoint_id}/deliveries")
def get_webhook_deliveries(endpoint_id: str, limit: int = Query(default=50, ge=1, le=200), member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(webhooks.deliveries, member_id, endpoint_id, limit)}


@router.post("/webhooks/deliveries/{delivery_id}/redeliver")
def post_webhook_redeliver(delivery_id: int, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(webhooks.redeliver, member_id, delivery_id)


# ── clients and matters from a practice system ───────────────────────────────

class PracticeClient(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    industry: str | None = Field(default=None, max_length=100)
    headquarters: str | None = Field(default=None, max_length=100)


class PracticeMatter(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    client_source_id: str | None = Field(default=None, max_length=120)
    lead_email: str | None = Field(default=None, max_length=200)
    number: str | None = Field(default=None, max_length=60)
    status: str = "open"
    practice_area: str | None = Field(default=None, max_length=120)
    matter_type: str | None = Field(default=None, max_length=120)
    opposing_party: str | None = Field(default=None, max_length=500)
    opened_date: date | None = None
    closed_date: date | None = None
    outcome: str | None = Field(default=None, max_length=2000)


def _practice(fn, *args):
    from app.firm import FirmError

    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args))
        except FirmError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.put("/practice/{system}/clients/{source_id}")
def put_practice_client(system: str, source_id: str, body: PracticeClient, member_id: str | None = Depends(resolve_member)) -> dict:
    """The practice system says: this is my client. Made here the first time, brought up to date after that."""
    from app.integrations import practice

    return _practice(practice.upsert_client, member_id, system, source_id, body.model_dump())


@router.put("/practice/{system}/matters/{source_id}")
def put_practice_matter(system: str, source_id: str, body: PracticeMatter, member_id: str | None = Depends(resolve_member)) -> dict:
    """The practice system says: this is my matter, for that client, led by this person, open or closed."""
    from app.integrations import practice

    data = body.model_dump()
    for key in ("opened_date", "closed_date"):
        data[key] = data[key].isoformat() if data[key] else None
    return _practice(practice.upsert_matter, member_id, system, source_id, data)


@router.get("/practice/{system}/{kind}/{source_id}")
def get_practice_record(system: str, kind: Literal["clients", "matters"], source_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """What this firm calls the record the practice system calls ``source_id``."""
    from app.integrations import practice

    return _practice(practice.lookup, member_id, system, kind, source_id)
