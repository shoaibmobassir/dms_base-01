"""Expired sign-in records are cleared; live ones and keys are not (plan 25). Ended OAuth tokens are (plan 35 F5)."""
from __future__ import annotations

import secrets

from app.auth import housekeeping
from app.db.connection import connect


def test_expired_sign_in_records_go_and_live_ones_stay(seeded):
    old, live, ticket = (secrets.token_hex(16) for _ in range(3))
    with connect() as conn:
        conn.execute("""INSERT INTO auth_sessions (session_hash, member_id, csrf_hash, expires_at, revoked_at)
                        VALUES (%s, 'MEM-00001', 'x', now() - interval '40 days', now() - interval '40 days')""", (old,))
        conn.execute("INSERT INTO auth_sessions (session_hash, member_id, csrf_hash, expires_at) VALUES (%s, 'MEM-00001', 'x', now() + interval '1 hour')", (live,))
        conn.execute("INSERT INTO auth_handoff_tickets (ticket_hash, member_id, expires_at) VALUES (%s, 'MEM-00001', now() - interval '2 days')", (ticket,))
        keys_before = conn.execute("SELECT count(*) AS n FROM api_keys WHERE kind <> 'oauth'").fetchone()["n"]
        conn.commit()
    removed = housekeeping.prune()
    assert removed["auth_sessions"] >= 1 and removed["auth_handoff_tickets"] >= 1
    with connect() as conn:
        left = {r["session_hash"] for r in conn.execute("SELECT session_hash FROM auth_sessions WHERE session_hash = ANY(%s)", ([old, live],))}
        assert left == {live}
        assert conn.execute("SELECT count(*) AS n FROM api_keys WHERE kind <> 'oauth'").fetchone()["n"] == keys_before
        conn.execute("DELETE FROM auth_sessions WHERE session_hash = %s", (live,))
        conn.commit()
