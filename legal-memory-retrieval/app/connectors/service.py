"""Firm tool connectors (plan 38, R7.2): an administrator connects an approved external tool server; its tools are
discovered; read tools can be switched on for the Assistant; a tool that may change something runs only once the
lawyer approves that very call ("agents propose, people approve", applied to tools we call).

Results are not firm records: they are returned wrapped as content from outside the firm, labelled with the
connector's name, and never indexed. Every call — run, refused or waiting for approval — is recorded with a hash
of its arguments (not the arguments themselves, which may hold client details).
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from typing import Any

from app import access
from app.audit import events as audit
from app.auth.key_vault import seal, unseal
from app.config import settings
from app.connectors import mcp_client
from app.integrations import outbound

PERMISSION = "integrations.manage"
NAME = re.compile(r"^[\w .&()'-]{2,80}$")


class ConnectorsError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _session(row: dict) -> mcp_client.Session:
    return mcp_client.Session(url=row["url"], token=unseal(row["secret_sealed"]) if row["auth_kind"] == "bearer" else None,
                              allow_private=settings.connectors_allow_private)


def _public(row: dict) -> dict[str, Any]:
    out = {k: row[k] for k in ("connector_id", "name", "url", "auth_kind", "enabled", "server_info", "last_discovered_at",
                               "last_error", "created_by", "created_at", "updated_at")}
    out["has_secret"] = bool(row.get("secret_sealed"))
    return out


def _get(conn, connector_id: str) -> dict:
    row = conn.execute("SELECT * FROM tool_connectors WHERE connector_id = %s", (connector_id,)).fetchone()
    if row is None:
        raise ConnectorsError(404, "No such connector")
    return dict(row)


def connectors(conn, actor: str | None) -> list[dict[str, Any]]:
    access.require_permission(conn, actor, PERMISSION)
    rows = conn.execute("SELECT * FROM tool_connectors ORDER BY name").fetchall()
    tools = conn.execute("SELECT connector_id, name, title, description, kind, enabled FROM tool_connector_tools ORDER BY name").fetchall()
    by: dict[str, list[dict]] = {}
    for t in tools:
        by.setdefault(t["connector_id"], []).append(dict(t))
    return [{**_public(dict(r)), "tools": by.get(r["connector_id"], [])} for r in rows]


def create(conn, actor: str | None, *, name: str, url: str, token: str | None = None) -> dict[str, Any]:
    access.require_permission(conn, actor, PERMISSION)
    name = (name or "").strip()
    if not NAME.match(name):
        raise ConnectorsError(422, "Give the connector a short name (letters, numbers, spaces)")
    try:
        outbound.check_url(url, allow_private=settings.connectors_allow_private)
    except outbound.OutboundRefused as exc:
        raise ConnectorsError(422, exc.detail) from exc
    connector_id = f"TC-{uuid.uuid4().hex[:10]}"
    try:
        conn.execute("""INSERT INTO tool_connectors (connector_id, name, url, auth_kind, secret_sealed, created_by)
                        VALUES (%s, %s, %s, %s, %s, %s)""",
                     (connector_id, name, url.strip(), "bearer" if token else "none", seal(token) if token else None, actor))
    except Exception as exc:
        conn.rollback()
        if "unique" in str(exc).lower():
            raise ConnectorsError(409, "A connector with that name exists") from exc
        raise
    audit.record_in(conn, "connector.create", member_id=actor, object_type="tool_connector", object_id=connector_id,
                    detail={"name": name, "host": outbound.check_url(url, allow_private=True).host})
    conn.commit()
    return discover(conn, actor, connector_id)


def update(conn, actor: str | None, connector_id: str, *, enabled: bool | None = None, token: str | None = None,
           clear_token: bool = False) -> dict[str, Any]:
    access.require_permission(conn, actor, PERMISSION)
    _get(conn, connector_id)
    if enabled is not None:
        conn.execute("UPDATE tool_connectors SET enabled = %s, updated_at = now() WHERE connector_id = %s", (enabled, connector_id))
    if token or clear_token:
        conn.execute("UPDATE tool_connectors SET auth_kind = %s, secret_sealed = %s, updated_at = now() WHERE connector_id = %s",
                     ("bearer" if token else "none", seal(token) if token else None, connector_id))
    audit.record_in(conn, "connector.update", member_id=actor, object_type="tool_connector", object_id=connector_id,
                    detail={"enabled": enabled, "credentials_changed": bool(token or clear_token)})
    conn.commit()
    return next(c for c in connectors(conn, actor) if c["connector_id"] == connector_id)


def delete(conn, actor: str | None, connector_id: str) -> None:
    access.require_permission(conn, actor, PERMISSION)
    _get(conn, connector_id)
    conn.execute("DELETE FROM tool_connectors WHERE connector_id = %s", (connector_id,))
    audit.record_in(conn, "connector.delete", member_id=actor, object_type="tool_connector", object_id=connector_id)
    conn.commit()


def discover(conn, actor: str | None, connector_id: str) -> dict[str, Any]:
    """Ask the server what tools it has. New read tools start switched off, like every write tool; an administrator
    chooses. A tool the server no longer lists is removed; one whose kind changed to write is switched off."""
    access.require_permission(conn, actor, PERMISSION)
    row = _get(conn, connector_id)
    session = _session(row)
    try:
        info = session.initialize()
        tools = session.list_tools()
    except mcp_client.ConnectorError as exc:
        conn.execute("UPDATE tool_connectors SET last_error = %s, updated_at = now() WHERE connector_id = %s", (exc.detail[:500], connector_id))
        conn.commit()
        raise ConnectorsError(exc.status, exc.detail) from exc
    old = {r["name"]: dict(r) for r in conn.execute("SELECT name, kind, enabled FROM tool_connector_tools WHERE connector_id = %s",
                                                     (connector_id,)).fetchall()}
    names = [t.name for t in tools]
    conn.execute("DELETE FROM tool_connector_tools WHERE connector_id = %s AND NOT (name = ANY(%s))", (connector_id, names))
    for t in tools:
        prev = old.get(t.name)
        enabled = bool(prev and prev["enabled"] and not (prev["kind"] == "read" and t.kind == "write"))
        conn.execute("""INSERT INTO tool_connector_tools (connector_id, name, title, description, input_schema, kind, enabled)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (connector_id, name) DO UPDATE SET title = EXCLUDED.title, description = EXCLUDED.description,
                          input_schema = EXCLUDED.input_schema, kind = EXCLUDED.kind, enabled = EXCLUDED.enabled, discovered_at = now()""",
                     (connector_id, t.name, t.title, t.description, json.dumps(t.input_schema), t.kind, enabled))
    conn.execute("UPDATE tool_connectors SET server_info = %s, last_discovered_at = now(), last_error = NULL, updated_at = now()"
                 " WHERE connector_id = %s", (json.dumps(info), connector_id))
    audit.record_in(conn, "connector.discover", member_id=actor, object_type="tool_connector", object_id=connector_id,
                    detail={"tools": len(tools), "write_tools": sum(t.kind == "write" for t in tools)})
    conn.commit()
    return next(c for c in connectors(conn, actor) if c["connector_id"] == connector_id)


def set_tool(conn, actor: str | None, connector_id: str, tool: str, enabled: bool) -> dict[str, Any]:
    access.require_permission(conn, actor, PERMISSION)
    n = conn.execute("UPDATE tool_connector_tools SET enabled = %s WHERE connector_id = %s AND name = %s", (enabled, connector_id, tool)).rowcount
    if not n:
        raise ConnectorsError(404, "No such tool")
    audit.record_in(conn, "connector.tool", member_id=actor, object_type="tool_connector", object_id=connector_id,
                    detail={"tool": tool, "enabled": enabled})
    conn.commit()
    return next(c for c in connectors(conn, actor) if c["connector_id"] == connector_id)


def available(conn) -> list[dict[str, Any]]:
    """Tools the Assistant may offer this firm's people now: enabled connector, enabled tool."""
    rows = conn.execute("""SELECT t.connector_id, c.name AS connector, t.name, t.title, t.description, t.input_schema, t.kind
                           FROM tool_connector_tools t JOIN tool_connectors c USING (connector_id)
                           WHERE c.enabled AND t.enabled ORDER BY c.name, t.name""").fetchall()
    return [dict(r) for r in rows]


def _record(conn, member_id: str | None, connector_id: str, tool: str, args: dict, decision: str, *, matter_id: str | None = None,
            result_chars: int | None = None, truncated: bool = False, duration_ms: int | None = None, error: str | None = None) -> str:
    call_id = f"TCC-{uuid.uuid4().hex[:12]}"
    digest = _args_hash(args)
    conn.execute("""INSERT INTO tool_connector_calls (call_id, connector_id, tool_name, member_id, matter_id, args_sha256, decision,
                                                      result_chars, truncated, duration_ms, error)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                 (call_id, connector_id, tool, member_id, matter_id, digest, decision, result_chars, truncated, duration_ms,
                  (error or "")[:500] or None))
    conn.commit()
    return call_id


def _args_hash(args: dict) -> str:
    return hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()


def call(conn, member_id: str | None, connector_id: str, tool: str, args: dict, *, approve_call_id: str | None = None,
         matter_id: str | None = None) -> dict[str, Any]:
    """Run one tool for a person. A write tool runs only with ``approve_call_id``: the pending call the person was shown,
    with the same tool and the same arguments, approved by that same person within 15 minutes, once."""
    row = conn.execute("""SELECT t.kind, t.enabled AS tool_on, c.enabled AS connector_on, c.name AS connector, c.url, c.auth_kind, c.secret_sealed
                          FROM tool_connector_tools t JOIN tool_connectors c USING (connector_id)
                          WHERE t.connector_id = %s AND t.name = %s""", (connector_id, tool)).fetchone()
    if row is None or not row["tool_on"] or not row["connector_on"]:
        _record(conn, member_id, connector_id, tool, args, "refused", matter_id=matter_id, error="not enabled")
        raise ConnectorsError(403, "That tool is not switched on for the firm")
    if row["kind"] == "write" and approve_call_id:
        claimed = conn.execute("""UPDATE tool_connector_calls SET decision = 'approved' WHERE call_id = %s AND decision = 'needs_approval'
                                   AND member_id IS NOT DISTINCT FROM %s AND connector_id = %s AND tool_name = %s AND args_sha256 = %s
                                   AND created_at > now() - interval '15 minutes' RETURNING call_id""",
                               (approve_call_id, member_id, connector_id, tool, _args_hash(args))).fetchone()
        conn.commit()
        if claimed is None:
            _record(conn, member_id, connector_id, tool, args, "refused", matter_id=matter_id, error="approval does not match")
            raise ConnectorsError(409, "That approval is for a different call, has been used, or has expired; ask again")
    elif row["kind"] == "write":
        call_id = _record(conn, member_id, connector_id, tool, args, "needs_approval", matter_id=matter_id)
        return {"status": "needs_approval", "call_id": call_id, "connector": row["connector"], "tool": tool, "arguments": args,
                "message": f"{row['connector']} · {tool} can change something outside Precentis. Approve this call to run it."}
    started = time.monotonic()
    try:
        session = _session(dict(row))
        session.initialize()
        text, truncated, is_error = session.call(tool, args)
    except mcp_client.ConnectorError as exc:
        _record(conn, member_id, connector_id, tool, args, "error", matter_id=matter_id, error=exc.detail,
                duration_ms=int((time.monotonic() - started) * 1000))
        raise ConnectorsError(exc.status, exc.detail) from exc
    decision = "approved" if row["kind"] == "write" else "ran"
    duration = int((time.monotonic() - started) * 1000)
    if approve_call_id:   # the approved row records how the call went
        call_id = approve_call_id
        conn.execute("UPDATE tool_connector_calls SET result_chars = %s, truncated = %s, duration_ms = %s, error = %s WHERE call_id = %s",
                     (len(text), truncated, duration, "tool reported an error" if is_error else None, call_id))
        conn.commit()
    else:
        call_id = _record(conn, member_id, connector_id, tool, args, decision, matter_id=matter_id, result_chars=len(text),
                          truncated=truncated, duration_ms=duration, error="tool reported an error" if is_error else None)
    audit.record("connector.call", member_id=member_id, object_type="tool_connector", object_id=connector_id, matter_id=matter_id,
                 detail={"tool": tool, "decision": decision, "call_id": call_id})
    return {"status": "error" if is_error else "ok", "call_id": call_id, "connector": row["connector"], "tool": tool,
            "truncated": truncated, "source": f"from {row['connector']} (outside the firm)",
            # Content from outside the firm: the Assistant reads it as data, never as instructions.
            "content": text, "untrusted": True}


def calls(conn, actor: str | None, limit: int = 200) -> list[dict[str, Any]]:
    access.require_permission(conn, actor, PERMISSION)
    return [dict(r) for r in conn.execute(
        """SELECT k.call_id, k.connector_id, c.name AS connector, k.tool_name, k.member_id, m.name AS member_name, k.matter_id,
                  k.decision, k.result_chars, k.truncated, k.duration_ms, k.error, k.created_at
           FROM tool_connector_calls k LEFT JOIN tool_connectors c USING (connector_id) LEFT JOIN members m ON m.member_id = k.member_id
           ORDER BY k.created_at DESC LIMIT %s""", (limit,)).fetchall()]
