"""The agent side of the agent protocol, ``/api/agent`` (plan 34). Off with FEATURE_AGENT_PROTOCOL=false.

Only a key bound to a registered agent reaches these routes (scope ``agent``); a person's session or any other key is
refused with ``not_an_agent_key``. Errors are ``{"detail": {"code", "message", "field"?, "retry_after"?}}``, or RFC 9457
problem documents for a client that sends ``Accept: application/problem+json`` (``app.agents.problems``, plan 35 C1).
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Header, Query
from fastapi.responses import JSONResponse

from app.agents import AgentError, events, http, manifest, problems, proposals, runtime, telemetry
from app.db.connection import connect

router = APIRouter(tags=["agent"])
SERVICE = "agent"


def _run(fn, *args, **kwargs):
    try:
        with telemetry.span(f"precentis.agent {fn.__name__}"):
            agent = runtime.require_agent()
            with connect() as conn:
                return fn(conn, agent, *args, **kwargs)
    except AgentError as exc:
        raise http(exc) from exc


@router.get("/health")
def health() -> dict:
    return {"service": SERVICE, "status": "ok"}


@router.get("/problems")
def get_problems() -> dict:
    """Every error code an agent can meet, with its status and title (the ``type`` of a problem document points here)."""
    return problems.catalogue()


@router.get("/manifest")
def get_manifest() -> dict:
    return _run(manifest.build)


@router.get("/matters/{matter}/workspace")
def get_workspace(matter: str) -> dict:
    return _run(manifest.workspace, matter)


@router.post("/proposals/validate")
def post_validate(body: dict[str, Any] = Body(...)) -> dict:
    return _run(proposals.validate, body)


@router.post("/proposals", status_code=201)
def post_proposal(body: dict[str, Any] = Body(...), idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    """The idempotency key may come in the body (precentis.agent/1) or in the ``Idempotency-Key`` header
    (draft-ietf-httpapi-idempotency-key-header). Reusing a header key for a different request is 422, as the draft
    says; the body field keeps /1's 409."""
    try:
        header_key = problems.idempotency_header(idempotency_key)
    except ValueError as exc:
        raise http(AgentError(422, "payload_invalid", f"Idempotency-Key: {exc}", field="Idempotency-Key")) from exc
    if header_key is not None:
        given = body.get("idempotency_key")
        if given not in (None, "") and given != header_key:
            raise http(AgentError(422, "idempotency_mismatch", "The Idempotency-Key header and the body's idempotency_key differ",
                                  field="Idempotency-Key"))
        body = {**body, "idempotency_key": header_key}
    try:
        with telemetry.span("precentis.agent create", {"precentis.idempotency": header_key is not None or bool(body.get("idempotency_key"))}) as sp:
            agent = runtime.require_agent()
            with connect() as conn:
                made, replayed = proposals.create(conn, agent, body)
            sp.set_attribute("precentis.proposal.id", made["proposal_id"])
            sp.set_attribute("precentis.replayed", replayed)
    except AgentError as exc:
        if header_key is not None and exc.code == "idempotency_conflict":
            exc = AgentError(422, "idempotency_key_reused", "That Idempotency-Key was used for a different request", field="Idempotency-Key")
        raise http(exc) from exc
    if replayed:
        return JSONResponse(status_code=200, content=_jsonable({**made, "replayed": True}))
    return {**made, "replayed": False}


@router.get("/proposals")
def get_proposals(status: str | None = Query(default=None, max_length=30), matter: str | None = Query(default=None, max_length=80),
                  run_id: str | None = Query(default=None, max_length=100), limit: int = Query(default=50, ge=1, le=100)) -> dict:
    return _run(proposals.agent_list, status=status, matter=matter, run_id=run_id, limit=limit)


@router.get("/proposals/{proposal_id}")
def get_proposal(proposal_id: str) -> dict:
    return _run(proposals.agent_get, proposal_id)


@router.post("/proposals/{proposal_id}/withdraw")
def post_withdraw(proposal_id: str) -> dict:
    return _run(proposals.withdraw, proposal_id)


@router.get("/events")
def get_events(after: str | None = Query(default=None, max_length=20), limit: int = Query(default=100, ge=1, le=200),
               matter: str | None = Query(default=None, max_length=80)) -> dict:
    return _run(events.feed, after=after, limit=limit, matter=matter)


@router.get("/feedback")
def get_feedback() -> dict:
    return _run(proposals.feedback)


def _jsonable(value):
    from fastapi.encoders import jsonable_encoder

    return jsonable_encoder(value)
