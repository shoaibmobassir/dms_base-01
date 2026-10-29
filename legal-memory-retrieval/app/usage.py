"""Daily usage limits per person (plan 36: investor and trial accounts).

Four kinds are counted per person per UTC day (``member_usage``):

- ``ai_requests``: a request to Ask, the assistant, AI review, drafting, workflows or research (POSTs to those services);
- ``uploads``: files uploaded;
- ``agent_calls``: every request an agent or AI client makes with the person's access;
- ``ai_tokens``: model tokens, recorded from the model's own report after each answer.

The limit for each is the person's own (``member_limits``), else the firm's setting (``limits.*``); 0 means no limit.
Counting is one atomic upsert, like the agents' daily caps (``app.agents.runtime.count_call``); a request past the limit
is refused with 429 and a ``Retry-After`` to midnight UTC, and a count that cannot be written refuses the request (503)
rather than letting it through uncounted. Tokens are checked before the next AI request, since a model's answer cannot be
cut off part-way.
"""
from __future__ import annotations

import contextvars
import logging
from typing import Any

from fastapi import HTTPException, Request

log = logging.getLogger(__name__)

KINDS = ("ai_requests", "uploads", "agent_calls", "ai_tokens")
WORDS = {"ai_requests": "AI requests", "uploads": "file uploads", "agent_calls": "requests from AI tools", "ai_tokens": "AI usage (model tokens)"}
# Services whose POSTs are AI requests (the URL prefix after /api/).
AI_SERVICES = ("answers", "chat", "drafting", "workflows", "reviews", "tabular", "caselaw", "playbooks")

_member: contextvars.ContextVar[str | None] = contextvars.ContextVar("precentis_usage_member", default=None)


def set_member(member_id: str | None) -> None:
    _member.set(member_id)


def current_member() -> str | None:
    return _member.get()


def _seconds_to_midnight() -> int:
    from app.agents.runtime import seconds_to_midnight

    return seconds_to_midnight()


def limit_for(conn, member_id: str, kind: str) -> int:
    """The person's limit for ``kind`` today: their own, else the firm's setting; 0 is no limit."""
    from app.firm import settings as firm_settings

    own = conn.execute(f"SELECT daily_{kind} AS v FROM member_limits WHERE member_id = %s", (member_id,)).fetchone()
    if own and own["v"] is not None:
        return int(own["v"])
    try:
        return int(firm_settings.get(conn, f"limits.daily_{kind}") or 0)
    except Exception:  # noqa: BLE001 — a firm with no such setting row uses the default (no limit)
        return 0


def used_today(conn, member_id: str) -> dict[str, int]:
    rows = conn.execute("""SELECT kind, count FROM member_usage WHERE member_id = %s AND day = (now() AT TIME ZONE 'UTC')::date""",
                        (member_id,)).fetchall()
    out = dict.fromkeys(KINDS, 0)
    out.update({r["kind"]: int(r["count"]) for r in rows})
    return out


def summary(conn, member_id: str) -> dict[str, Any]:
    """Today's use and limits, for the person's own screen and for Admin."""
    used = used_today(conn, member_id)
    row = conn.execute("SELECT expires_at FROM members WHERE member_id = %s", (member_id,)).fetchone()
    return {"day_resets": "00:00 UTC", "expires_at": row["expires_at"] if row else None,
            "kinds": [{"kind": k, "label": WORDS[k], "used": used[k], "limit": limit_for(conn, member_id, k)} for k in KINDS]}


def _refuse(kind: str, limit: int) -> HTTPException:
    return HTTPException(status_code=429, detail=f"You have reached today's limit for {WORDS[kind]} ({limit:,}). It starts again at midnight UTC.",
                         headers={"Retry-After": str(_seconds_to_midnight())})


def count(conn, member_id: str, kind: str, n: int = 1) -> int:
    """Count ``n`` of ``kind`` for the person today and refuse past the limit (the refused one still counts)."""
    limit = limit_for(conn, member_id, kind)
    try:
        row = conn.execute(
            """INSERT INTO member_usage (member_id, day, kind, count) VALUES (%s, (now() AT TIME ZONE 'UTC')::date, %s, %s)
               ON CONFLICT (firm_id, member_id, day, kind) DO UPDATE SET count = member_usage.count + EXCLUDED.count RETURNING count""",
            (member_id, kind, n)).fetchone()
        conn.commit()
    except Exception as exc:  # noqa: BLE001 — fail closed
        conn.rollback()
        log.exception("usage count failed")
        raise HTTPException(status_code=503, detail="Usage could not be recorded; try again shortly.", headers={"Retry-After": "30"}) from exc
    if limit and row["count"] > limit:
        raise _refuse(kind, limit)
    return int(row["count"])


def check_tokens(conn, member_id: str) -> None:
    """Before an AI request: refuse once today's model tokens are over the limit."""
    limit = limit_for(conn, member_id, "ai_tokens")
    if limit and used_today(conn, member_id)["ai_tokens"] >= limit:
        raise _refuse("ai_tokens", limit)


def record_tokens(total: int | None) -> None:
    """After a model answered: add its tokens to the current person's day. Never fails the request."""
    member_id = current_member()
    if not member_id or not total:
        return
    try:
        from app.db.connection import connect

        with connect() as conn:
            conn.execute("""INSERT INTO member_usage (member_id, day, kind, count) VALUES (%s, (now() AT TIME ZONE 'UTC')::date, 'ai_tokens', %s)
                            ON CONFLICT (firm_id, member_id, day, kind) DO UPDATE SET count = member_usage.count + EXCLUDED.count""",
                         (member_id, int(total)))
            conn.commit()
    except Exception:  # noqa: BLE001 — recording usage must never break an answer
        log.warning("could not record model tokens", exc_info=True)


async def ai_request_cap(request: Request) -> None:
    """Router dependency for the AI services: a POST counts as one AI request for the signed-in person."""
    from starlette.concurrency import run_in_threadpool

    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    member_id = current_member()
    if not member_id:
        return

    def _count() -> None:
        from app.db.connection import connect

        with connect() as conn:
            check_tokens(conn, member_id)
            count(conn, member_id, "ai_requests")

    await run_in_threadpool(_count)


# ── an administrator sets a person's limits and end date ────────────────────

def get_limits(conn, actor: str | None, member_id: str) -> dict[str, Any]:
    from app import access
    from app.firm import FirmError

    if actor != member_id and not access.has_permission(conn, actor, "users.manage"):
        raise FirmError(403, "Requires the 'users.manage' permission")
    if not conn.execute("SELECT 1 FROM members WHERE member_id = %s", (member_id,)).fetchone():
        raise FirmError(404, "Person not found")
    own = conn.execute("SELECT * FROM member_limits WHERE member_id = %s", (member_id,)).fetchone()
    return {**summary(conn, member_id), "own_limits": {k: (own[f"daily_{k}"] if own else None) for k in KINDS},
            "note": own["note"] if own else ""}


def set_limits(conn, actor: str | None, member_id: str, data: dict) -> dict[str, Any]:
    """Set a person's daily limits (None: use the firm's) and the date their access ends (None: no end). Audited."""
    from datetime import datetime

    from app import access
    from app.audit import events as audit
    from app.firm import FirmError

    if not access.has_permission(conn, actor, "users.manage"):
        raise FirmError(403, "Requires the 'users.manage' permission")
    if not conn.execute("SELECT 1 FROM members WHERE member_id = %s", (member_id,)).fetchone():
        raise FirmError(404, "Person not found")
    values = {}
    for k in KINDS:
        if f"daily_{k}" in data:
            v = data[f"daily_{k}"]
            if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v < 0 or v > 100_000_000):
                raise FirmError(422, f"daily_{k} is a whole number from 0, or null to use the firm's setting")
            values[f"daily_{k}"] = v
    note = str(data.get("note") or "")[:300]
    if values or "note" in data:
        cols = ", ".join(values) + (", " if values else "")
        conn.execute(f"""INSERT INTO member_limits (member_id, {cols} note, updated_by, updated_at)
                         VALUES (%s, {', '.join(['%s'] * len(values))}{', ' if values else ''} %s, %s, now())
                         ON CONFLICT (member_id) DO UPDATE SET {', '.join(f'{c} = EXCLUDED.{c}' for c in values)}{', ' if values else ''}
                             note = EXCLUDED.note, updated_by = EXCLUDED.updated_by, updated_at = now()""",
                     (member_id, *values.values(), note, actor))
    if "expires_at" in data:
        raw = data["expires_at"]
        try:
            when = None if raw in (None, "") else datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            raise FirmError(422, "expires_at is an ISO date-time, or null for no end") from None
        if when is not None and when.tzinfo is None:
            raise FirmError(422, "expires_at needs a time zone (e.g. 2026-12-01T00:00:00Z)")
        conn.execute("UPDATE members SET expires_at = %s WHERE member_id = %s", (when, member_id))
    conn.commit()
    from app.auth.deps import forget_active

    forget_active(member_id)
    audit.record("person.limits", member_id=actor, object_type="member", object_id=member_id,
                 detail={**{k: v for k, v in values.items()}, "expires_at": str(data.get("expires_at")) if "expires_at" in data else None})
    return get_limits(conn, actor, member_id)
