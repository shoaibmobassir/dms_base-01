"""Records management (plan 21, S14): how long a closed matter is kept, what stops it being destroyed, and how
it is destroyed when its time comes.

- A **retention schedule** says how many years a matter is kept after it closes and what happens then (review
  it, or destroy it). A matter takes the schedule for its type when it closes; the date it falls due follows.
- A **legal hold** suspends all of that for the matters it names: nothing under a hold can be deleted,
  trashed or destroyed, by anyone, until the hold is released.
- A document **declared a record** is kept exactly as it is: no new versions, no trash.
- **Disposal takes two people**: one proposes, another approves. Destroying removes the documents for good and
  leaves the matter's shell and a certificate (what was destroyed, when, on whose authority).
- A **client-file export** is the whole file as one zip with an index, for when a client takes their file away.

Who: holders of ``records.manage`` (records managers, Risk). Declaring a single document a record is for
anyone who can edit it; undeclaring is records management.
"""
from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from datetime import date
from typing import Any

from app import access, csv_safe
from app.audit import events as audit
from app import clock

PERMISSION = "records.manage"
STARTS = ("closed", "opened")
ACTIONS = ("review", "destroy")
EXPORT_MAX_BYTES = 2 * 1024 * 1024 * 1024


class RecordsError(Exception):
    def __init__(self, status: int, detail: str, extra: dict | None = None):
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.extra = extra or {}


def _manager(conn, actor: str | None) -> None:
    if not access.has_permission(conn, actor, PERMISSION):
        raise RecordsError(403, "Records management is for records managers and Risk")


def _reason(text: str, what: str) -> str:
    why = (text or "").strip()
    if len(why) < 3:
        raise RecordsError(422, f"Say why {what}")
    return why[:1000]


def _rows(conn, sql: str, params: Any = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _one(conn, sql: str, params: Any = ()) -> dict | None:
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


# ── retention schedules ──────────────────────────────────────────────────────

def schedules(conn, actor: str | None) -> list[dict]:
    """Every schedule, with how many matters it governs. Readable by anyone who can open the records screen."""
    _manager(conn, actor)
    return _rows(conn, """
        SELECT s.*, (SELECT count(*) FROM matters m WHERE m.retention_schedule_id = s.schedule_id) AS matters
        FROM retention_schedules s ORDER BY s.is_default DESC, lower(s.name)""")


def _clean_schedule(data: dict, current: dict | None = None) -> dict:
    cur = current or {}
    name = " ".join(str(data.get("name", cur.get("name", "")) or "").split())
    if not 2 <= len(name) <= 120:
        raise RecordsError(422, "Give the schedule a name of 2 to 120 characters")
    years = data.get("years", cur.get("years"))
    if not isinstance(years, int) or isinstance(years, bool) or not 0 <= years <= 100:
        raise RecordsError(422, "Years kept must be a whole number from 0 to 100")
    starts = data.get("starts_from", cur.get("starts_from", "closed"))
    action = data.get("action", cur.get("action", "review"))
    if starts not in STARTS:
        raise RecordsError(422, f"starts_from must be one of {', '.join(STARTS)}")
    if action not in ACTIONS:
        raise RecordsError(422, f"action must be one of {', '.join(ACTIONS)}")
    types = data.get("matter_types", cur.get("matter_types", []))
    if not isinstance(types, list) or not all(isinstance(t, str) for t in types):
        raise RecordsError(422, "matter_types must be a list of matter types")
    return {"name": name, "years": years, "starts_from": starts, "action": action,
            "matter_types": sorted({" ".join(t.split()) for t in types if t.strip()}),
            "description": str(data.get("description", cur.get("description", "")) or "").strip()[:500],
            "is_default": bool(data.get("is_default", cur.get("is_default", False))),
            "active": bool(data.get("active", cur.get("active", True)))}


def save_schedule(conn, actor: str | None, data: dict, schedule_id: str | None = None) -> dict:
    _manager(conn, actor)
    current = _one(conn, "SELECT * FROM retention_schedules WHERE schedule_id = %s", (schedule_id,)) if schedule_id else None
    if schedule_id and current is None:
        raise RecordsError(404, "Schedule not found")
    s = _clean_schedule(data, current)
    clash = _one(conn, "SELECT schedule_id FROM retention_schedules WHERE lower(name) = lower(%s) AND schedule_id IS DISTINCT FROM %s", (s["name"], schedule_id))
    if clash:
        raise RecordsError(409, f"There is already a schedule called “{s['name']}”")
    if s["is_default"]:
        if not s["active"]:
            raise RecordsError(422, "The default schedule cannot be retired; make another the default first")
        conn.execute("UPDATE retention_schedules SET is_default = false WHERE is_default AND schedule_id IS DISTINCT FROM %s", (schedule_id,))
    elif current and current["is_default"]:
        raise RecordsError(422, "Make another schedule the default instead of unticking this one")
    sid = schedule_id or "RET-" + uuid.uuid4().hex[:10].upper()
    conn.execute(
        """INSERT INTO retention_schedules (schedule_id, name, description, years, starts_from, action, matter_types, is_default, active, created_by)
           VALUES (%(id)s, %(name)s, %(description)s, %(years)s, %(starts_from)s, %(action)s, %(matter_types)s, %(is_default)s, %(active)s, %(by)s)
           ON CONFLICT (schedule_id) DO UPDATE SET name = EXCLUDED.name, description = EXCLUDED.description, years = EXCLUDED.years,
               starts_from = EXCLUDED.starts_from, action = EXCLUDED.action, matter_types = EXCLUDED.matter_types,
               is_default = EXCLUDED.is_default, active = EXCLUDED.active, updated_at = now()""",
        {**s, "id": sid, "by": actor})
    # Matters already closed under this schedule fall due on the new terms (unless someone set their date by hand).
    conn.execute(
        """UPDATE matters m SET retention_due = (CASE WHEN %(starts)s = 'opened' THEN m.opened_date ELSE m.closed_date END
                                                 + make_interval(years => %(years)s))::date
           WHERE m.retention_schedule_id = %(id)s AND NOT m.retention_fixed AND m.status IN ('Closed', 'Archived')
             AND coalesce(m.disposition_status, 'none') NOT IN ('destroyed')""",
        {"id": sid, "years": s["years"], "starts": s["starts_from"]})
    audit.record_in(conn, "records.schedule.save", member_id=actor, object_type="retention_schedule", object_id=sid,
                          detail={"before": {k: current[k] for k in ("name", "years", "starts_from", "action", "matter_types", "is_default", "active")} if current else None,
                                  "after": s})
    conn.commit()
    return _one(conn, "SELECT * FROM retention_schedules WHERE schedule_id = %s", (sid,))


def delete_schedule(conn, actor: str | None, schedule_id: str) -> None:
    _manager(conn, actor)
    row = _one(conn, "SELECT is_default, (SELECT count(*) FROM matters WHERE retention_schedule_id = %s) AS n FROM retention_schedules WHERE schedule_id = %s",
               (schedule_id, schedule_id))
    if row is None:
        raise RecordsError(404, "Schedule not found")
    if row["is_default"]:
        raise RecordsError(409, "The default schedule cannot be deleted")
    if row["n"]:
        raise RecordsError(409, f"{row['n']} matters are kept under this schedule; retire it instead")
    conn.execute("DELETE FROM retention_schedules WHERE schedule_id = %s", (schedule_id,))
    audit.record_in(conn, "records.schedule.delete", member_id=actor, object_type="retention_schedule", object_id=schedule_id)
    conn.commit()


def schedule_for(conn, matter_type: str | None) -> dict | None:
    """The schedule a matter of this type is kept under: one that names the type, else the default."""
    rows = _rows(conn, "SELECT * FROM retention_schedules WHERE active ORDER BY is_default, lower(name)")
    wanted = (matter_type or "").strip().lower()
    for r in rows:
        if wanted and wanted in [t.lower() for t in r["matter_types"]]:
            return r
    return next((r for r in rows if r["is_default"]), None)


def on_close(conn, matter_id: str) -> None:
    """A matter just closed: put it under its schedule and work out when it falls due. The caller commits."""
    m = _one(conn, "SELECT matter_type, opened_date, closed_date, retention_fixed FROM matters WHERE matter_id = %s", (matter_id,))
    if m is None or m["retention_fixed"]:
        return
    s = schedule_for(conn, m["matter_type"])
    if s is None:
        return
    start = m["opened_date"] if s["starts_from"] == "opened" else m["closed_date"]
    if start is None:
        return
    conn.execute("UPDATE matters SET retention_schedule_id = %s, retention_due = (%s::date + make_interval(years => %s))::date, "
                 "disposition_status = 'none' WHERE matter_id = %s", (s["schedule_id"], start, s["years"], matter_id))


def on_reopen(conn, matter_id: str) -> None:
    """A reopened matter is live again: nothing is due. The caller commits."""
    conn.execute("UPDATE matters SET retention_due = NULL, disposition_status = 'none' WHERE matter_id = %s AND NOT retention_fixed", (matter_id,))
    conn.execute("UPDATE dispositions SET status = 'withdrawn', decided_at = now(), note = 'The matter was reopened' WHERE matter_id = %s AND status = 'proposed'",
                 (matter_id,))


def set_due(conn, actor: str | None, matter_id: str, due: str | None, reason: str) -> dict:
    """Set a matter's retention date by hand (a client asked for longer; a statute requires it), or hand it back to its schedule."""
    _manager(conn, actor)
    why = _reason(reason, "the retention date is being changed")
    m = _one(conn, "SELECT status, retention_due FROM matters WHERE matter_id = %s", (matter_id,))
    if m is None:
        raise RecordsError(404, "Matter not found")
    if due is None:
        conn.execute("UPDATE matters SET retention_fixed = false WHERE matter_id = %s", (matter_id,))
        if m["status"] in ("Closed", "Archived"):
            on_close(conn, matter_id)
    else:
        try:
            when = date.fromisoformat(due)
        except ValueError as exc:
            raise RecordsError(422, "Dates are written YYYY-MM-DD") from exc
        conn.execute("UPDATE matters SET retention_due = %s, retention_fixed = true WHERE matter_id = %s", (when, matter_id))
    audit.record_in(conn, "records.retention.set", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                          detail={"from": str(m["retention_due"]) if m["retention_due"] else None, "to": due, "reason": why})
    conn.commit()
    return matter_record(conn, actor, matter_id)


# ── legal holds ──────────────────────────────────────────────────────────────

def held(conn, matter_id: str | None) -> list[dict]:
    """The active legal holds on a matter (empty = it is not on hold)."""
    if not matter_id:
        return []
    return _rows(conn, """SELECT h.hold_id, h.name, h.reason, h.created_at FROM legal_holds h JOIN legal_hold_matters hm USING (hold_id)
                          WHERE hm.matter_id = %s AND h.released_at IS NULL ORDER BY h.created_at""", (matter_id,))


def require_not_held(conn, matter_id: str | None, doing: str) -> None:
    holds = held(conn, matter_id)
    if holds:
        names = ", ".join(f"“{h['name']}”" for h in holds)
        raise RecordsError(409, f"This matter is under a legal hold ({names}), so {doing} is not possible until the hold is released.",
                           {"reason": "legal_hold", "holds": [h["hold_id"] for h in holds]})


def document_held(conn, document_id: str) -> bool:
    row = _one(conn, "SELECT matter_id FROM documents WHERE document_id = %s", (document_id,))
    return bool(row and held(conn, row["matter_id"]))


def holds(conn, actor: str | None, include_released: bool = False) -> list[dict]:
    _manager(conn, actor)
    rows = _rows(conn, f"""
        SELECT h.*, cb.name AS created_by_name, rb.name AS released_by_name,
               (SELECT count(*) FROM legal_hold_matters hm WHERE hm.hold_id = h.hold_id) AS matters
        FROM legal_holds h LEFT JOIN members cb ON cb.member_id = h.created_by LEFT JOIN members rb ON rb.member_id = h.released_by
        {'' if include_released else 'WHERE h.released_at IS NULL'} ORDER BY h.released_at NULLS FIRST, h.created_at DESC""")
    return rows


def hold_detail(conn, actor: str | None, hold_id: str) -> dict:
    _manager(conn, actor)
    row = _one(conn, "SELECT * FROM legal_holds WHERE hold_id = %s", (hold_id,))
    if row is None:
        raise RecordsError(404, "Hold not found")
    row["items"] = _rows(conn, """SELECT m.matter_id, m.matter_number, m.title, m.client_name, m.status, hm.added_at
                                  FROM legal_hold_matters hm JOIN matters m USING (matter_id) WHERE hm.hold_id = %s ORDER BY m.matter_number""", (hold_id,))
    return row


def create_hold(conn, actor: str | None, name: str, reason: str, matter_ids: list[str]) -> dict:
    _manager(conn, actor)
    name = " ".join((name or "").split())
    if not 2 <= len(name) <= 160:
        raise RecordsError(422, "Give the hold a name of 2 to 160 characters")
    why = _reason(reason, "these matters are being held")
    hid = "HLD-" + uuid.uuid4().hex[:10].upper()
    conn.execute("INSERT INTO legal_holds (hold_id, name, reason, created_by) VALUES (%s, %s, %s, %s)", (hid, name, why, actor))
    audit.record_in(conn, "records.hold.create", member_id=actor, object_type="legal_hold", object_id=hid, detail={"name": name, "reason": why})
    conn.commit()
    if matter_ids:
        add_to_hold(conn, actor, hid, matter_ids)
    return hold_detail(conn, actor, hid)


def add_to_hold(conn, actor: str | None, hold_id: str, matter_ids: list[str]) -> dict:
    _manager(conn, actor)
    hold = _one(conn, "SELECT released_at FROM legal_holds WHERE hold_id = %s", (hold_id,))
    if hold is None:
        raise RecordsError(404, "Hold not found")
    if hold["released_at"] is not None:
        raise RecordsError(409, "This hold was released; start a new one")
    ids = list(dict.fromkeys(m for m in matter_ids if m))
    known = {r["matter_id"] for r in _rows(conn, "SELECT matter_id FROM matters WHERE matter_id = ANY(%s)", (ids,))}
    missing = [m for m in ids if m not in known]
    if missing:
        raise RecordsError(404, f"Unknown matters: {', '.join(missing[:5])}")
    for mid in ids:
        conn.execute("INSERT INTO legal_hold_matters (hold_id, matter_id, added_by) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (hold_id, mid, actor))
        # A disposal waiting for approval stops the moment the matter is held.
        conn.execute("UPDATE dispositions SET status = 'withdrawn', decided_at = now(), note = 'The matter was put under a legal hold' "
                     "WHERE matter_id = %s AND status = 'proposed'", (mid,))
        conn.execute("UPDATE matters SET disposition_status = 'none' WHERE matter_id = %s AND disposition_status = 'proposed'", (mid,))
    for mid in ids:
        audit.record_in(conn, "records.hold.add", member_id=actor, object_type="matter", object_id=mid, matter_id=mid,
                        detail={"hold_id": hold_id})
    conn.commit()
    return hold_detail(conn, actor, hold_id)


def remove_from_hold(conn, actor: str | None, hold_id: str, matter_id: str, reason: str) -> dict:
    _manager(conn, actor)
    why = _reason(reason, "this matter is leaving the hold")
    gone = conn.execute("DELETE FROM legal_hold_matters WHERE hold_id = %s AND matter_id = %s RETURNING matter_id", (hold_id, matter_id)).fetchone()
    if gone is None:
        raise RecordsError(404, "That matter is not under this hold")
    audit.record_in(conn, "records.hold.remove", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                          detail={"hold_id": hold_id, "reason": why})
    conn.commit()
    return hold_detail(conn, actor, hold_id)


def release_hold(conn, actor: str | None, hold_id: str, reason: str) -> dict:
    """End a hold. Its matters go back to their retention schedules; the hold stays on the record as released."""
    _manager(conn, actor)
    why = _reason(reason, "the hold is being released")
    hold = _one(conn, "SELECT released_at FROM legal_holds WHERE hold_id = %s FOR UPDATE", (hold_id,))
    if hold is None:
        raise RecordsError(404, "Hold not found")
    if hold["released_at"] is not None:
        raise RecordsError(409, "This hold was already released")
    conn.execute("UPDATE legal_holds SET released_at = now(), released_by = %s, release_reason = %s WHERE hold_id = %s", (actor, why, hold_id))
    audit.record_in(conn, "records.hold.release", member_id=actor, object_type="legal_hold", object_id=hold_id, detail={"reason": why})
    conn.commit()
    return hold_detail(conn, actor, hold_id)


# ── declaring a document a record ────────────────────────────────────────────

def is_record(conn, document_id: str) -> bool:
    row = _one(conn, "SELECT record_at FROM documents WHERE document_id = %s", (document_id,))
    return bool(row and row["record_at"])


def declare(conn, actor: str | None, document_id: str, reason: str = "") -> dict:
    """Keep this document exactly as it is from now on: no new versions, no trash. For anyone who can edit it."""
    info = access.document_access(conn, actor, document_id)
    if info["level"] == "none":
        raise RecordsError(404, "Document not found or access denied")
    if info["level"] not in ("edit", "manage"):
        raise RecordsError(403, "You can read this document but not declare it a record")
    doc = _one(conn, "SELECT record_at, matter_id FROM documents WHERE document_id = %s", (document_id,))
    if doc["record_at"]:
        raise RecordsError(409, "This document is already a record")
    if _one(conn, "SELECT 1 AS ok FROM document_checkouts WHERE document_id = %s", (document_id,)):
        raise RecordsError(409, "This document is checked out; check it in before declaring it a record")
    why = (reason or "").strip()[:500]
    conn.execute("UPDATE documents SET record_at = now(), record_by = %s, record_reason = %s WHERE document_id = %s", (actor, why, document_id))
    conn.execute("INSERT INTO document_events (document_id, member_id, action, detail) VALUES (%s, %s, 'record.declare', %s::jsonb)",
                 (document_id, actor, json.dumps({"reason": why})))
    audit.record_in(conn, "records.declare", member_id=actor, object_type="document", object_id=document_id, matter_id=doc["matter_id"], detail={"reason": why})
    conn.commit()
    return document_record(conn, actor, document_id)


def undeclare(conn, actor: str | None, document_id: str, reason: str) -> dict:
    """Records management only, with a reason: the document can be changed again."""
    _manager(conn, actor)
    why = _reason(reason, "this document is no longer a record")
    doc = _one(conn, "SELECT record_at, matter_id FROM documents WHERE document_id = %s", (document_id,))
    if doc is None:
        raise RecordsError(404, "Document not found or access denied")
    if not doc["record_at"]:
        raise RecordsError(409, "This document is not a record")
    conn.execute("UPDATE documents SET record_at = NULL, record_by = NULL, record_reason = NULL WHERE document_id = %s", (document_id,))
    conn.execute("INSERT INTO document_events (document_id, member_id, action, detail) VALUES (%s, %s, 'record.undeclare', %s::jsonb)",
                 (document_id, actor, json.dumps({"reason": why})))
    audit.record_in(conn, "records.undeclare", member_id=actor, object_type="document", object_id=document_id, matter_id=doc["matter_id"], detail={"reason": why})
    conn.commit()
    return document_record(conn, actor, document_id)


def document_record(conn, actor: str | None, document_id: str) -> dict:
    """What a document's page needs: is it a record, is its matter held, and what this person may do about it."""
    row = _one(conn, """SELECT d.record_at, d.record_by, rb.name AS record_by_name, d.record_reason, d.matter_id
                        FROM documents d LEFT JOIN members rb ON rb.member_id = d.record_by WHERE d.document_id = %s""", (document_id,))
    if row is None:
        raise RecordsError(404, "Document not found or access denied")
    level = access.document_access(conn, actor, document_id)["level"]
    holds_on = held(conn, row["matter_id"])
    return {"is_record": bool(row["record_at"]), "record_at": row["record_at"], "record_by_name": row["record_by_name"], "record_reason": row["record_reason"],
            "on_hold": bool(holds_on), "holds": [h["name"] for h in holds_on],
            "can_declare": not row["record_at"] and level in ("edit", "manage"),
            "can_undeclare": bool(row["record_at"]) and access.has_permission(conn, actor, PERMISSION)}


# ── a matter's record, and what is due ───────────────────────────────────────

def matter_record(conn, actor: str | None, matter_id: str) -> dict:
    """Retention and holds for one matter (anyone who can read the matter sees this; changing it is records management)."""
    if access.matter_level(conn, actor, matter_id, frozen_ok=True) == "none" and not access.has_permission(conn, actor, PERMISSION):
        raise RecordsError(404, "Matter not found or access denied")
    m = _one(conn, """SELECT m.matter_id, m.status, m.closed_date, m.retention_due, m.retention_fixed, m.disposition_status,
                             s.schedule_id, s.name AS schedule_name, s.years, s.action
                      FROM matters m LEFT JOIN retention_schedules s ON s.schedule_id = m.retention_schedule_id WHERE m.matter_id = %s""", (matter_id,))
    if m is None:
        raise RecordsError(404, "Matter not found or access denied")
    holds_on = held(conn, matter_id)
    pending = _one(conn, """SELECT d.disposition_id, d.action, d.proposed_by, pb.name AS proposed_by_name, d.proposed_at, d.note
                            FROM dispositions d LEFT JOIN members pb ON pb.member_id = d.proposed_by
                            WHERE d.matter_id = %s AND d.status = 'proposed'""", (matter_id,))
    return {**m, "on_hold": bool(holds_on), "holds": holds_on, "pending_disposition": pending,
            "is_due": bool(m["retention_due"] and m["retention_due"] <= clock.today() and not holds_on and m["disposition_status"] != "destroyed"),
            "can_manage": access.has_permission(conn, actor, PERMISSION)}


def due(conn, actor: str | None, within_days: int = 0) -> list[dict]:
    """Closed matters whose retention date has come (or comes within ``within_days``), not on hold, not yet dealt with."""
    _manager(conn, actor)
    return _rows(conn, """
        SELECT m.matter_id, m.matter_number, m.title, m.client_name, m.status, m.closed_date, m.retention_due, m.disposition_status,
               s.name AS schedule_name, s.action,
               (SELECT count(*) FROM documents d WHERE d.matter_id = m.matter_id) AS documents,
               (SELECT d.disposition_id FROM dispositions d WHERE d.matter_id = m.matter_id AND d.status = 'proposed') AS pending_disposition_id
        FROM matters m LEFT JOIN retention_schedules s ON s.schedule_id = m.retention_schedule_id
        WHERE m.status IN ('Closed', 'Archived') AND m.retention_due IS NOT NULL AND m.retention_due <= current_date + %s
          AND coalesce(m.disposition_status, 'none') NOT IN ('destroyed', 'kept')
          AND NOT EXISTS (SELECT 1 FROM legal_hold_matters hm JOIN legal_holds h USING (hold_id) WHERE hm.matter_id = m.matter_id AND h.released_at IS NULL)
        ORDER BY m.retention_due, m.matter_number LIMIT 1000""", (max(0, int(within_days)),))


# ── disposal ─────────────────────────────────────────────────────────────────

def propose(conn, actor: str | None, matter_id: str, action: str, note: str = "") -> dict:
    """Propose what happens to a matter whose time has come: destroy its documents, or keep it for a further review."""
    _manager(conn, actor)
    if action not in ("destroy", "keep"):
        raise RecordsError(422, "action must be destroy or keep")
    m = _one(conn, "SELECT status, retention_due, disposition_status FROM matters WHERE matter_id = %s FOR UPDATE", (matter_id,))
    if m is None:
        raise RecordsError(404, "Matter not found")
    if m["status"] not in ("Closed", "Archived"):
        raise RecordsError(409, "Only a closed matter can be disposed of")
    if m["disposition_status"] == "destroyed":
        raise RecordsError(409, "This matter's documents were already destroyed")
    if not m["retention_due"] or m["retention_due"] > clock.today():
        raise RecordsError(409, "This matter's retention period has not ended" + (f" (it ends on {m['retention_due']})" if m["retention_due"] else ""))
    require_not_held(conn, matter_id, "disposal")
    if _one(conn, "SELECT 1 AS ok FROM dispositions WHERE matter_id = %s AND status = 'proposed'", (matter_id,)):
        raise RecordsError(409, "A disposal is already waiting for approval on this matter")
    did = "DSP-" + uuid.uuid4().hex[:10].upper()
    conn.execute("INSERT INTO dispositions (disposition_id, matter_id, action, proposed_by, note) VALUES (%s, %s, %s, %s, %s)",
                 (did, matter_id, action, actor, (note or "").strip()[:1000]))
    conn.execute("UPDATE matters SET disposition_status = 'proposed' WHERE matter_id = %s", (matter_id,))
    audit.record_in(conn, "records.disposition.propose", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                          detail={"disposition_id": did, "action": action})
    conn.commit()
    return disposition(conn, actor, did)


def disposition(conn, actor: str | None, disposition_id: str) -> dict:
    _manager(conn, actor)
    row = _one(conn, """SELECT d.*, pb.name AS proposed_by_name, db.name AS decided_by_name, m.matter_number, m.title AS matter_title
                        FROM dispositions d JOIN matters m USING (matter_id) LEFT JOIN members pb ON pb.member_id = d.proposed_by
                        LEFT JOIN members db ON db.member_id = d.decided_by WHERE d.disposition_id = %s""", (disposition_id,))
    if row is None:
        raise RecordsError(404, "Disposal not found")
    row["can_decide"] = row["status"] == "proposed" and actor is not None and actor != row["proposed_by"]
    return row


def dispositions(conn, actor: str | None, status: str = "proposed") -> list[dict]:
    _manager(conn, actor)
    ids = [r["disposition_id"] for r in _rows(conn, "SELECT disposition_id FROM dispositions WHERE status = %s ORDER BY proposed_at DESC LIMIT 300", (status,))]
    return [disposition(conn, actor, i) for i in ids]


def decide(conn, actor: str | None, disposition_id: str, approve: bool, note: str = "", extend_years: int | None = None) -> dict:
    """The second person decides. Approving a destruction destroys the matter's documents for good and writes the
    certificate; approving "keep" (or refusing a destruction) sets the next review date."""
    _manager(conn, actor)
    row = _one(conn, "SELECT * FROM dispositions WHERE disposition_id = %s FOR UPDATE", (disposition_id,))
    if row is None:
        raise RecordsError(404, "Disposal not found")
    if row["status"] != "proposed":
        raise RecordsError(409, "This disposal was already decided")
    if actor is None or actor == row["proposed_by"]:
        raise RecordsError(403, "The person who proposed a disposal cannot also approve it: a second person must decide")
    matter_id = row["matter_id"]
    require_not_held(conn, matter_id, "disposal")
    certificate = None
    if approve and row["action"] == "destroy":
        certificate = _destroy(conn, actor, matter_id, row)
        conn.execute("UPDATE matters SET disposition_status = 'destroyed' WHERE matter_id = %s", (matter_id,))
    else:
        years = extend_years if isinstance(extend_years, int) and 1 <= extend_years <= 50 else 1
        conn.execute("UPDATE matters SET disposition_status = 'none', retention_fixed = true, "
                     "retention_due = (current_date + make_interval(years => %s))::date WHERE matter_id = %s", (years, matter_id))
    conn.execute("UPDATE dispositions SET status = %s, decided_by = %s, decided_at = now(), decision_note = %s, certificate = %s::jsonb WHERE disposition_id = %s",
                 ("approved" if approve else "refused", actor, (note or "").strip()[:1000], json.dumps(certificate, default=str) if certificate else None, disposition_id))
    audit.record_in(conn, "records.disposition.approve" if approve else "records.disposition.refuse", member_id=actor, object_type="matter", object_id=matter_id,
                          matter_id=matter_id, detail={"disposition_id": disposition_id, "action": row["action"], "proposed_by": row["proposed_by"],
                                                       "documents": certificate["documents"] if certificate else None,
                                                       "certificate_sha256": certificate["sha256"] if certificate else None})
    conn.commit()
    return disposition(conn, actor, disposition_id)


def _destroy(conn, actor: str, matter_id: str, row: dict) -> dict:
    """Remove every document of the matter for good. Returns the certificate: what was destroyed, and a fingerprint of the list."""
    from app.ingest.purge import purge_documents

    docs = _rows(conn, """SELECT d.document_id, d.doc_number, d.title, d.document_type, d.doc_date, d.content_sha256,
                                 (SELECT count(*) FROM document_versions v WHERE v.document_id = d.document_id) AS versions
                          FROM documents d WHERE d.matter_id = %s ORDER BY d.doc_number NULLS LAST, d.document_id""", (matter_id,))
    listing = [{"number": d["doc_number"], "title": d["title"], "class": d["document_type"], "date": str(d["doc_date"]) if d["doc_date"] else None,
                "versions": d["versions"], "sha256": d["content_sha256"]} for d in docs]
    matter = _one(conn, "SELECT matter_number, title, client_name, closed_date, retention_due FROM matters WHERE matter_id = %s", (matter_id,))
    certificate = {
        "matter": {**{k: (str(v) if v is not None else None) for k, v in matter.items()}, "matter_id": matter_id},
        "documents": len(docs), "versions": sum(d["versions"] for d in docs), "items": listing,
        "proposed_by": row["proposed_by"], "approved_by": actor, "destroyed_on": clock.today().isoformat(),
        "sha256": hashlib.sha256(json.dumps(listing, sort_keys=True, default=str).encode()).hexdigest(),
    }
    if docs:
        ids = [d["document_id"] for d in docs]
        conn.execute("DELETE FROM document_checkouts WHERE document_id = ANY(%s)", (ids,))
        purge_documents(conn, ids)
    conn.execute("DELETE FROM source_file_permissions WHERE source_file_id IN (SELECT source_file_id FROM source_files WHERE matter_id = %s)", (matter_id,))
    conn.execute("DELETE FROM source_files WHERE matter_id = %s", (matter_id,))
    conn.execute("DELETE FROM upload_batches WHERE matter_id = %s", (matter_id,))
    return certificate


# ── client-file export ───────────────────────────────────────────────────────

def export_matter(conn, actor: str | None, matter_id: str, all_versions: bool = False) -> tuple[bytes, str]:
    """The matter's whole file as one zip: every document the person may read (its current version, as filed,
    under its folder), and an index. For those who manage the matter, and records management.

    ``all_versions`` (plan 38) is for hand-over and disputes: every earlier version too (under ``versions/``), the
    audit trail of the matter and its documents (``audit.csv``, with the chain hashes), and a signed
    ``MANIFEST.json`` naming every version with the hash of the exported bytes beside the hashes recorded when the
    version was made. A deleted version is listed with its reason and original hashes; its content is gone."""
    from app.api.acl import ACL_CLAUSE, doc_acl
    from app.storage.object_store import get_object_store

    level = access.matter_level(conn, actor, matter_id, frozen_ok=True)
    if level != "manage" and not access.has_permission(conn, actor, PERMISSION):
        raise RecordsError(404 if level == "none" else 403, "Matter not found or access denied" if level == "none"
                           else "Exporting the whole file is for those who manage the matter, and records management")
    matter = _one(conn, "SELECT matter_number, matter_code, title, client_name FROM matters WHERE matter_id = %s", (matter_id,))
    if matter is None:
        raise RecordsError(404, "Matter not found or access denied")
    # Records management exports the file as custodian even without a place on the matter; everyone else gets what they can read.
    readable = "TRUE" if access.has_permission(conn, actor, PERMISSION) else f"({ACL_CLAUSE} AND {doc_acl('d')})"
    docs = _rows(conn, f"""
        SELECT d.document_id, d.doc_number, d.title, d.document_type, d.status, d.doc_date, d.author_name, coalesce(d.folder_path, '') AS folder_path,
               v.version_number, v.storage_uri, d.source_uri, d.body, d.record_at IS NOT NULL AS is_record,
               d.current_version_id, v.file_sha256, v.content_sha256, v.created_at AS version_created_at,
               v.author_name AS version_author
        FROM documents d LEFT JOIN permissions p ON p.matter_id = d.matter_id
        LEFT JOIN document_versions v ON v.version_id = d.current_version_id
        WHERE d.matter_id = %(m)s AND d.archived_at IS NULL AND {readable}
        ORDER BY d.folder_path, d.doc_number NULLS LAST""", {"m": matter_id, "member_id": actor})
    store = get_object_store()
    out = io.BytesIO()
    index = io.StringIO()
    w = csv_safe.writer(index)
    w.writerow(["Number", "Version", "Name", "Class", "Status", "Date", "Author", "Folder", "File in this export", "Record"])
    used: set[str] = set()
    total = 0
    manifest: list[dict[str, Any]] = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for d in docs:
            uri = d["storage_uri"] or d["source_uri"]
            data = None
            if uri:
                try:
                    data = store.get(uri)
                except Exception:  # noqa: BLE001 - a missing file is noted in the index, not a failed export
                    data = None
            from_file = data is not None
            name = _safe(d["title"] or d["document_id"])
            if data is None:
                data, name = (d["body"] or "").encode(), name + ("" if name.lower().endswith(".txt") else ".txt")
            total += len(data)
            if total > EXPORT_MAX_BYTES:
                raise RecordsError(413, "This file is too large to export in one piece; ask an administrator for a staged export")
            folder = "/".join(_safe(p) for p in d["folder_path"].split("/") if p)
            path = "/".join(p for p in ("documents", folder, f"{d['doc_number'] or d['document_id']} - {name}") if p)
            n = 1
            while path.lower() in used:
                n += 1
                path = "/".join(p for p in ("documents", folder, f"{d['doc_number'] or d['document_id']} ({n}) - {name}") if p)
            used.add(path.lower())
            z.writestr(path, data)
            w.writerow([d["doc_number"] or "", d["version_number"] or 1, d["title"], d["document_type"], d["status"] or "",
                        d["doc_date"] or "", d["author_name"] or "", d["folder_path"], path, "yes" if d["is_record"] else ""])
            if all_versions and d["current_version_id"]:
                manifest.append(_manifest_entry(d, {"version_id": d["current_version_id"], "version_number": d["version_number"],
                                                    "file_sha256": d["file_sha256"], "content_sha256": d["content_sha256"],
                                                    "created_at": d["version_created_at"], "author_name": d["version_author"]},
                                                path, data, current=True, from_file=from_file))
        if all_versions:
            total = _export_earlier_versions(conn, z, store, docs, manifest, total)
            z.writestr("audit.csv", _audit_extract(conn, matter_id, [d["document_id"] for d in docs]))
            from app.audit.events import verify_chain
            from app.audit.manifest_signer import get_manifest_signer

            signed = get_manifest_signer().sign({
                "title": f"Client file {matter['matter_number'] or matter['matter_code']}: every version",
                "matter_id": matter_id, "exported_by": actor, "exported_on": clock.today().isoformat(),
                "audit_chain": verify_chain(conn), "versions": manifest})
            z.writestr("MANIFEST.json", json.dumps(signed, indent=2))
        z.writestr("index.csv", index.getvalue())
        z.writestr("README.txt", f"Client file export\nMatter: {matter['matter_number'] or matter['matter_code']} {matter['title']}\n"
                                 f"Client: {matter['client_name'] or ''}\nDocuments: {len(docs)}\nExported on: {clock.today().isoformat()}\n"
                                 "index.csv lists every document with its number, class, date and where it is in this export.\n")
    audit.record("records.export", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"documents": len(docs), "bytes": total, "all_versions": all_versions,
                         "versions": len(manifest) if all_versions else None})
    label = _safe(str(matter["matter_number"] or matter["matter_code"] or matter_id))
    suffix = "-all-versions" if all_versions else ""
    return out.getvalue(), f"client-file-{label}{suffix}-{clock.today().isoformat()}.zip"


def _manifest_entry(d: dict, v: dict, path: str | None, data: bytes | None, *, current: bool, from_file: bool,
                    deleted: dict | None = None) -> dict[str, Any]:
    """One version in MANIFEST.json: what was exported and whether it is still the file recorded at the time."""
    exported = hashlib.sha256(data).hexdigest() if data is not None else None
    recorded = v.get("file_sha256")
    return {
        "document_id": d["document_id"], "number": d["doc_number"], "title": d["title"],
        "version_id": v["version_id"], "version_number": v["version_number"], "current": current,
        "created_at": v["created_at"].isoformat() if v.get("created_at") else None, "author": v.get("author_name"),
        "path": path, "exported_sha256": exported,
        "recorded_file_sha256": recorded, "recorded_text_sha256": v.get("content_sha256"),
        # True: the bytes are the ones hashed when the version was made. None: no file hash was recorded then
        # (an older version), or only the text could be exported.
        "matches_record": (exported == recorded) if (recorded and from_file and exported) else None,
        "exported_as": "file" if from_file else ("text" if data is not None else None),
        **({"deleted": True, **deleted} if deleted else {}),
    }


def _export_earlier_versions(conn, z, store, docs: list[dict], manifest: list[dict], total: int) -> int:
    """Every non-current version of ``docs`` into ``versions/``; deleted ones only in the manifest. Returns bytes so far."""
    by_id = {d["document_id"]: d for d in docs}
    rows = _rows(conn, """
        SELECT v.version_id, v.document_id, v.version_number, v.storage_uri, v.body, v.file_sha256, v.content_sha256,
               v.created_at, v.author_name, v.deleted_at, v.delete_reason
        FROM document_versions v JOIN documents d ON d.document_id = v.document_id
        WHERE v.document_id = ANY(%s) AND v.version_id IS DISTINCT FROM d.current_version_id
        ORDER BY v.document_id, v.version_number""", (list(by_id),))
    for v in rows:
        d = by_id[v["document_id"]]
        if v["deleted_at"] is not None:
            manifest.append(_manifest_entry(d, v, None, None, current=False, from_file=False,
                                            deleted={"deleted_at": v["deleted_at"].isoformat(), "reason": v["delete_reason"]}))
            continue
        data, from_file = None, False
        if v["storage_uri"]:
            try:
                data, from_file = store.get(v["storage_uri"]), True
            except Exception:  # noqa: BLE001 - noted in the manifest as text only
                data = None
        name = _safe(d["title"] or d["document_id"])
        if data is None:
            data, name = (v["body"] or "").encode(), name + ("" if name.lower().endswith(".txt") else ".txt")
        total += len(data)
        if total > EXPORT_MAX_BYTES:
            raise RecordsError(413, "Every version of this file is too large to export in one piece; ask an administrator for a staged export")
        path = f"versions/{_safe(str(d['doc_number'] or d['document_id']))}/v{v['version_number']:03d} - {name}"
        z.writestr(path, data)
        manifest.append(_manifest_entry(d, v, path, data, current=False, from_file=from_file))
    return total


def _audit_extract(conn, matter_id: str, document_ids: list[str]) -> str:
    """The audit trail of the matter and its documents as CSV, with each event's chain hashes for checking."""
    rows = _rows(conn, """
        SELECT seq, occurred_at, member_id, action, outcome, object_type, object_id, matter_id, detail, prev_hash, hash
        FROM audit_events WHERE matter_id = %s OR (object_type = 'document' AND object_id = ANY(%s)) ORDER BY seq""",
        (matter_id, document_ids))
    buf = io.StringIO()
    w = csv_safe.writer(buf)
    w.writerow(["seq", "occurred_at", "member_id", "action", "outcome", "object_type", "object_id", "matter_id", "detail",
                "prev_hash", "hash"])
    for r in rows:
        w.writerow([r["seq"], r["occurred_at"].isoformat() if r["occurred_at"] else "", r["member_id"] or "", r["action"],
                    r["outcome"], r["object_type"] or "", r["object_id"] or "", r["matter_id"] or "",
                    json.dumps(r["detail"], default=str), r["prev_hash"] or "", r["hash"]])
    return buf.getvalue()


def _safe(name: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in " ._()-" else "_" for c in name).strip(" .")
    return cleaned[:150] or "untitled"


# ── a zip of a matter's or a folder's documents ──────────────────────────────

def zip_documents(conn, actor: str | None, matter_id: str, folder: str | None = None, document_ids: list[str] | None = None) -> tuple[bytes, str]:
    """The current version of every document the person may download: a whole matter, one folder with its
    sub-folders, or a chosen few. Unlike the client-file export this is for anyone who can read the matter, and it
    holds only what that person could download one by one (a view-only matter gives its readers nothing)."""
    from app.access import bulk
    from app.api.acl import ACL_CLAUSE, doc_acl
    from app.storage.object_store import get_object_store

    if access.matter_level(conn, actor, matter_id, frozen_ok=True) == "none":
        raise RecordsError(404, "Matter not found or access denied")
    params: dict[str, Any] = {"m": matter_id, "member_id": actor}
    where = ["d.matter_id = %(m)s", "d.home_kind = 'matter'", "d.archived_at IS NULL", ACL_CLAUSE, doc_acl("d")]
    path = "/".join(p for p in (folder or "").replace("\\", "/").split("/") if p)
    if path:
        params["folder"], params["under"] = path, path + "/%"
        where.append("(d.folder_path = %(folder)s OR d.folder_path LIKE %(under)s)")
    if document_ids:
        params["ids"] = [d.upper() for d in document_ids][:500]
        where.append("d.document_id = ANY(%(ids)s)")
    docs = _rows(conn, f"""
        SELECT d.document_id, d.doc_number, d.title, coalesce(d.folder_path, '') AS folder_path, v.storage_uri, d.source_uri, d.body
        FROM documents d LEFT JOIN permissions p ON p.matter_id = d.matter_id LEFT JOIN document_versions v ON v.version_id = d.current_version_id
        WHERE {' AND '.join(where)} ORDER BY d.folder_path, d.doc_number NULLS LAST LIMIT 5000""", params)
    docs = [d for d in docs if bulk.may_download(conn, actor, d["document_id"])]
    if not docs:
        raise RecordsError(404, "There is nothing here that you can download")
    store = get_object_store()
    out, used, total = io.BytesIO(), set(), 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for d in docs:
            uri = d["storage_uri"] or d["source_uri"]
            data = None
            if uri:
                try:
                    data = store.get(uri)
                except Exception:  # noqa: BLE001
                    data = None
            name = _safe(d["title"] or d["document_id"])
            if data is None:
                data, name = (d["body"] or "").encode(), name + ("" if name.lower().endswith(".txt") else ".txt")
            total += len(data)
            if total > EXPORT_MAX_BYTES:
                raise RecordsError(413, "That is too much to download in one piece; choose a folder or fewer documents")
            rel = d["folder_path"][len(path):].strip("/") if path else d["folder_path"]
            where_in = "/".join(p for p in ("/".join(_safe(x) for x in rel.split("/") if x), name) if p)
            n = 1
            while where_in.lower() in used:
                n += 1
                stem, dot, ext = name.rpartition(".")
                where_in = "/".join(p for p in ("/".join(_safe(x) for x in rel.split("/") if x), f"{stem or name} ({n}){dot}{ext if stem else ''}") if p)
            used.add(where_in.lower())
            z.writestr(where_in, data)
    audit.record("document.download.zip", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"documents": len(docs), "folder": path or None, "bytes": total})
    matter = _one(conn, "SELECT coalesce(matter_number, matter_code, matter_id) AS label FROM matters WHERE matter_id = %s", (matter_id,))
    label = _safe(matter["label"]) + (f" - {_safe(path.split('/')[-1])}" if path else "")
    return out.getvalue(), f"{label}.zip"

