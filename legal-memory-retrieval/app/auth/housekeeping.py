"""Clearing out sign-in records that can no longer be used (plan 25, production review).

Sessions, one-time tickets, the step between password and code, password links and login requests are kept
only as long as they could matter: an ended session stays 30 days (who was signed in, from where, is useful to
look back on); the rest go once they have expired or been spent. Keys and the audit trail are never removed here — except
the short-lived tokens an agent's OAuth client gets by token exchange (plan 35 F5): they last minutes, are never listed
as keys, and go a day after they ended. The audit trail keeps each one's issue and use under its key id.
"""
from __future__ import annotations

import logging

from app.db.connection import connect

log = logging.getLogger(__name__)

RULES = (
    ("auth_sessions", "coalesce(revoked_at, expires_at) < now() - interval '30 days'"),
    ("auth_handoff_tickets", "expires_at < now() - interval '1 day'"),
    ("auth_mfa_challenges", "expires_at < now() - interval '1 day'"),
    ("password_tokens", "coalesce(used_at, expires_at) < now() - interval '7 days'"),
    ("oidc_login_requests", "expires_at < now() - interval '1 day'"),
    ("api_keys", "kind = 'oauth' AND coalesce(revoked_at, expires_at) < now() - interval '1 day'"),
)


def prune() -> dict[str, int]:
    """Remove what has expired, across every firm (the owner login). Returns how many rows went from each table."""
    out: dict[str, int] = {}
    with connect("system") as conn:
        for table, condition in RULES:
            out[table] = conn.execute(f"DELETE FROM {table} WHERE {condition}").rowcount
        conn.commit()
        try:   # a refresh successor is held (encrypted) only for its grace seconds (plan 35 F17)
            out["refresh_successors"] = conn.execute(
                "UPDATE agent_oauth_refresh SET successor_enc = NULL WHERE successor_enc IS NOT NULL AND grace_until < now()").rowcount
        except Exception:  # noqa: BLE001 — a database without the door's tables
            conn.rollback()
        conn.commit()
    if any(out.values()):
        log.info("sign-in housekeeping removed %s", {k: v for k, v in out.items() if v})
    return out
