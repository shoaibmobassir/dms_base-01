"""API keys with a scope and an end (plan 25, A5).

A key is shown once, stored only as a hash, and is either:

- ``full``  — a service caller with its owner's whole access (issued by an administrator, from the script);
- ``read``  — reads only (GET) plus the MCP tools;
- ``mcp``   — only ``/api/mcp``: search and fetch for a person's own AI client;
- ``addin`` — only ``/api/addin/…``.

People may make ``read`` and ``mcp`` keys for themselves (at most 90 days); anything else is an administrator's job.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from app.audit import events as audit

SCOPES = ("full", "read", "mcp", "addin")
SELF_SERVICE = ("read", "mcp")
MAX_SELF_DAYS = 90


class KeyError_(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def issue(conn, member_id: str, *, scope: str, days: int | None, label: str = "", actor: str | None = None) -> dict:
    """Make a key and return it with its raw value — the only time the value exists outside the caller's hands."""
    if scope not in SCOPES:
        raise KeyError_(422, f"scope must be one of {', '.join(SCOPES)}")
    raw = f"pk_{scope}_{secrets.token_urlsafe(32)}"
    key_id = f"KEY-{secrets.token_hex(6).upper()}"
    expires = datetime.now(UTC) + timedelta(days=days) if days else None
    conn.execute(
        "INSERT INTO api_keys (member_id, key_hash, key_id, label, scope, expires_at) VALUES (%s, %s, %s, %s, %s, %s)",
        (member_id, _hash(raw), key_id, label.strip()[:120], scope, expires),
    )
    conn.commit()
    audit.record("api_key.issue", member_id=actor or member_id, object_type="member", object_id=member_id,
                 detail={"key_id": key_id, "scope": scope, "days": days, "label": label.strip()[:120]})
    return {"key_id": key_id, "key": raw, "scope": scope, "label": label.strip()[:120],
            "expires_at": expires.isoformat() if expires else None}


def issue_own(conn, member_id: str, *, scope: str, days: int, label: str) -> dict:
    if scope not in SELF_SERVICE:
        raise KeyError_(403, "You can make read and MCP keys for yourself; ask an administrator for anything else")
    if not 1 <= days <= MAX_SELF_DAYS:
        raise KeyError_(422, f"A key you make for yourself lasts 1 to {MAX_SELF_DAYS} days")
    if not label.strip():
        raise KeyError_(422, "Say what the key is for, e.g. 'Claude on my laptop'")
    return issue(conn, member_id, scope=scope, days=days, label=label)


def listing(conn, member_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT key_id, label, scope, created_at, expires_at, revoked_at, last_used_at,
                  (revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now())) AS live
           FROM api_keys WHERE member_id = %s ORDER BY created_at DESC""",
        (member_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def revoke(conn, member_id: str, key_id: str, *, actor: str | None = None) -> None:
    n = conn.execute(
        "UPDATE api_keys SET revoked_at = now() WHERE member_id = %s AND key_id = %s AND revoked_at IS NULL",
        (member_id, key_id),
    ).rowcount
    conn.commit()
    if not n:
        raise KeyError_(404, "No such live key")
    audit.record("api_key.revoke", member_id=actor or member_id, object_type="member", object_id=member_id, detail={"key_id": key_id})
