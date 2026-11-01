"""A stand-in while away (plan 35 B3): a person names a colleague to decide the agents' proposals waiting for them.

The stand-in decides only what they themselves qualify for (a lawyer for drafts and deadlines, edit access to the
matter); naming them gives no access to anything. One stand-in per person at a time, for at most 60 days.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.agents import AgentError
from app.audit import events as audit

MAX_DAYS = 60


def get(conn, me: str | None) -> dict:
    row = conn.execute("""SELECT d.delegate_member_id, m.name, d.starts_at, d.ends_at, d.reason FROM review_delegates d
                           JOIN members m ON m.member_id = d.delegate_member_id
                          WHERE d.member_id = %s AND d.firm_id = current_firm_id() AND d.ends_at > now()""", (me,)).fetchone()
    covering = conn.execute("""SELECT d.member_id, m.name, d.ends_at FROM review_delegates d JOIN members m ON m.member_id = d.member_id
                                WHERE d.delegate_member_id = %s AND d.firm_id = current_firm_id() AND d.starts_at <= now() AND d.ends_at > now()
                                ORDER BY m.name""", (me,)).fetchall()
    return {"stand_in": dict(row) if row else None, "standing_in_for": [dict(r) for r in covering]}


def set_stand_in(conn, me: str | None, delegate: object, until: object, reason: object) -> dict:
    if me is None:
        raise AgentError(403, "not_allowed", "Sign in to name a stand-in")
    if not isinstance(delegate, str) or delegate == me:
        raise AgentError(422, "payload_invalid", "Name a colleague other than yourself", field="member_id")
    person = conn.execute("""SELECT active, coalesce(is_service, false) AS is_service FROM members
                              WHERE member_id = %s AND firm_id = current_firm_id()""", (delegate,)).fetchone()
    if not person or not person["active"] or person["is_service"]:
        raise AgentError(422, "payload_invalid", "Your stand-in must be an active person in the firm", field="member_id")
    try:
        ends = datetime.fromisoformat(str(until))
    except ValueError:
        raise AgentError(422, "payload_invalid", "until is a date and time (ISO 8601)", field="until") from None
    if ends.tzinfo is None:
        ends = ends.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    if not now < ends <= now + timedelta(days=MAX_DAYS):
        raise AgentError(422, "payload_invalid", f"A stand-in lasts from now for at most {MAX_DAYS} days", field="until")
    words = str(reason or "").strip()[:300]
    conn.execute("""INSERT INTO review_delegates (member_id, delegate_member_id, starts_at, ends_at, reason) VALUES (%s, %s, now(), %s, %s)
                    ON CONFLICT (member_id) DO UPDATE SET delegate_member_id = EXCLUDED.delegate_member_id, starts_at = now(),
                      ends_at = EXCLUDED.ends_at, reason = EXCLUDED.reason, created_at = now()""", (me, delegate, ends, words))
    conn.commit()
    audit.record("agent.stand_in.set", member_id=me, object_type="member", object_id=me, detail={"stand_in": delegate, "until": ends.isoformat()})
    return get(conn, me)


def clear(conn, me: str | None) -> dict:
    if me is None:
        raise AgentError(403, "not_allowed", "Sign in")
    gone = conn.execute("DELETE FROM review_delegates WHERE member_id = %s AND firm_id = current_firm_id()", (me,)).rowcount
    conn.commit()
    if gone:
        audit.record("agent.stand_in.clear", member_id=me, object_type="member", object_id=me)
    return get(conn, me)
