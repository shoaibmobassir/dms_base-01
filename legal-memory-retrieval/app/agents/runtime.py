"""Which agent a request comes from, and how far it may reach (plan 34, G7/G10/G11/G18).

A key bound to an agent (``api_keys.agent_id``) is that agent acting for the key's holder. On every request through
the context API, the AI-client endpoint and the agent routes, ``bind`` reads the agent afresh (never cached: a
suspension stops the next request), refuses a suspended or retired one, and sets the request's *bounds*:

- matters where the firm does not allow agents (``matters.agents_allowed = false``) are invisible to any key;
- an agent limited to some matters (``agents.matter_ids``) sees only those.

The bounds are applied in SQL by the context search and at the context resolvers, so an item outside them is
answered exactly as one that does not exist. A person's own session has no bounds.
"""
from __future__ import annotations

import contextvars
from dataclasses import dataclass, field
from typing import Any

from fastapi import Depends, Request

from app.agents import AgentError, http
from app.auth.deps import resolve_member


@dataclass(frozen=True)
class Agent:
    agent_id: str
    name: str
    status: str
    allowed_actions: tuple[str, ...]
    matter_ids: tuple[str, ...] | None
    key_id: str
    on_behalf_of: str


@dataclass(frozen=True)
class Bounds:
    via_key: bool = False
    matter_ids: tuple[str, ...] | None = None
    agent: Agent | None = field(default=None)


_NONE = Bounds()
_bounds: contextvars.ContextVar[Bounds] = contextvars.ContextVar("precentis_agent_bounds", default=_NONE)


def current() -> Bounds:
    return _bounds.get()


def current_agent() -> Agent | None:
    return _bounds.get().agent


def set_bounds(b: Bounds) -> contextvars.Token:
    return _bounds.set(b)


def reset(token: contextvars.Token) -> None:
    _bounds.reset(token)


def clause(matter: str = "m") -> str:
    """SQL to AND onto a query that joins ``matters`` as ``matter``; empty for a person's own session."""
    b = _bounds.get()
    if not b.via_key:
        return ""
    out = f" AND {matter}.agents_allowed"
    if b.matter_ids is not None:
        out += f" AND {matter}.matter_id = ANY(%(agent_matters)s)"
    return out


def params() -> dict[str, Any]:
    b = _bounds.get()
    return {"agent_matters": list(b.matter_ids)} if b.via_key and b.matter_ids is not None else {}


def allows_matter(conn, matter_id: str | None) -> bool:
    """Whether the current request may reach this matter at all (before any access check of the person)."""
    b = _bounds.get()
    if not b.via_key:
        return True
    if matter_id is None:
        return b.matter_ids is None
    if b.matter_ids is not None and matter_id not in b.matter_ids:
        return False
    row = conn.execute("SELECT agents_allowed FROM matters WHERE matter_id = %s", (matter_id,)).fetchone()
    return bool(row and row["agents_allowed"])


# ── the release gate (plan 35 A1): no agent route on a login that ignores row-level security ──────────────────

_ISOLATED: bool | None = None
OWNER_LOGIN = ("Agent routes are off: this server is connected to the database as a login that ignores row-level "
               "security (the owner), so one firm's records could reach another's agents. Set APP_DATABASE_URL and "
               "AUTH_DATABASE_URL (scripts/provision_roles.py).")


def request_login_isolated() -> bool:
    """Whether the request login is held to row-level security: not a superuser, not BYPASSRLS, and not (a member of)
    the owner of the agent tables. Asked once per process; a server's login does not change while it runs."""
    global _ISOLATED
    if _ISOLATED is None:
        from app.db.connection import connect

        with connect() as conn:
            row = conn.execute(
                """SELECT r.rolsuper OR r.rolbypassrls OR pg_has_role(current_user, c.relowner, 'MEMBER') AS bypass
                     FROM pg_roles r, pg_class c WHERE r.rolname = current_user AND c.relname = 'agent_proposals'""").fetchone()
        _ISOLATED = bool(row) and not row["bypass"]
    return _ISOLATED


async def require_isolated() -> None:
    """Router dependency for /api/agent, /api/agents and /api/approvals: refuse on an owner-login server (503)."""
    from starlette.concurrency import run_in_threadpool

    if not await run_in_threadpool(request_login_isolated):
        raise http(AgentError(503, "owner_login", OWNER_LOGIN))


def load(conn, key_id: str | None, member_id: str | None) -> Bounds:
    """The bounds for a request made with ``key_id`` (None: a person's own session)."""
    if not key_id:
        return _NONE
    row = conn.execute(
        """SELECT a.agent_id, a.name, a.status, a.allowed_actions, a.matter_ids
             FROM api_keys k JOIN agents a ON a.agent_id = k.agent_id AND a.firm_id = k.firm_id
            WHERE k.key_id = %s""", (key_id,)).fetchone()
    if row is None:
        return Bounds(via_key=True)
    if row["status"] != "active":
        raise AgentError(403, f"agent_{row['status']}", f"This agent is {row['status']}. Ask the firm's administrator.")
    agent = Agent(agent_id=row["agent_id"], name=row["name"], status=row["status"], allowed_actions=tuple(row["allowed_actions"] or ()),
                  matter_ids=tuple(row["matter_ids"]) if row["matter_ids"] is not None else None, key_id=key_id, on_behalf_of=member_id or "")
    return Bounds(via_key=True, matter_ids=agent.matter_ids, agent=agent)


async def bind(request: Request, member_id: str | None = Depends(resolve_member)) -> None:
    """Router dependency for /api/context, /api/mcp and /api/agent: read the agent afresh and set the bounds."""
    from starlette.concurrency import run_in_threadpool

    from app.db.connection import connect

    key_id = getattr(request.state, "key_id", None)
    if not key_id:
        _bounds.set(_NONE)
        return

    def _load() -> Bounds:
        with connect() as conn:
            return load(conn, key_id, member_id)

    try:
        bounds = await run_in_threadpool(_load)
        if bounds.agent is not None and not await run_in_threadpool(request_login_isolated):
            raise AgentError(503, "owner_login", OWNER_LOGIN)
        _bounds.set(bounds)
    except AgentError as exc:
        raise http(exc) from exc


def require_agent() -> Agent:
    agent = current_agent()
    if agent is None:
        raise AgentError(403, "not_an_agent_key", "These routes are for an agent's key. Connect the agent under Settings → Agents.")
    return agent
