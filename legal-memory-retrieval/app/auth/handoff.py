"""Signing an Office add-in in through the browser session the person already has (plan 25, A7).

An add-in runs inside Outlook or Word, where the firm's sign-in cookie is not available. The add-in opens a small
Precentis page in a dialog; that page, signed in as usual, asks for a one-time ticket and hands it back to the
add-in; the add-in exchanges the ticket, once, for a session of its own carried as a bearer token.

- A ticket lives five minutes and works once. Only its hash is stored.
- The add-in session is an ordinary row in ``auth_sessions`` (kind ``addin``): it expires, idles out, is revoked with
  the person's other sessions, and stops when the person is deactivated.
- An add-in session reaches the add-in's own routes (``/api/addin/…``) and nothing else.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from app.db.connection import connect

TICKET_TTL = timedelta(minutes=5)
ADDIN_SESSION_HOURS = 12
PURPOSES = ("addin",)


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def create_ticket(member_id: str, purpose: str = "addin") -> tuple[str, datetime]:
    if purpose not in PURPOSES:
        raise ValueError(f"unknown ticket purpose {purpose!r}")
    ticket = f"TKT-{secrets.token_urlsafe(32)}"
    expires = datetime.now(UTC) + TICKET_TTL
    with connect() as conn:
        conn.execute("DELETE FROM auth_handoff_tickets WHERE expires_at < now() - interval '1 day'")
        conn.execute(
            "INSERT INTO auth_handoff_tickets (ticket_hash, member_id, purpose, expires_at) VALUES (%s, %s, %s, %s)",
            (_sha(ticket), member_id, purpose, expires),
        )
        conn.commit()
    return ticket, expires


def exchange_ticket(ticket: str, *, ip: str | None = None, user_agent: str | None = None) -> dict | None:
    """Spend a ticket: the session token and who it is for, or None if the ticket is unknown, used, or expired."""
    from app.auth import sessions

    if not ticket or not ticket.startswith("TKT-"):
        return None
    with connect() as conn:
        row = conn.execute(
            """
            UPDATE auth_handoff_tickets t SET used_at = now()
            FROM members m
            WHERE t.ticket_hash = %s AND t.used_at IS NULL AND t.expires_at > now()
              AND m.member_id = t.member_id AND m.active
            RETURNING t.member_id, t.purpose, m.name
            """,
            (_sha(ticket),),
        ).fetchone()
        conn.commit()
    if row is None:
        return None
    token, expires = sessions.create_token(row["member_id"], kind=row["purpose"], hours=ADDIN_SESSION_HOURS,
                                           ip=ip, user_agent=user_agent)
    return {"token": token, "expires_at": expires.isoformat(), "member_id": row["member_id"], "name": row["name"]}
