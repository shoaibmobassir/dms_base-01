"""The agent protocol, ``precentis.agent/1`` (plan 34; design in docs/designs/agent-protocol.md).

Agents read a firm's work through the context API under one person's access, and change nothing themselves: they
*propose* (a note, a deadline, a timeline entry, a draft document), and a signed-in person who may decide approves,
sends back or rejects. The change is then made by that person, through the same code their own click uses.

- ``runtime``   which agent a request comes from, and the matters it may touch (read and write)
- ``registry``  the firm's register of agents, and connecting an agent to act for a person (its key)
- ``kinds``     the closed list of actions an agent may propose: validate, describe, apply
- ``proposals`` the life of a proposal: create, validate, read, withdraw, approve, reject, send back
- ``events``    what changed that the agent's person may know about, read by cursor
- ``manifest``  what an agent may do here, with schemas
"""
from __future__ import annotations

from typing import Any

PROTOCOL = "precentis.agent/1"


class AgentError(Exception):
    """A refusal with a stable code an agent can act on, and words a person can read."""

    def __init__(self, status: int, code: str, message: str, *, field: str | None = None, retry_after: int | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.field, self.retry_after = status, code, message, field, retry_after

    def body(self) -> dict[str, Any]:
        out: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.field:
            out["field"] = self.field
        if self.retry_after is not None:
            out["retry_after"] = self.retry_after
        return out


def http(exc: AgentError):
    """The same refusal as an HTTP error: ``{"detail": {"code", "message", ...}}``."""
    from fastapi import HTTPException

    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after is not None else None
    return HTTPException(status_code=exc.status, detail=exc.body(), headers=headers)
