"""Walls above the single matter, lifting a wall with two people, and the access report (plan 21, S11c).

- A **client wall** screens a person from every matter of a client, including matters opened later.
- **Lifting a screen takes two people** when the firm says so: one asks, another approves. The approver is
  another person who manages walls; in a firm with a single Risk officer, an administrator who manages roles.
- The **access report** says who touched a matter between two dates and who was turned away.

Screens themselves stay in ``matter_screens`` (the table the compiled access list reads), so everything
that already honours a screen honours a client wall with no further change.
"""
from __future__ import annotations

import uuid
from typing import Any

from app.access import AccessError, _one, _rows, has_permission, manages_access, require_permission
from app.audit import events as audit
from app.firm import settings as firm_settings

SCOPES = ("matter", "client")


def _need_reason(reason: str, what: str) -> str:
    why = (reason or "").strip()
    if len(why) < 3:
        raise AccessError(422, f"Say why {what}")
    return why[:500]


# ── client walls ─────────────────────────────────────────────────────────────

def client_screens(conn, actor: str | None, client_id: str) -> list[dict]:
    require_permission(conn, actor, "walls.manage")
    return _rows(conn, """
        SELECT s.client_id, s.member_id, m.name, s.reason, s.created_at, cb.name AS created_by_name,
               (SELECT count(*) FROM matter_screens ms JOIN matters mt USING (matter_id)
                 WHERE mt.client_id = s.client_id AND ms.member_id = s.member_id) AS matters
        FROM client_screens s JOIN members m USING (member_id) LEFT JOIN members cb ON cb.member_id = s.created_by
        WHERE s.client_id = %s ORDER BY m.name""", (client_id,))


def all_client_screens(conn, actor: str | None) -> list[dict]:
    require_permission(conn, actor, "walls.manage")
    return _rows(conn, """
        SELECT s.client_id, c.name AS client_name, c.client_number, s.member_id, m.name, s.reason, s.created_at
        FROM client_screens s JOIN members m USING (member_id) JOIN clients c USING (client_id)
        ORDER BY c.name, m.name""", ())


def add_client_screen(conn, actor: str | None, client_id: str, member_id: str, reason: str) -> dict[str, Any]:
    """Screen a person from every matter of this client, now and for matters opened later."""
    require_permission(conn, actor, "walls.manage")
    why = _need_reason(reason, "this person is being screened from the client")
    if not _one(conn, "SELECT 1 AS ok FROM clients WHERE client_id = %s", (client_id,)):
        raise AccessError(404, "Client not found")
    if not _one(conn, "SELECT 1 AS ok FROM members WHERE member_id = %s", (member_id,)):
        raise AccessError(404, "Member not found")
    leads = _rows(conn, """SELECT m.matter_number, m.title FROM matter_members mm JOIN matters m USING (matter_id)
                           WHERE m.client_id = %s AND mm.member_id = %s AND lower(mm.role_on_matter) = 'lead'
                             AND (mm.ended_at IS NULL OR mm.ended_at >= current_date) AND m.status NOT IN ('Closed', 'Archived')""",
                  (client_id, member_id))
    if leads:
        raise AccessError(409, f"This person leads {len(leads)} open matter(s) of this client; hand those over first")
    conn.execute(
        """INSERT INTO client_screens (client_id, member_id, reason, created_by) VALUES (%s, %s, %s, %s)
           ON CONFLICT (client_id, member_id) DO UPDATE SET reason = EXCLUDED.reason""", (client_id, member_id, why, actor))
    done = conn.execute(
        """INSERT INTO matter_screens (matter_id, member_id, reason, created_by, via_client)
           SELECT matter_id, %s, %s, %s, true FROM matters WHERE client_id = %s
           ON CONFLICT (matter_id, member_id) DO NOTHING RETURNING matter_id""",
        (member_id, f"Client wall: {why}"[:500], actor, client_id)).fetchall()
    audit.record_in(conn, "access.client_screen", member_id=actor, object_type="client", object_id=client_id,
                          detail={"member_id": member_id, "reason": why, "matters": len(done)})
    conn.commit()
    return {"client_id": client_id, "member_id": member_id, "reason": why, "matters": len(done)}


def screened_from_client(conn, client_id: str | None, member_ids: list[str]) -> list[dict]:
    """Which of these people a client wall keeps off this client's matters."""
    if not client_id or not member_ids:
        return []
    return _rows(conn, """SELECT s.member_id, m.name FROM client_screens s JOIN members m USING (member_id)
                          WHERE s.client_id = %s AND s.member_id = ANY(%s)""", (client_id, list(member_ids)))


def apply_to_new_matter(conn, matter_id: str, client_id: str | None) -> int:
    """A matter just opened for a walled client: put the client's screens on it. The caller commits."""
    if not client_id:
        return 0
    rows = conn.execute(
        """INSERT INTO matter_screens (matter_id, member_id, reason, created_by, via_client)
           SELECT %s, member_id, left('Client wall: ' || reason, 500), created_by, true FROM client_screens WHERE client_id = %s
           ON CONFLICT (matter_id, member_id) DO NOTHING RETURNING member_id""", (matter_id, client_id)).fetchall()
    return len(rows)


def _lift_client(conn, client_id: str, member_id: str) -> int:
    conn.execute("DELETE FROM client_screens WHERE client_id = %s AND member_id = %s", (client_id, member_id))
    gone = conn.execute(
        """DELETE FROM matter_screens ms USING matters m WHERE m.matter_id = ms.matter_id AND m.client_id = %s
           AND ms.member_id = %s AND ms.via_client RETURNING ms.matter_id""", (client_id, member_id)).fetchall()
    for wall in _rows(conn, "SELECT wall_id FROM opposing_walls WHERE ended_at IS NULL", ()):
        conn.execute("SELECT opposing_wall_sync(%s)", (wall["wall_id"],))
    return len(gone)


# ── lifting a screen ─────────────────────────────────────────────────────────

def _approvers(conn, exclude: str | None) -> list[str]:
    """Who may approve lifting a screen that ``exclude`` asked for."""
    def holders(permission: str) -> list[str]:
        return [r["member_id"] for r in _rows(conn, """
            SELECT DISTINCT mr.member_id FROM member_roles mr JOIN role_permissions rp USING (firm_id, role_key) JOIN members m ON m.member_id = mr.member_id
            WHERE rp.permission = %s AND m.active AND mr.member_id IS DISTINCT FROM %s""", (permission, exclude))]
    return holders("walls.manage") or holders("roles.manage")


def _exists(conn, scope: str, scope_id: str, member_id: str) -> dict | None:
    if scope == "client":
        return _one(conn, "SELECT reason FROM client_screens WHERE client_id = %s AND member_id = %s", (scope_id, member_id))
    return _one(conn, "SELECT reason, via_client, via_wall FROM matter_screens WHERE matter_id = %s AND member_id = %s", (scope_id, member_id))


def _do_lift(conn, scope: str, scope_id: str, member_id: str) -> int:
    if scope == "client":
        return _lift_client(conn, scope_id, member_id)
    conn.execute("DELETE FROM matter_screens WHERE matter_id = %s AND member_id = %s", (scope_id, member_id))
    return 1


def lift(conn, actor: str | None, scope: str, scope_id: str, member_id: str, reason: str = "") -> dict[str, Any]:
    """Lift a screen, or (when the firm requires two people) ask for it to be lifted.

    Returns ``{"lifted": True}`` or ``{"lifted": False, "pending": {...}}``.
    """
    require_permission(conn, actor, "walls.manage")
    if scope not in SCOPES:
        raise AccessError(422, "scope must be matter or client")
    current = _exists(conn, scope, scope_id, member_id)
    if current is None:
        raise AccessError(404, "Screen not found")
    if scope == "matter" and current.get("via_client"):
        raise AccessError(409, "This screen comes from a client wall; lift the client wall instead")
    if scope == "matter" and current.get("via_wall"):
        raise AccessError(409, "This screen comes from an opposing-team wall; it goes when that wall ends")
    if not firm_settings.get(conn, "walls.two_person_removal") or actor is None:
        _do_lift(conn, scope, scope_id, member_id)
        audit.record_in(conn, "access.unscreen", member_id=actor, object_type=scope, object_id=scope_id,
                              matter_id=scope_id if scope == "matter" else None, detail={"member_id": member_id, "reason": (reason or "").strip()[:500]})
        conn.commit()
        return {"lifted": True}
    why = _need_reason(reason, "the screen should be lifted")
    if not _approvers(conn, actor):
        raise AccessError(409, "Lifting a screen needs a second person, and nobody else manages walls or roles. Give someone the Risk role first.")
    open_request = _one(conn, "SELECT request_id FROM screen_removals WHERE scope = %s AND scope_id = %s AND member_id = %s AND status = 'pending'",
                        (scope, scope_id, member_id))
    if open_request:
        raise AccessError(409, "Someone has already asked for this screen to be lifted; it is waiting for a second person")
    rid = "SRM-" + uuid.uuid4().hex[:12].upper()
    conn.execute("INSERT INTO screen_removals (request_id, scope, scope_id, member_id, reason, requested_by) VALUES (%s, %s, %s, %s, %s, %s)",
                 (rid, scope, scope_id, member_id, why, actor))
    audit.record_in(conn, "access.unscreen.requested", member_id=actor, object_type=scope, object_id=scope_id,
                          matter_id=scope_id if scope == "matter" else None, detail={"member_id": member_id, "reason": why, "request_id": rid})
    conn.commit()
    return {"lifted": False, "pending": _removal(conn, rid)}


def _removal(conn, request_id: str) -> dict:
    return _one(conn, """
        SELECT r.request_id, r.scope, r.scope_id, r.member_id, sm.name, r.reason, r.status, r.requested_by, rb.name AS requested_by_name,
               r.requested_at, r.decided_by, db.name AS decided_by_name, r.decided_at, r.decision_note,
               CASE r.scope WHEN 'matter' THEN (SELECT coalesce(matter_number || ' · ', '') || title FROM matters WHERE matter_id = r.scope_id)
                            ELSE (SELECT name FROM clients WHERE client_id = r.scope_id) END AS scope_label
        FROM screen_removals r JOIN members sm ON sm.member_id = r.member_id
        LEFT JOIN members rb ON rb.member_id = r.requested_by LEFT JOIN members db ON db.member_id = r.decided_by
        WHERE r.request_id = %s""", (request_id,))


def removals(conn, actor: str | None, status: str = "pending") -> list[dict]:
    """Requests to lift a screen; ``can_decide`` says whether this person may be the second person."""
    if not (has_permission(conn, actor, "walls.manage") or has_permission(conn, actor, "roles.manage")):
        raise AccessError(403, "Requires walls.manage")
    ids = [r["request_id"] for r in _rows(conn, "SELECT request_id FROM screen_removals WHERE status = %s ORDER BY requested_at DESC LIMIT 200", (status,))]
    out = []
    for rid in ids:
        row = _removal(conn, rid)
        row["can_decide"] = row["status"] == "pending" and actor is not None and actor in _approvers(conn, row["requested_by"])
        out.append(row)
    return out


def decide(conn, actor: str | None, request_id: str, approve: bool, note: str = "") -> dict[str, Any]:
    """The second person approves (the screen is lifted) or refuses. Never the person who asked."""
    row = _one(conn, "SELECT * FROM screen_removals WHERE request_id = %s FOR UPDATE", (request_id,))
    if row is None:
        raise AccessError(404, "Request not found")
    if row["status"] != "pending":
        raise AccessError(409, "This request was already decided")
    if actor is None or actor == row["requested_by"]:
        raise AccessError(403, "The person who asked cannot also approve: a second person must decide")
    if actor not in _approvers(conn, row["requested_by"]):
        raise AccessError(403, "Only another person who manages walls can decide this")
    lifted = 0
    if approve:
        if _exists(conn, row["scope"], row["scope_id"], row["member_id"]) is not None:
            lifted = _do_lift(conn, row["scope"], row["scope_id"], row["member_id"])
    conn.execute("UPDATE screen_removals SET status = %s, decided_by = %s, decided_at = now(), decision_note = %s WHERE request_id = %s",
                 ("approved" if approve else "refused", actor, (note or "").strip()[:500], request_id))
    audit.record_in(conn, "access.unscreen" if approve else "access.unscreen.refused", member_id=actor, object_type=row["scope"], object_id=row["scope_id"],
                          matter_id=row["scope_id"] if row["scope"] == "matter" else None,
                          detail={"member_id": row["member_id"], "request_id": request_id, "requested_by": row["requested_by"], "reason": row["reason"],
                                  "note": (note or "").strip()[:500], "matters": lifted})
    conn.commit()
    return _removal(conn, request_id)


# ── access report ────────────────────────────────────────────────────────────

def report(conn, actor: str | None, matter_id: str, date_from: str | None = None, date_to: str | None = None) -> dict[str, Any]:
    """Who touched this matter between two dates (inclusive), what they did, and who was turned away.

    For those who may change the matter's access, and holders of ``audit.read``.
    """
    if not _one(conn, "SELECT 1 AS ok FROM matters WHERE matter_id = %s", (matter_id,)):
        raise AccessError(404, "Matter not found or access denied")
    if not (has_permission(conn, actor, "audit.read") or manages_access(conn, actor, matter_id)):
        raise AccessError(403, "Requires audit.read, or managing this matter's access")
    from datetime import date

    for value in (date_from, date_to):
        try:
            date.fromisoformat(value) if value else None
        except ValueError as exc:
            raise AccessError(422, "Dates are written YYYY-MM-DD") from exc
    if date_from and date_to and date_from > date_to:
        raise AccessError(422, "The first date is after the second")
    params = {"m": matter_id, "from": date_from, "to": date_to}
    scope = """(e.matter_id = %(m)s OR (e.object_type = 'matter' AND e.object_id = %(m)s))
               AND (%(from)s::date IS NULL OR e.occurred_at >= %(from)s::date)
               AND (%(to)s::date IS NULL OR e.occurred_at < %(to)s::date + 1)"""
    people = _rows(conn, f"""
        SELECT e.member_id, mb.name, mb.role,
               count(*) FILTER (WHERE e.outcome = 'success') AS actions,
               count(*) FILTER (WHERE e.outcome = 'success' AND e.action = 'document.view') AS views,
               count(*) FILTER (WHERE e.outcome = 'success' AND e.action = 'document.download') AS downloads,
               count(*) FILTER (WHERE e.outcome = 'success' AND e.action NOT IN ('document.view', 'document.download', 'matter.access')
                                      AND e.action NOT LIKE '%%.read' AND e.action NOT LIKE '%%.list') AS changes,
               count(*) FILTER (WHERE e.outcome = 'denied') AS denied,
               count(DISTINCT e.object_id) FILTER (WHERE e.object_type = 'document') AS documents,
               min(e.occurred_at) AS first_at, max(e.occurred_at) AS last_at
        FROM audit_events e LEFT JOIN members mb ON mb.member_id = e.member_id
        WHERE {scope} GROUP BY e.member_id, mb.name, mb.role ORDER BY max(e.occurred_at) DESC""", params)
    denied = _rows(conn, f"""
        SELECT e.occurred_at, e.member_id, mb.name, e.action, e.object_type, e.object_id, e.detail->>'reason' AS reason
        FROM audit_events e LEFT JOIN members mb ON mb.member_id = e.member_id
        WHERE {scope} AND e.outcome = 'denied' ORDER BY e.occurred_at DESC LIMIT 500""", params)
    access_changes = _rows(conn, f"""
        SELECT e.occurred_at, e.member_id, mb.name, e.action, e.detail
        FROM audit_events e LEFT JOIN members mb ON mb.member_id = e.member_id
        WHERE {scope} AND e.action LIKE 'access.%%' ORDER BY e.occurred_at DESC LIMIT 500""", params)
    audit.record("access.report", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"from": date_from, "to": date_to})
    return {"matter_id": matter_id, "from": date_from, "to": date_to, "people": people, "denied": denied, "access_changes": access_changes}


def report_csv(data: dict[str, Any]) -> str:
    import io

    from app import csv_safe

    out = io.StringIO()
    w = csv_safe.writer(out)
    w.writerow(["Person", "Title", "Actions", "Document views", "Downloads", "Changes", "Turned away", "Documents touched", "First", "Last"])
    for p in data["people"]:
        w.writerow([p["name"] or p["member_id"] or "(not signed in)", p["role"] or "", p["actions"], p["views"], p["downloads"], p["changes"],
                    p["denied"], p["documents"], p["first_at"], p["last_at"]])
    w.writerow([])
    w.writerow(["Turned away", "Person", "What", "On", "Why"])
    for d in data["denied"]:
        w.writerow([d["occurred_at"], d["name"] or d["member_id"] or "", d["action"], f"{d['object_type'] or ''} {d['object_id'] or ''}".strip(), d["reason"] or ""])
    return out.getvalue()
