"""A proposal as an MCP task (plan 35 C4; MCP specification 2025-11-25, "Tasks", experimental there).

An agent may call a ``propose_*`` tool with ``params.task``; the answer is at once a task whose id is the proposal's,
and the agent polls ``tasks/get`` until a person in the firm has decided. Implemented from the specification's text.

Status: pending/applying → ``working`` (a person is deciding; not ``input_required``, which would ask the *client* for
input); applied → ``completed``; rejected, sent back, failed, expired → ``failed``; withdrawn → ``cancelled``.

Deviations, documented in docs/designs/agent-standards.md §R: ``tasks/result`` on a task not yet decided answers at once
with JSON-RPC ``-32001`` (the spec says block until terminal; a decision can take days and this server holds no
connections). Tasks belong to the agent and the person it acts for: any other caller is told the task does not exist.
"""
from __future__ import annotations

import base64
from datetime import timedelta
from typing import Any

from app.agents import AgentError, proposals
from app.agents.runtime import Agent

RELATED = "io.modelcontextprotocol/related-task"
POLL_MS = 30_000
KEEP_AFTER = timedelta(days=30)        # a decided task's outcome stays readable this long after the proposal's own time
PAGE = 50
NOT_DECIDED = -32001                   # server-defined JSON-RPC code (-32000…-32099)
_TERMINAL = {"applied": "completed", "rejected": "failed", "changes_requested": "failed", "failed": "failed", "expired": "failed",
             "withdrawn": "cancelled"}


class TaskError(Exception):
    """A JSON-RPC error for a tasks/* request."""

    def __init__(self, code: int, message: str, data: dict | None = None):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data


def _iso(v) -> str:
    return v.isoformat().replace("+00:00", "Z")


def status_of(view: dict) -> str:
    return _TERMINAL.get(view["status"], "working")


def _message(view: dict) -> str:
    s = view["status"]
    if s == "pending":
        if view.get("approvals_needed") == 2 and view.get("approvals"):
            return "First approval given; waiting for a second lawyer"
        who = (view.get("reviewer") or {}).get("name")
        return f"Waiting for {who}'s decision" if who else "Waiting for a person's decision"
    if s == "applying":
        return "Approved; the change is being made"
    d = view.get("decision") or {}
    if s == "applied":
        return f"Approved by {(d.get('by') or {}).get('name') or 'a person'} and made"
    if s in ("rejected", "changes_requested"):
        return f"{'Rejected' if s == 'rejected' else 'Sent back for changes'} ({d.get('reason_code') or 'no reason code'})"
    if s == "failed":
        return f"Approved, but the change failed: {(view.get('error') or {}).get('message') or ''}".strip()
    if s == "expired":
        return "Expired before anyone decided"
    return "Withdrawn"


def task(conn, row: dict) -> dict[str, Any]:
    view = proposals.agent_view(conn, row)
    ttl = (row["expires_at"] - row["created_at"]) + KEEP_AFTER
    return {"taskId": row["proposal_id"], "status": status_of(view), "statusMessage": _message(view), "createdAt": _iso(row["created_at"]),
            "lastUpdatedAt": _iso(row["updated_at"]), "ttl": int(ttl.total_seconds() * 1000), "pollInterval": POLL_MS}


def _row(conn, agent: Agent, task_id: Any) -> dict:
    try:
        return proposals._agent_row(conn, agent, str(task_id or ""))
    except AgentError:
        raise TaskError(-32602, "Failed to retrieve task: Task not found") from None


def create(conn, made: dict) -> dict[str, Any]:
    """The CreateTaskResult for a proposal just made (or replayed)."""
    row = proposals._row(conn, made["proposal_id"])
    t = task(conn, row)
    return {"task": t, "_meta": {"io.modelcontextprotocol/model-immediate-response":
                                 f"Proposal {row['proposal_id']} is waiting for a person in the firm to decide. Poll tasks/get; do not propose it again."}}


def get(conn, agent: Agent, params: dict) -> dict:
    proposals.housekeeping(conn)
    return task(conn, _row(conn, agent, params.get("taskId")))


def list_tasks(conn, agent: Agent, params: dict) -> dict:
    from app.agents import runtime as agent_runtime

    cursor = params.get("cursor")
    offset = 0
    if cursor is not None:
        try:
            raw = base64.urlsafe_b64decode(str(cursor).encode()).decode()
            assert raw.startswith("o:")
            offset = int(raw[2:])
            assert 0 <= offset <= 100_000
        except Exception:  # noqa: BLE001
            raise TaskError(-32602, "Invalid cursor") from None
    proposals.housekeeping(conn)
    rows = conn.execute("""SELECT * FROM agent_proposals WHERE firm_id = current_firm_id() AND agent_id = %s AND on_behalf_of = %s
                            ORDER BY created_at DESC, proposal_id LIMIT %s OFFSET %s""",
                        (agent.agent_id, agent.on_behalf_of, PAGE + 1, offset)).fetchall()
    more = len(rows) > PAGE
    out = [task(conn, r) for r in rows[:PAGE] if agent_runtime.allows_matter(conn, r["matter_id"])]
    result: dict[str, Any] = {"tasks": out}
    if more:
        result["nextCursor"] = base64.urlsafe_b64encode(f"o:{offset + PAGE}".encode()).decode()
    return result


def cancel(conn, agent: Agent, params: dict) -> dict:
    row = _row(conn, agent, params.get("taskId"))
    view = proposals.agent_view(conn, row)
    if status_of(view) != "working" or row["status"] != "pending":
        raise TaskError(-32602, f"Cannot cancel task: already in terminal status '{status_of(view)}'" if status_of(view) != "working"
                        else "Cannot cancel task: the change is being made")
    try:
        proposals.withdraw(conn, agent, row["proposal_id"])
    except AgentError as exc:
        raise TaskError(-32602, f"Cannot cancel task: {exc.message}") from None
    t = task(conn, proposals._row(conn, row["proposal_id"]))
    t["statusMessage"] = "The task was cancelled by request; the proposal is withdrawn."
    return t


def result(conn, agent: Agent, params: dict) -> dict:
    from fastapi.encoders import jsonable_encoder

    row = _row(conn, agent, params.get("taskId"))
    view = proposals.agent_view(conn, row)
    status = status_of(view)
    if status == "working":
        raise TaskError(NOT_DECIDED, "Not decided yet; poll tasks/get", {"taskId": row["proposal_id"], "status": status, "pollInterval": POLL_MS})
    meta = {RELATED: {"taskId": row["proposal_id"]}}
    line = f"{row['proposal_id']}: {_message(view)}"
    if status == "completed":
        return {"content": [{"type": "text", "text": line}], "structuredContent": jsonable_encoder(view), "isError": False, "_meta": meta}
    d = view.get("decision") or {}
    outcome = {"status": view["status"], "reason_code": d.get("reason_code"), "note": d.get("note"),
               "revisable": view["status"] == "changes_requested", "proposal": jsonable_encoder(view)}
    return {"content": [{"type": "text", "text": line}], "structuredContent": outcome, "isError": True, "_meta": meta}
