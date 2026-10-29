"""The people's side of the agent protocol (plan 34): the register of agents (``/api/agents``) and the proposals
waiting for decision (``/api/approvals``).

Decisions are made by a signed-in person, never by a key of any scope (G5): a request carrying a key is refused, and
with sign-in on a browser session is required. A development server (sign-in off) trusts its caller, as everywhere.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request

from app.agents import AgentError, http, oauth, proposals, provenance, registry, standins, telemetry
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


# ── OAuth clients for an agent, and each person's grant (plan 35 C5) ─────────

@agents_router.get("/{agent_id}/oauth-clients")
def oauth_clients(agent_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"clients": _run(oauth.list_clients, member_id, agent_id)}


@agents_router.post("/{agent_id}/oauth-clients", status_code=201)
def new_oauth_client(agent_id: str, request: Request, body: dict[str, Any] = Body(default={}), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(oauth.create_client, _person(request, member_id), agent_id, body.get("label"), public=bool(body.get("public")),
                redirect_uris=body.get("redirect_uris"))


@agents_router.put("/oauth-clients/{client_id}/redirects")
def oauth_redirects(client_id: str, request: Request, body: dict[str, Any] = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    """The exact return addresses a client may use at the desktop-client door (plan 35 F1)."""
    return _run(oauth.set_redirects, _person(request, member_id), client_id, body.get("redirect_uris"))


@agents_router.put("/oauth-clients/{client_id}/idp-apps")
def oauth_idp_apps(client_id: str, request: Request, body: dict[str, Any] = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(oauth.set_idp_apps, _person(request, member_id), client_id, body.get("idp_client_ids"))


@agents_router.post("/oauth-clients/{client_id}/revoke")
def revoke_oauth_client(client_id: str, request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(oauth.revoke_client, _person(request, member_id), client_id)


@agents_router.put("/oauth-clients/{client_id}/grant")
def grant_oauth_client(client_id: str, request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    """The signed-in person lets this client act for them (and only them)."""
    return _run(oauth.grant, _person(request, member_id), client_id)


@agents_router.delete("/oauth-clients/{client_id}/grant")
def withdraw_oauth_grant(client_id: str, request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(oauth.withdraw_grant, _person(request, member_id), client_id)


@agents_router.get("/sign-ins")
def my_sign_ins(member_id: str | None = Depends(resolve_member)) -> dict:
    """AI tools signed in as the caller through the desktop-client door, still live (plan 36)."""
    from app.agents import oauth_door

    return {"sign_ins": _run(oauth_door.my_sign_ins, member_id)}


@agents_router.delete("/sign-ins/{family_id}")
def end_my_sign_in(family_id: str, request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    from app.agents import oauth_door

    return _run(oauth_door.end_sign_in, _person(request, member_id), family_id)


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
    with telemetry.span("precentis.approval bulk_approve"):
        return _run(proposals.bulk_approve, _person(request, member_id), body)


@approvals_router.get("/{proposal_id}")
def get_proposal(proposal_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(proposals.reviewer_get, member_id, proposal_id)


@approvals_router.get("/{proposal_id}/provenance")
def get_provenance(proposal_id: str, format: str = Query(default="prov", max_length=10), member_id: str | None = Depends(resolve_member)):
    """The supervision record (plan 35 C2): W3C PROV-JSON, or a printable page (``format=html``)."""
    from fastapi.responses import HTMLResponse, JSONResponse

    from app.audit import events as audit

    media, body = _run(provenance.export, member_id, proposal_id, format)
    audit.record("agent.proposal.provenance", member_id=member_id, object_type="agent_proposal", object_id=proposal_id.upper(),
                 detail={"format": format})
    if format == "html":
        return HTMLResponse(body, headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
                                           "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


@approvals_router.post("/{proposal_id}/approve")
def approve(proposal_id: str, request: Request, body: dict[str, Any] = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    with telemetry.span("precentis.approval approve", {"precentis.proposal.id": proposal_id.upper()}):
        return _run(proposals.approve, _person(request, member_id), proposal_id, body)


@approvals_router.post("/{proposal_id}/reject")
def reject(proposal_id: str, request: Request, body: dict[str, Any] = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    with telemetry.span("precentis.approval reject", {"precentis.proposal.id": proposal_id.upper()}):
        return _run(proposals.reject, _person(request, member_id), proposal_id, body)


@approvals_router.post("/{proposal_id}/send-back")
def send_back(proposal_id: str, request: Request, body: dict[str, Any] = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    with telemetry.span("precentis.approval send_back", {"precentis.proposal.id": proposal_id.upper()}):
        return _run(proposals.send_back, _person(request, member_id), proposal_id, body)
