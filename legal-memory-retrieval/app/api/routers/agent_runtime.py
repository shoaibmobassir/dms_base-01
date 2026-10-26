"""The agent side of the agent protocol, ``/api/agent`` (plan 34). Off with FEATURE_AGENT_PROTOCOL=false.

Only a key bound to a registered agent reaches these routes (scope ``agent``); a person's session or any other key is
refused with ``not_an_agent_key``. Errors are ``{"detail": {"code", "message", "field"?, "retry_after"?}}``.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query
from fastapi.responses import JSONResponse

from app.agents import AgentError, events, http, manifest, proposals, runtime
from app.db.connection import connect

router = APIRouter(tags=["agent"])
SERVICE = "agent"


def _run(fn, *args, **kwargs):
    try:
        agent = runtime.require_agent()
        with connect() as conn:
            return fn(conn, agent, *args, **kwargs)
    except AgentError as exc:
        raise http(exc) from exc


@router.get("/health")
def health() -> dict:
    return {"service": SERVICE, "status": "ok"}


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
def post_proposal(body: dict[str, Any] = Body(...)):
    made, replayed = _run(proposals.create, body)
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
