"""One-time tickets that carry a signed-in member from the web app to the Word task pane.

The ticket is made while signed in, spent once, and answered with a real session (the same kind the browser
holds, checked on every request). Tickets live in Postgres so they survive restarts and work across workers.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from app.db.connection import connect

TICKET_TTL_SECONDS = 300


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def create_ticket(member_id: str) -> str:
    ticket = f"TKT-{secrets.token_urlsafe(32)}"
    with connect("auth") as conn:
        conn.execute("DELETE FROM auth_handoff_tickets WHERE expires_at < now() - interval '1 day'")
        conn.execute(
            "INSERT INTO auth_handoff_tickets (ticket_hash, member_id, expires_at, firm_id)"
            " SELECT %s, member_id, %s, firm_id FROM members WHERE member_id = %s",
            (_sha(ticket), datetime.now(UTC) + timedelta(seconds=TICKET_TTL_SECONDS), member_id),
        )
        conn.commit()
    return ticket


def spend_ticket(ticket: str) -> str | None:
    """The member a live ticket was made for, marking it used; None if unknown, expired or already spent."""
    with connect("auth") as conn:
        row = conn.execute(
            """
            UPDATE auth_handoff_tickets SET used_at = now()
            WHERE ticket_hash = %s AND used_at IS NULL AND expires_at > now()
            RETURNING member_id
            """,
            (_sha(ticket),),
        ).fetchone()
        conn.commit()
    return row["member_id"] if row else None
