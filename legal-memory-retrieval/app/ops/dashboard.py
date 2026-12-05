"""The MatterOps home: the partner dashboard, unbilled-work alerts, matter health and notifications (plan 48, 1.6, 2.8, 4.3)."""
from __future__ import annotations

from app.firm import FirmError, db_today, one, settings as firm_settings
from app.ops import common, payments, readiness, time as time_svc
from app.ops.invoices import list_invoices


def unbilled(conn, actor: str | None, *, mine: bool = True, older_than_days: int | None = None) -> dict:
    """Recorded billable time and expenses not yet on an invoice, per matter (hourly and capped matters)."""
    days = older_than_days if older_than_days is not None else int(firm_settings.get(conn, "ops.unbilled_alert_days"))
    everyone = common.firm_view(conn, actor) and not mine
    rows = conn.execute(
        f"""SELECT m.matter_id, m.matter_code, m.title, m.client_name, coalesce(b.currency, %(cur)s) AS currency,
                   coalesce(b.arrangement, 'hourly') AS arrangement,
                   sum(t.minutes)::bigint AS minutes, sum((t.minutes * t.rate_minor + 30) / 60)::bigint AS value_minor,
                   min(t.work_date) AS oldest, sum((t.minutes * t.rate_minor + 30) / 60) FILTER (WHERE t.work_date < current_date - %(days)s)::bigint AS stale_minor
            FROM time_entries t JOIN matters m ON m.matter_id = t.matter_id LEFT JOIN matter_billing b ON b.matter_id = m.matter_id
            WHERE t.status = 'recorded' AND t.billable AND t.minutes > 0 AND coalesce(b.arrangement, 'hourly') IN ('hourly', 'capped')
              {'' if everyone else '''AND EXISTS (SELECT 1 FROM matter_members mm WHERE mm.matter_id = m.matter_id AND mm.member_id = %(me)s
                                                 AND lower(mm.role_on_matter) = 'lead' AND mm.ended_at IS NULL)'''}
            GROUP BY m.matter_id, m.matter_code, m.title, m.client_name, b.currency, b.arrangement
            ORDER BY value_minor DESC LIMIT 100""", {"me": actor, "days": days, "cur": firm_settings.get(conn, "ops.currency")}).fetchall()
    totals: dict[str, int] = {}
    stale: dict[str, int] = {}
    rows = [r for r in rows if not common.screened(conn, actor, r["matter_id"])
            and (everyone or common.level(conn, actor, r["matter_id"]) == "manage")]
    for r in rows:
        totals[r["currency"]] = totals.get(r["currency"], 0) + (r["value_minor"] or 0)
        stale[r["currency"]] = stale.get(r["currency"], 0) + (r["stale_minor"] or 0)
    return {"items": [dict(r, hours=round((r["minutes"] or 0) / 60, 2), stale_minor=r["stale_minor"] or 0) for r in rows],
            "total_by_currency": totals, "stale_by_currency": stale, "older_than_days": days}


def health(conn, matter_id: str) -> dict:
    """Green / amber / red from deadlines, overdue invoices, unbilled time, inactivity, pending approvals (doc §39 B)."""
    r = one(conn, """SELECT
          (SELECT count(*) FROM matter_deadlines d WHERE d.matter_id = %(m)s AND d.done_at IS NULL AND d.due_on < current_date) AS missed,
          (SELECT count(*) FROM matter_deadlines d WHERE d.matter_id = %(m)s AND d.done_at IS NULL
                                                    AND d.due_on BETWEEN current_date AND current_date + 7) AS due_soon,
          (SELECT count(*) FROM invoices i WHERE i.matter_id = %(m)s AND i.stage IN ('sent', 'part_paid') AND i.due_on < current_date - 30) AS long_overdue,
          (SELECT count(*) FROM invoices i WHERE i.matter_id = %(m)s AND i.stage IN ('sent', 'part_paid') AND i.due_on < current_date) AS overdue,
          (SELECT coalesce(sum(minutes), 0)::bigint FROM time_entries t WHERE t.matter_id = %(m)s AND t.status = 'recorded' AND t.billable
                                                                AND t.work_date < current_date - 60) AS stale_minutes,
          (SELECT max(work_date) FROM time_entries t WHERE t.matter_id = %(m)s) AS last_time,
          (SELECT status FROM matters WHERE matter_id = %(m)s) AS status""", {"m": matter_id})
    reasons, score = [], 0
    if r["missed"]:
        reasons.append(f"{r['missed']} deadline(s) missed"); score += 3
    if r["due_soon"]:
        reasons.append(f"{r['due_soon']} deadline(s) within 7 days"); score += 1
    if r["long_overdue"]:
        reasons.append("invoice over 30 days overdue"); score += 2
    elif r["overdue"]:
        reasons.append("invoice overdue"); score += 1
    if r["stale_minutes"]:
        reasons.append(f"{r['stale_minutes'] / 60:g} h unbilled for over 60 days"); score += 1
    if r["status"] == "Pending":
        reasons.append("still pending opening"); score += 1
    return {"matter_id": matter_id, "rag": "red" if score >= 3 else "amber" if score >= 1 else "green", "reasons": reasons}


def home(conn, actor: str | None) -> dict:
    """One screen every morning (doc §9.1)."""
    if actor is None:
        raise FirmError(401, "Sign in")
    mine = conn.execute(
        """SELECT m.matter_id, m.matter_code, m.title, m.client_name, m.status, m.opened_date, mm.role_on_matter
           FROM matters m JOIN matter_members mm ON mm.matter_id = m.matter_id
           WHERE mm.member_id = %s AND mm.ended_at IS NULL AND m.status IN ('Open', 'Pending')
           ORDER BY m.opened_date DESC NULLS LAST""", (actor,)).fetchall()
    mine = [m for m in mine if common.level(conn, actor, m["matter_id"]) != "none"]
    leads = [m for m in mine if (m["role_on_matter"] or "").lower() == "lead"]
    today = db_today(conn)
    rec = payments.receivables(conn, actor, mine=not common.firm_view(conn, actor))
    unb = unbilled(conn, actor, mine=not common.firm_view(conn, actor))
    awaiting = list_invoices(conn, actor, stage="awaiting_me")
    week = time_svc.my_entries(conn, actor, None, None)
    flagged = []
    for m in leads[:60]:
        h = health(conn, m["matter_id"])
        if h["rag"] != "green":
            flagged.append({**h, "matter_code": m["matter_code"], "title": m["title"]})
    unpaid_clients = sorted({i["client_name"] for i in rec["items"] if i["client_name"]})
    drafts = conn.execute("SELECT draft_id, source, extracted, created_at FROM matter_drafts WHERE created_by = %s AND status = 'draft' "
                          "ORDER BY created_at DESC LIMIT 10", (actor,)).fetchall()
    return {
        "today": today,
        "scope": rec["scope"],
        "counts": {
            "active_matters": len(mine),
            "leading": len(leads),
            "new_this_month": sum(1 for m in mine if m["opened_date"] and str(m["opened_date"])[:7] == today[:7]),
            "pending_openings": sum(1 for m in mine if m["status"] == "Pending") + len(drafts),
            "invoices_awaiting_me": len(awaiting),
            "overdue_invoices": sum(1 for i in rec["items"] if i["overdue"]),
            "clients_with_unpaid_invoices": len(unpaid_clients),
            "high_risk_matters": sum(1 for f in flagged if f["rag"] == "red"),
        },
        "receivables": {"outstanding_by_currency": rec["outstanding_by_currency"], "overdue_by_currency": rec["overdue_by_currency"],
                        "top": rec["items"][:8]},
        "unbilled": {"total_by_currency": unb["total_by_currency"], "stale_by_currency": unb["stale_by_currency"],
                     "older_than_days": unb["older_than_days"], "top": unb["items"][:8]},
        "invoices_awaiting_me": awaiting[:10],
        "deadlines": _my_dates(conn, actor, 30),
        "pending_openings": [m for m in mine if m["status"] == "Pending"][:10],
        "intake_drafts": drafts,
        "pending_time": time_svc.visible_pending(conn, actor)[:10],
        "flagged_matters": sorted(flagged, key=lambda f: f["rag"] != "red")[:10],
        "my_week": {"total_minutes": week["total_minutes"], "billable_minutes": week["billable_minutes"],
                    "minutes_by_day": week["minutes_by_day"], "running": week["running"]},
        "notifications": notifications(conn, actor, unread_only=True, limit=10),
    }


def notifications(conn, actor: str | None, *, unread_only: bool = False, limit: int = 50) -> list[dict]:
    return conn.execute(f"""SELECT * FROM ops_notifications WHERE member_id = %s {'AND read_at IS NULL' if unread_only else ''}
                            ORDER BY created_at DESC LIMIT %s""", (actor, limit)).fetchall()


def mark_read(conn, actor: str | None, ids: list[str] | None) -> int:
    if ids:
        cur = conn.execute("UPDATE ops_notifications SET read_at = now() WHERE member_id = %s AND notification_id = ANY(%s) AND read_at IS NULL",
                           (actor, ids))
    else:
        cur = conn.execute("UPDATE ops_notifications SET read_at = now() WHERE member_id = %s AND read_at IS NULL", (actor,))
    conn.commit()
    return cur.rowcount


def _my_dates(conn, actor: str | None, days: int) -> list[dict]:
    """The calendar's "My dates" for the next ``days`` (court dates, hearings, events, MatterOps deadlines), in the
    shape the overview has always used, so the overview, Home and the Calendar list the same dates."""
    from datetime import date, timedelta

    from app import clock
    from app.firm import calendar

    today = clock.today()
    out = []
    for it in calendar.list_items(conn, actor, today, today + timedelta(days=days), "mine")["items"]:
        if it["status"] != "open":
            continue
        due = date.fromisoformat(it["start"][:10])
        out.append({"deadline_id": it["id"], "matter_id": it.get("matter_id"), "matter_code": it.get("matter_number") or it.get("matter_code"),
                    "matter_title": it.get("matter_title"), "kind": it["kind"], "label": it["title"], "due_on": due,
                    "days_left": (due - today).days, "basis": "", "done_at": None})
    return out
