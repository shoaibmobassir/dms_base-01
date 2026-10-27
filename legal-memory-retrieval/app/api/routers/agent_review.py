"""The people's side of the agent protocol (plan 34): the register of agents (``/api/agents``) and the proposals
waiting for decision (``/api/approvals``).

Decisions are made by a signed-in person, never by a key of any scope (G5): a request carrying a key is refused, and
with sign-in on a browser session is required. A development server (sign-in off) trusts its caller, as everywhere.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request

from app.agents import AgentError, http, proposals, registry, standins
from app.auth.deps import resolve_member
from app.config import settings
from app.db.connection import connect

agents_router = APIRouter(tags=["agents"])
approvals_router = APIRouter(tags=["approvals"])


def _run(fn, *args, **kwargs):
    try:
        with connect() as conn:
            return fn(conn, *args, **kwargs)
    except AgentError as exc:
        raise http(exc) from exc


def _person(request: Request, member_id: str | None) -> str | None:
    """A decision or a new agent key: a person at a screen, not a program."""
    if getattr(request.state, "key_id", None):
        raise http(AgentError(403, "key_not_allowed", "Decisions on agents' proposals are made by a signed-in person, not with a key"))
    if settings.auth_enabled and getattr(request.state, "session_kind", None) != "browser":
        raise http(AgentError(403, "key_not_allowed", "Sign in to decide"))
    return member_id


# ── the register ─────────────────────────────────────────────────────────────

@agents_router.get("/health")
def agents_health() -> dict:
    return {"service": "agents", "status": "ok"}


@agents_router.get("")
def list_agents(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"agents": _run(registry.list_agents, member_id)}


@agents_router.post("", status_code=201)
def register_agent(request: Request, body: dict[str, Any] = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(registry.register, _person(request, member_id), body)


@agents_router.get("/matters/{matter_id}")
def matter_policy(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(registry.matter_policy, member_id, matter_id)


@agents_router.put("/matters/{matter_id}")
def set_matter_policy(matter_id: str, request: Request, body: dict[str, Any] = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(registry.set_matter_policy, _person(request, member_id), matter_id, body.get("allowed"), body.get("reason"))


@agents_router.patch("/{agent_id}")
def update_agent(agent_id: str, request: Request, body: dict[str, Any] = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(registry.update, _person(request, member_id), agent_id, body, body.get("row_version"))


@agents_router.post("/{agent_id}/connect", status_code=201)
def connect_agent(agent_id: str, request: Request, body: dict[str, Any] = Body(default={}), member_id: str | None = Depends(resolve_member)) -> dict:
    days = body.get("expires_in_days", 90)
    return _run(registry.connect, _person(request, member_id), agent_id, label=body.get("label"), expires_in_days=days)


# ── proposals waiting for decision ───────────────────────────────────────────

@approvals_router.get("/health")
def approvals_health() -> dict:
    return {"service": "approvals", "status": "ok"}


@approvals_router.get("")
def list_proposals(status: str = Query(default="pending", max_length=30), matter: str | None = Query(default=None, max_length=80),
                   mine: bool = False, limit: int = Query(default=50, ge=1, le=200), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(proposals.reviewer_list, member_id, status=status, matter=matter, mine=mine, limit=limit)


@approvals_router.get("/count")
def waiting(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"waiting_for_me": _run(proposals.waiting_count, member_id)}


@approvals_router.get("/stand-in")
def get_stand_in(member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(standins.get, member_id)


@approvals_router.put("/stand-in")
def put_stand_in(request: Request, body: dict[str, Any] = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(standins.set_stand_in, _person(request, member_id), body.get("member_id"), body.get("until"), body.get("reason"))


@approvals_router.delete("/stand-in")
def delete_stand_in(request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(standins.clear, _person(request, member_id))


@approvals_router.post("/bulk-approve")
def bulk(request: Request, body: dict[str, Any] = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(proposals.bulk_approve, _person(request, member_id), body)


@approvals_router.get("/{proposal_id}")
def get_proposal(proposal_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(proposals.reviewer_get, member_id, proposal_id)


@approvals_router.post("/{proposal_id}/approve")
def approve(proposal_id: str, request: Request, body: dict[str, Any] = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(proposals.approve, _person(request, member_id), proposal_id, body)


@approvals_router.post("/{proposal_id}/reject")
def reject(proposal_id: str, request: Request, body: dict[str, Any] = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(proposals.reject, _person(request, member_id), proposal_id, body)


@approvals_router.post("/{proposal_id}/send-back")
def send_back(proposal_id: str, request: Request, body: dict[str, Any] = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(proposals.send_back, _person(request, member_id), proposal_id, body)
