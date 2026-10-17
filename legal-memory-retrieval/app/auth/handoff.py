"""Signing an Office add-in in through the browser session the person already has (plan 25).

An add-in runs inside Word or Outlook, where the firm's sign-in cookie is not available. The add-in opens a small
Precentis page in a dialog (``/ui/word-signin.html``); that page, signed in as usual, asks for a one-time ticket
and hands it back to the add-in; the add-in exchanges the ticket, once, for a session of its own carried as a
bearer token.

- A ticket lives five minutes and works once. Only its hash is stored, with the firm of the person it is for.
- The add-in session is an ordinary row in ``auth_sessions`` (kind ``addin``): it expires, idles out, is revoked
  with the person's other sessions, and stops when the person is deactivated.
- An add-in session reaches the add-in routes (``app.auth.deps.ADDIN_PATHS``) and nothing else.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from app.db.connection import connect

TICKET_TTL = timedelta(minutes=5)
TICKET_TTL_SECONDS = int(TICKET_TTL.total_seconds())
ADDIN_SESSION_HOURS = 12
PURPOSES = ("addin",)


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def create_ticket(member_id: str, purpose: str = "addin") -> tuple[str, datetime]:
    if purpose not in PURPOSES:
        raise ValueError(f"unknown ticket purpose {purpose!r}")
    ticket = f"TKT-{secrets.token_urlsafe(32)}"
    expires = datetime.now(UTC) + TICKET_TTL
    with connect("auth") as conn:
        conn.execute(
            "INSERT INTO auth_handoff_tickets (ticket_hash, member_id, purpose, expires_at, firm_id)"
            " SELECT %s, member_id, %s, %s, firm_id FROM members WHERE member_id = %s",
            (_sha(ticket), purpose, expires, member_id),
        )
        conn.commit()
    return ticket, expires


def spend_ticket(ticket: str) -> dict | None:
    """Mark a live ticket used: who it was for and why, or None if unknown, used, expired or the person has left."""
    if not ticket or not ticket.startswith("TKT-"):
        return None
    with connect("auth") as conn:
        row = conn.execute(
            """
            UPDATE auth_handoff_tickets t SET used_at = now()
            FROM members m
            WHERE t.ticket_hash = %s AND t.used_at IS NULL AND t.expires_at > now()
              AND m.member_id = t.member_id AND m.active
            RETURNING t.member_id, t.purpose, t.firm_id, m.name
            """,
            (_sha(ticket),),
        ).fetchone()
        conn.commit()
    return dict(row) if row else None


def exchange_ticket(ticket: str, *, ip: str | None = None, user_agent: str | None = None) -> dict | None:
    """Spend a ticket for an add-in session: its token and who it is for, or None."""
    from app.auth import sessions

    row = spend_ticket(ticket)
    if row is None:
        return None
    token, expires = sessions.create_token(row["member_id"], kind=row["purpose"], hours=ADDIN_SESSION_HOURS,
                                           ip=ip, user_agent=user_agent)
    return {"token": token, "token_type": "Bearer", "expires_at": expires.isoformat(), "member_id": row["member_id"],
            "name": row["name"], "firm_id": row["firm_id"]}
