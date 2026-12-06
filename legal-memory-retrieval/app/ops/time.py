"""Time recording (plan 48, 1.3–1.4).

A lawyer records time against a matter the moment it is opened, or against a *pending matter* before that. When the
matter opens, the pending matter's time moves across in one approved step with an audit trail: no more parking hours
under "BD / Miscellaneous" and re-typing them later.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app import access
from app.audit import events as audit
from app.firm import FirmError, check_version, db_today, emit, guard, new_id, one
from app.ops import common

MAX_NARRATIVE = 4000


def _require_recorder(conn, actor: str | None) -> None:
    if not access.has_permission(conn, actor, "time.record"):
        raise FirmError(403, "Your role does not record time")


def _matter_open_for_time(conn, actor: str | None, matter_id: str) -> dict:
    m = common.require_matter(conn, matter_id)
    if m["status"] in access.FROZEN:
        raise FirmError(409, f"{m['matter_code']} is {m['status'].lower()}: time can no longer be recorded on it")
    lvl = common.level(conn, actor, matter_id, frozen_ok=False)
    if common.LEVELS.get(lvl, 0) < common.LEVELS["edit"]:
        raise FirmError(403, "You are not on this matter's team; ask its lead to add you")
    return m


def _pending(conn, pending_id: str) -> dict:
    p = one(conn, "SELECT * FROM pending_matters WHERE pending_id = %s FOR UPDATE", (pending_id,))
    if p is None:
        raise FirmError(404, "Pending matter not found")
    if p["status"] != "open":
        raise FirmError(409, "That pending matter has been converted or dropped")
    return p


def _view(conn, row: dict) -> dict:
    out = dict(row)
    out["hours"] = round(row["minutes"] / 60, 2)
    out["value_minor"] = common.fee_for(row["minutes"], row["rate_minor"]) if row["billable"] else 0
    if row.get("matter_id") and access.can_see_matter(conn, row["member_id"], row["matter_id"]):
        m = one(conn, "SELECT matter_code, title, client_name FROM matters WHERE matter_id = %s", (row["matter_id"],)) or {}
        out.update(matter_code=m.get("matter_code"), matter_title=m.get("title"), client_name=m.get("client_name"))
    elif row.get("pending_id"):
        p = one(conn, "SELECT label, client_name FROM pending_matters WHERE pending_id = %s", (row["pending_id"],)) or {}
        out.update(matter_code=None, matter_title=p.get("label"), client_name=p.get("client_name"), pending=True)
    if row.get("timer_started_at"):
        started = row["timer_started_at"]
        out["running_minutes"] = int((datetime.now(timezone.utc) - started).total_seconds() // 60)
    return out


def _target(conn, actor: str | None, data: dict) -> tuple[str | None, str | None, str]:
    matter_id, pending_id = data.get("matter_id") or None, data.get("pending_id") or None
    if bool(matter_id) == bool(pending_id):
        raise FirmError(422, "Record time against a matter or a pending matter (one of them)")
    if matter_id:
        _matter_open_for_time(conn, actor, matter_id)
        cur = common.billing_terms(conn, matter_id)["currency"]
    else:
        _pending(conn, pending_id)
        if not any(p["pending_id"] == pending_id for p in visible_pending(conn, actor)):
            raise FirmError(404, "Pending matter not found")
        from app.firm import settings as firm_settings

        cur = firm_settings.get(conn, "ops.currency")
    return matter_id, pending_id, cur


@guard
def record(conn, actor: str | None, data: dict) -> dict:
    # Anyone on a matter's team records time on it (a firm admin who leads a matter too); pending matters need the role.
    if not data.get("matter_id"):
        _require_recorder(conn, actor)
    matter_id, pending_id, cur = _target(conn, actor, data)
    minutes = data.get("minutes")
    if minutes is None and data.get("hours") is not None:
        minutes = round(float(data["hours"]) * 60)
    if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= 1440:
        raise FirmError(422, "minutes: between 1 and 1440")
    minutes = common.round_minutes(conn, minutes)
    narrative = str(data.get("narrative") or "").strip()[:MAX_NARRATIVE]
    work_date = common.as_date(data.get("work_date") or db_today(conn), "work_date")
    rate, cost = common.resolve_rate(conn, actor, matter_id, cur)
    entry_id = new_id("TE")
    conn.execute("""INSERT INTO time_entries (entry_id, member_id, matter_id, pending_id, work_date, minutes, narrative, billable,
                                              currency, rate_minor, cost_minor)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                 (entry_id, actor, matter_id, pending_id, work_date, minutes, narrative, bool(data.get("billable", True)),
                  cur, rate, cost))
    emit(conn, "ops.time.recorded", "time_entry", entry_id, actor=actor, matter_id=matter_id,
         payload={"minutes": minutes, "pending_id": pending_id})
    conn.commit()
    audit.record("ops.time.record", member_id=actor, object_type="time_entry", object_id=entry_id, matter_id=matter_id,
                 detail={"minutes": minutes, "pending_id": pending_id})
    return _view(conn, one(conn, "SELECT * FROM time_entries WHERE entry_id = %s", (entry_id,)))


def _own_entry(conn, actor: str | None, entry_id: str) -> dict:
    row = one(conn, "SELECT * FROM time_entries WHERE entry_id = %s FOR UPDATE", (entry_id,))
    if row is None or row["member_id"] != actor:
        raise FirmError(404, "Time entry not found")
    if row["status"] != "recorded":
        raise FirmError(409, "This time is already on an invoice; ask finance to change it")
    return row


@guard
def update(conn, actor: str | None, entry_id: str, changes: dict, row_version: int | None) -> dict:
    row = _own_entry(conn, actor, entry_id)
    check_version(row["row_version"], row_version, "time entry")
    sets: dict[str, Any] = {}
    if "minutes" in changes:
        m = changes["minutes"]
        if not isinstance(m, int) or isinstance(m, bool) or not 1 <= m <= 1440:
            raise FirmError(422, "minutes: between 1 and 1440")
        sets["minutes"] = common.round_minutes(conn, m)
    if "narrative" in changes:
        sets["narrative"] = str(changes["narrative"] or "").strip()[:MAX_NARRATIVE]
    if "billable" in changes:
        sets["billable"] = bool(changes["billable"])
    if "work_date" in changes:
        sets["work_date"] = common.as_date(changes["work_date"], "work_date")
    if "matter_id" in changes or "pending_id" in changes:
        matter_id, pending_id, cur = _target(conn, actor, {"matter_id": changes.get("matter_id"), "pending_id": changes.get("pending_id")})
        rate, cost = common.resolve_rate(conn, actor, matter_id, cur)
        sets.update(matter_id=matter_id, pending_id=pending_id, currency=cur, rate_minor=rate, cost_minor=cost)
    if not sets:
        return _view(conn, row)
    cols = ", ".join(f"{k} = %({k})s" for k in sets)
    conn.execute(f"UPDATE time_entries SET {cols}, row_version = row_version + 1, updated_at = now() WHERE entry_id = %(id)s",
                 {**sets, "id": entry_id})
    emit(conn, "ops.time.updated", "time_entry", entry_id, actor=actor, matter_id=sets.get("matter_id", row["matter_id"]), payload={})
    conn.commit()
    audit.record("ops.time.update", member_id=actor, object_type="time_entry", object_id=entry_id, matter_id=row["matter_id"],
                 detail={k: str(v) for k, v in sets.items()})
    return _view(conn, one(conn, "SELECT * FROM time_entries WHERE entry_id = %s", (entry_id,)))


@guard
def delete(conn, actor: str | None, entry_id: str) -> None:
    row = _own_entry(conn, actor, entry_id)
    conn.execute("DELETE FROM time_entries WHERE entry_id = %s", (entry_id,))
    emit(conn, "ops.time.deleted", "time_entry", entry_id, actor=actor, matter_id=row["matter_id"], payload={})
    conn.commit()
    audit.record("ops.time.delete", member_id=actor, object_type="time_entry", object_id=entry_id, matter_id=row["matter_id"],
                 detail={"minutes": row["minutes"]})


# ── timer ───────────────────────────────────────────────────────────────────

@guard
def start_timer(conn, actor: str | None, data: dict) -> dict:
    if not data.get("matter_id"):
        _require_recorder(conn, actor)
    running = one(conn, "SELECT entry_id FROM time_entries WHERE member_id = %s AND timer_started_at IS NOT NULL", (actor,))
    if running:
        stop_timer(conn, actor)
    matter_id, pending_id, cur = _target(conn, actor, data)
    rate, cost = common.resolve_rate(conn, actor, matter_id, cur)
    entry_id = new_id("TE")
    conn.execute("""INSERT INTO time_entries (entry_id, member_id, matter_id, pending_id, work_date, minutes, narrative, currency,
                                              rate_minor, cost_minor, timer_started_at)
                    VALUES (%s, %s, %s, %s, current_date, 0, %s, %s, %s, %s, now())""",
                 (entry_id, actor, matter_id, pending_id, str(data.get("narrative") or "")[:MAX_NARRATIVE], cur, rate, cost))
    emit(conn, "ops.time.timer", "time_entry", entry_id, actor=actor, matter_id=matter_id, payload={"running": True})
    conn.commit()
    return _view(conn, one(conn, "SELECT * FROM time_entries WHERE entry_id = %s", (entry_id,)))


@guard
def stop_timer(conn, actor: str | None) -> dict | None:
    row = one(conn, "SELECT * FROM time_entries WHERE member_id = %s AND timer_started_at IS NOT NULL", (actor,))
    if row is None:
        return None
    elapsed = one(conn, "SELECT ceil(extract(epoch FROM now() - %s::timestamptz) / 60)::int AS m", (row["timer_started_at"],))["m"]
    minutes = min(1440, row["minutes"] + common.round_minutes(conn, max(1, elapsed)))
    conn.execute("UPDATE time_entries SET minutes = %s, timer_started_at = NULL, row_version = row_version + 1, updated_at = now() "
                 "WHERE entry_id = %s", (minutes, row["entry_id"]))
    emit(conn, "ops.time.timer", "time_entry", row["entry_id"], actor=actor, matter_id=row["matter_id"], payload={"running": False})
    conn.commit()
    audit.record("ops.time.record", member_id=actor, object_type="time_entry", object_id=row["entry_id"], matter_id=row["matter_id"],
                 detail={"minutes": minutes, "timer": True})
    return _view(conn, one(conn, "SELECT * FROM time_entries WHERE entry_id = %s", (row["entry_id"],)))


# ── reading ─────────────────────────────────────────────────────────────────

def my_entries(conn, actor: str | None, start: str | None, end: str | None) -> dict:
    today = common.as_date(db_today(conn), "today")
    s = common.as_date(start, "start") if start else today - timedelta(days=today.weekday())
    e = common.as_date(end, "end") if end else s + timedelta(days=6)
    rows = conn.execute("SELECT * FROM time_entries WHERE member_id = %s AND work_date BETWEEN %s AND %s "
                        "ORDER BY work_date DESC, created_at DESC", (actor, s, e)).fetchall()
    items = [_view(conn, r) for r in rows]
    by_day: dict[str, int] = {}
    for r in rows:
        by_day[str(r["work_date"])] = by_day.get(str(r["work_date"]), 0) + r["minutes"]
    running = one(conn, "SELECT * FROM time_entries WHERE member_id = %s AND timer_started_at IS NOT NULL", (actor,))
    return {"start": str(s), "end": str(e), "items": items, "minutes_by_day": by_day,
            "total_minutes": sum(r["minutes"] for r in rows),
            "billable_minutes": sum(r["minutes"] for r in rows if r["billable"]),
            "running": _view(conn, running) if running else None}


def matter_entries(conn, actor: str | None, matter_id: str) -> dict:
    """Everyone's time on the matter for those who manage it or finance; otherwise the caller's own."""
    common.require_matter(conn, matter_id)
    if not common.sees_billing(conn, actor, matter_id) and common.level(conn, actor, matter_id) == "none":
        raise FirmError(404, "Matter not found or access denied")
    everyone = common.sees_billing(conn, actor, matter_id)
    rows = conn.execute(
        f"""SELECT t.*, m.name AS member_name FROM time_entries t JOIN members m ON m.member_id = t.member_id
            WHERE t.matter_id = %s {'' if everyone else 'AND t.member_id = %s'}
            ORDER BY t.work_date DESC, t.created_at DESC LIMIT 1000""",
        (matter_id,) if everyone else (matter_id, actor)).fetchall()
    return {"everyone": everyone, "items": [_view(conn, r) for r in rows],
            "unbilled_minutes": sum(r["minutes"] for r in rows if r["status"] == "recorded" and r["billable"]),
            "unbilled_value_minor": sum(common.fee_for(r["minutes"], r["rate_minor"]) for r in rows
                                        if r["status"] == "recorded" and r["billable"])}


def pickable_matters(conn, actor: str | None, q: str | None = None, limit: int = 30) -> list[dict]:
    """Matters the caller can record time on (open or pending, on their team), most recently used first, plus open
    pending matters they can see. This is the timesheet picker; a matter opened a second ago is in it."""
    from app.api.acl import ACL_CLAUSE

    like = f"%{(q or '').strip()}%"
    rows = conn.execute(
        f"""SELECT m.matter_id, m.matter_code, m.matter_number, m.title, m.client_name, m.status,
                  (SELECT max(t.created_at) FROM time_entries t WHERE t.matter_id = m.matter_id AND t.member_id = %(me)s) AS last_used
           FROM matters m JOIN permissions p ON p.matter_id = m.matter_id
           WHERE m.status IN ('Open', 'Pending') AND {ACL_CLAUSE}
             AND (EXISTS (SELECT 1 FROM matter_members mm WHERE mm.matter_id = m.matter_id AND mm.member_id = %(me)s
                          AND mm.ended_at IS NULL))
             AND (%(q)s = '%%%%' OR m.title ILIKE %(q)s OR m.matter_code ILIKE %(q)s OR m.client_name ILIKE %(q)s
                  OR coalesce(m.matter_number, '') ILIKE %(q)s)
           ORDER BY last_used DESC NULLS LAST, m.created_at DESC NULLS LAST
           LIMIT %(limit)s""", {"me": actor, "member_id": actor, "q": like, "limit": limit}).fetchall()
    out = [dict(r, kind="matter") for r in rows
           if common.LEVELS.get(common.level(conn, actor, r["matter_id"], frozen_ok=False), 0) >= common.LEVELS["edit"]]
    for p in visible_pending(conn, actor):
        if not q or q.lower() in (p["label"] + " " + p["client_name"]).lower():
            out.append({"kind": "pending", "pending_id": p["pending_id"], "title": p["label"], "client_name": p["client_name"],
                        "matter_code": None, "status": "Pending matter"})
    return out


# ── pending matters ─────────────────────────────────────────────────────────

def visible_pending(conn, actor: str | None) -> list[dict]:
    everyone = common.firm_view(conn, actor)
    return conn.execute(
        f"""SELECT p.*, coalesce((SELECT sum(minutes) FROM time_entries t WHERE t.pending_id = p.pending_id), 0) AS minutes
            FROM pending_matters p
            WHERE p.status = 'open'
              {'' if everyone else 'AND (p.created_by = %(me)s OR EXISTS (SELECT 1 FROM time_entries t WHERE t.pending_id = p.pending_id AND t.member_id = %(me)s))'}
            ORDER BY p.created_at DESC""", {"me": actor}).fetchall()


@guard
def create_pending(conn, actor: str | None, data: dict) -> dict:
    _require_recorder(conn, actor)
    label = str(data.get("label") or "").strip()
    if not 1 <= len(label) <= 200:
        raise FirmError(422, "label: say what the work is, e.g. 'ABC Solar – DISCOM dispute'")
    client_id, client_name = data.get("client_id") or None, str(data.get("client_name") or "").strip()[:200]
    if client_id:
        c = one(conn, "SELECT name FROM clients WHERE client_id = %s", (client_id,))
        if c is None:
            raise FirmError(422, "Unknown client")
        client_name = c["name"]
    pid = new_id("PM")
    conn.execute("INSERT INTO pending_matters (pending_id, label, client_id, client_name, created_by) VALUES (%s, %s, %s, %s, %s)",
                 (pid, label, client_id, client_name, actor))
    emit(conn, "ops.pending.created", "pending_matter", pid, actor=actor, payload={})  # the label stays private to its people
    conn.commit()
    audit.record("ops.pending.create", member_id=actor, object_type="pending_matter", object_id=pid, detail={"label": label})
    return dict(one(conn, "SELECT * FROM pending_matters WHERE pending_id = %s", (pid,)), minutes=0)


def suggestions_for_matter(conn, actor: str | None, matter_id: str) -> list[dict]:
    """Open pending matters that look like this matter: same client, or a label/client name that resembles it."""
    m = common.require_matter(conn, matter_id)
    level = common.level(conn, actor, matter_id)
    if level == "none":
        raise FirmError(404, "Matter not found or access denied")
    rows = conn.execute(
        """SELECT p.*, coalesce((SELECT sum(minutes) FROM time_entries t WHERE t.pending_id = p.pending_id), 0) AS minutes,
                  (SELECT count(DISTINCT member_id) FROM time_entries t WHERE t.pending_id = p.pending_id) AS people,
                  greatest(similarity(lower(p.label), lower(%(title)s)), similarity(lower(p.client_name), lower(%(client)s)),
                           similarity(lower(p.label), lower(%(client)s))) AS score
           FROM pending_matters p
           WHERE p.status = 'open'
             AND (p.client_id = %(cid)s OR similarity(lower(p.client_name), lower(%(client)s)) > 0.3
                  OR similarity(lower(p.label), lower(%(client)s)) > 0.25 OR similarity(lower(p.label), lower(%(title)s)) > 0.3)
           ORDER BY (p.client_id = %(cid)s) DESC, score DESC LIMIT 10""",
        {"cid": m["client_id"], "client": m["client_name"] or "", "title": m["title"]}).fetchall()
    visible = {p["pending_id"] for p in visible_pending(conn, actor)}
    manages = level == "manage"
    return [dict(r, hours=round(r["minutes"] / 60, 2), score=round(float(r["score"] or 0), 2)) for r in rows
            if manages or r["pending_id"] in visible]


@guard
def convert(conn, actor: str | None, pending_id: str, matter_id: str) -> dict:
    """Move every entry on the pending matter to the opened matter (one approved step, audited)."""
    p = _pending(conn, pending_id)
    m = common.require_matter(conn, matter_id)
    lvl = common.level(conn, actor, matter_id, frozen_ok=False)
    if not (lvl == "manage" or (p["created_by"] == actor and common.LEVELS.get(lvl, 0) >= 2)):
        raise FirmError(403, "Only the matter's lead, or whoever created the pending matter and is on the team, can move its time")
    if m["status"] != "Open":
        raise FirmError(409, "Activate this matter before transferring pending time")
    terms = common.billing_terms(conn, matter_id)
    entries = conn.execute("SELECT * FROM time_entries WHERE pending_id = %s FOR UPDATE", (pending_id,)).fetchall()
    people: dict[str, int] = {}
    for e in entries:
        rate, cost = common.resolve_rate(conn, e["member_id"], matter_id, terms["currency"])
        conn.execute("""UPDATE time_entries SET matter_id = %s, pending_id = NULL, moved_from_pending = %s, currency = %s,
                               rate_minor = %s, cost_minor = %s, row_version = row_version + 1, updated_at = now()
                        WHERE entry_id = %s""", (matter_id, pending_id, terms["currency"], rate, cost, e["entry_id"]))
        people[e["member_id"]] = people.get(e["member_id"], 0) + e["minutes"]
    conn.execute("UPDATE pending_matters SET status = 'converted', converted_matter_id = %s, converted_by = %s, converted_at = now() "
                 "WHERE pending_id = %s", (matter_id, actor, pending_id))
    # The "Move … h?" question is answered: it no longer waits in anyone's Inbox.
    conn.execute("""UPDATE ops_notifications SET read_at = coalesce(read_at, now())
                    WHERE entity_type = 'pending_matter' AND entity_id = %s AND kind = 'pending.match' AND read_at IS NULL""",
                 (pending_id,))
    total = sum(people.values())
    for member, minutes in people.items():
        if member != actor:
            common.notify(conn, member, "time.moved", f"{minutes / 60:g} h moved to {m['matter_code']}",
                          f"Your time on '{p['label']}' now sits on {m['matter_code']} — {m['title']}.",
                          f"/matters/{matter_id}", "matter", matter_id)
    emit(conn, "ops.pending.converted", "pending_matter", pending_id, actor=actor, matter_id=matter_id,
         payload={"entries": len(entries), "minutes": total})
    conn.commit()
    audit.record("ops.pending.convert", member_id=actor, object_type="pending_matter", object_id=pending_id, matter_id=matter_id,
                 detail={"entries": [e["entry_id"] for e in entries], "minutes": total, "people": people})
    return {"pending_id": pending_id, "matter_id": matter_id, "matter_code": m["matter_code"], "entries_moved": len(entries),
            "minutes_moved": total, "hours_moved": round(total / 60, 2)}


@guard
def drop_pending(conn, actor: str | None, pending_id: str) -> None:
    p = _pending(conn, pending_id)
    if p["created_by"] != actor and not common.firm_view(conn, actor):
        raise FirmError(403, "Only whoever created it can drop a pending matter")
    if one(conn, "SELECT 1 AS ok FROM time_entries WHERE pending_id = %s", (pending_id,)):
        raise FirmError(409, "Time is recorded on it: move that time to a matter first")
    conn.execute("UPDATE pending_matters SET status = 'dropped' WHERE pending_id = %s", (pending_id,))
    emit(conn, "ops.pending.dropped", "pending_matter", pending_id, actor=actor, payload={})
    conn.commit()


def notify_on_open(conn, matter_id: str, actor: str | None) -> int:
    """After a matter opens: tell whoever has time on a matching pending matter that it can move (doc §13)."""
    sent = 0
    m = common.require_matter(conn, matter_id)
    if m["status"] != "Open":
        return 0
    for s in _matching_pending(conn, matter_id):
        owner = s["created_by"]
        if not s["minutes"] or common.level(conn, owner, matter_id, frozen_ok=False) not in ("edit", "manage"):
            continue
        common.notify(conn, s["created_by"], "pending.match",
                      f"Move {s['minutes'] / 60:g} h from '{s['label']}' to {m['matter_code']}?",
                      f"{m['title']} was just opened. Approve to move the time recorded against the pending matter.",
                      f"/matters/{matter_id}", "pending_matter", s["pending_id"])
        sent += 1
    if sent:
        conn.commit()
    return sent


def _matching_pending(conn, matter_id: str) -> list[dict]:
    m = common.require_matter(conn, matter_id)
    return conn.execute(
        """SELECT p.*, coalesce((SELECT sum(minutes) FROM time_entries t WHERE t.pending_id = p.pending_id), 0) AS minutes
           FROM pending_matters p
           WHERE p.status = 'open' AND (p.client_id = %(cid)s OR similarity(lower(p.client_name), lower(%(client)s)) > 0.3
                                        OR similarity(lower(p.label), lower(%(client)s)) > 0.25)""",
        {"cid": m["client_id"], "client": m["client_name"] or ""}).fetchall()
