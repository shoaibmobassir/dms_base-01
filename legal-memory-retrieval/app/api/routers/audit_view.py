"""Reading the audit trail on screen (plan 21, S16). Mounted at /api/audit beside the export routes.

``/log``: newest first, with people's names and matter numbers, filtered by date, person, matter, kind of
action and outcome; the same as a spreadsheet. ``/usage``: who did how much between two dates.
For holders of ``audit.read``. Looking at the trail is itself recorded.
"""
from __future__ import annotations

import io
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response

from app import access, csv_safe
from app.audit import events as audit
from app.auth.deps import resolve_member
from app.db.connection import connect

router = APIRouter(tags=["audit"])

# What an action is, in words (the stored key stays in the spreadsheet for exact filtering).
AREAS = {
    "document": "Documents", "matter": "Matters", "access": "Access and walls", "records": "Records", "share": "Sharing outside",
    "email": "Email", "admin": "Administration", "audit": "Audit", "person": "People", "client": "Clients", "import": "Imports",
    "auth": "Sign-in", "conflict": "Conflicts", "settings": "Settings",
}


def _reader(conn, member_id: str | None) -> None:
    if not access.has_permission(conn, member_id, "audit.read"):
        raise HTTPException(status_code=403, detail="Reading the audit trail needs the audit.read permission")


def _day(value: str | None, what: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{what}: dates are written YYYY-MM-DD") from exc


def _where(conn, since: date | None, until: date | None, member: str | None, matter: str | None, area: str | None,
           outcome: str | None, q: str | None) -> tuple[str, dict]:
    wheres, params = ["TRUE"], {}
    if since:
        wheres.append("e.occurred_at >= %(since)s")
        params["since"] = since
    if until:
        wheres.append("e.occurred_at < %(until)s::date + 1")
        params["until"] = until
    if member:
        wheres.append("e.member_id = %(member)s")
        params["member"] = member
    if matter:
        row = conn.execute("SELECT matter_id FROM matters WHERE matter_id = %(m)s OR upper(matter_number) = upper(%(m)s) OR upper(matter_code) = upper(%(m)s)",
                           {"m": matter.strip()}).fetchone()
        wheres.append("(e.matter_id = %(matter)s OR (e.object_type = 'matter' AND e.object_id = %(matter)s))")
        params["matter"] = row["matter_id"] if row else matter.strip()
    if area:
        wheres.append("e.action LIKE %(area)s")
        params["area"] = area.rstrip(".") + ".%"
    if outcome:
        wheres.append("e.outcome = %(outcome)s")
        params["outcome"] = outcome
    if q and q.strip():
        wheres.append("(e.action ILIKE %(q)s OR e.object_id ILIKE %(q)s OR e.detail::text ILIKE %(q)s)")
        params["q"] = f"%{q.strip()}%"
    return " AND ".join(wheres), params


@router.get("/log")
def audit_log(
    since: str | None = Query(default=None, description="YYYY-MM-DD"),
    until: str | None = Query(default=None, description="YYYY-MM-DD, inclusive"),
    member: str | None = Query(default=None, description="who did it (member id)"),
    matter: str | None = Query(default=None, description="a matter id, number or reference"),
    area: str | None = Query(default=None, description="the first part of the action: document, matter, access, records, share…"),
    outcome: Literal["success", "denied", "failure"] | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200, description="words in the action, the object or the detail"),
    before_seq: int | None = Query(default=None, ge=1, description="page backwards from this sequence number"),
    limit: int = Query(default=100, ge=1, le=5000),
    format: Literal["json", "csv"] = Query(default="json"),
    member_id: str | None = Depends(resolve_member),
):
    """The audit trail, newest first, with names instead of ids."""
    with connect() as conn:
        _reader(conn, member_id)
        where, params = _where(conn, _day(since, "since"), _day(until, "until"), member, matter, area, outcome, q)
        if before_seq:
            where += " AND e.seq < %(before)s"
            params["before"] = before_seq
        params["limit"] = limit
        rows = [dict(r) for r in conn.execute(
            f"""SELECT e.seq, e.occurred_at, e.member_id, mb.name AS member_name, e.action, e.outcome, e.object_type, e.object_id,
                       e.matter_id, m.matter_number, m.title AS matter_title, e.ip, e.detail,
                       CASE WHEN e.object_type = 'document' THEN (SELECT d.title FROM documents d WHERE d.document_id = e.object_id) END AS document_title
                FROM audit_events e LEFT JOIN members mb ON mb.member_id = e.member_id LEFT JOIN matters m ON m.matter_id = e.matter_id
                WHERE {where} ORDER BY e.seq DESC LIMIT %(limit)s""", params).fetchall()]
    if before_seq is None:
        audit.record("audit.view", member_id=member_id, detail={"filters": {k: str(v) for k, v in params.items() if k != "limit"}, "format": format})
    for r in rows:
        r["area"] = AREAS.get(r["action"].split(".", 1)[0], r["action"].split(".", 1)[0].title())
    if format == "csv":
        out = io.StringIO()
        w = csv_safe.writer(out)
        w.writerow(["Sequence", "When", "Who", "Action", "Outcome", "On", "Matter", "From", "Detail"])
        for r in rows:
            w.writerow([r["seq"], r["occurred_at"], r["member_name"] or r["member_id"] or "", r["action"], r["outcome"],
                        r["document_title"] or f"{r['object_type'] or ''} {r['object_id'] or ''}".strip(),
                        f"{r['matter_number'] or ''} {r['matter_title'] or ''}".strip(), r["ip"] or "", r["detail"]])
        return Response(content=out.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="audit-trail.csv"'})
    return jsonable_encoder({"service": "audit", "items": rows, "next_before_seq": rows[-1]["seq"] if len(rows) == limit else None,
                             "areas": [{"value": k, "label": v} for k, v in AREAS.items()]})


@router.get("/usage")
def audit_usage(since: str | None = Query(default=None), until: str | None = Query(default=None), member_id: str | None = Depends(resolve_member)) -> dict:
    """Who did how much between two dates: openings, downloads, changes and refusals per person."""
    with connect() as conn:
        _reader(conn, member_id)
        where, params = _where(conn, _day(since, "since"), _day(until, "until"), None, None, None, None, None)
        people = [dict(r) for r in conn.execute(
            f"""SELECT e.member_id, mb.name, mb.role,
                       count(*) AS actions,
                       count(*) FILTER (WHERE e.action = 'document.view' AND e.outcome = 'success') AS views,
                       count(*) FILTER (WHERE e.action = 'document.download' AND e.outcome = 'success') AS downloads,
                       count(*) FILTER (WHERE e.outcome = 'denied') AS denied,
                       count(DISTINCT e.matter_id) AS matters, count(DISTINCT e.occurred_at::date) AS days_active, max(e.occurred_at) AS last_at
                FROM audit_events e LEFT JOIN members mb ON mb.member_id = e.member_id
                WHERE {where} AND e.member_id IS NOT NULL GROUP BY e.member_id, mb.name, mb.role ORDER BY actions DESC LIMIT 500""", params).fetchall()]
        totals = dict(conn.execute(
            f"""SELECT count(*) AS actions, count(*) FILTER (WHERE e.outcome = 'denied') AS denied, count(DISTINCT e.member_id) AS people
                FROM audit_events e WHERE {where}""", params).fetchone())
    audit.record("audit.view", member_id=member_id, detail={"report": "usage", "since": since, "until": until})
    return jsonable_encoder({"service": "audit", "since": since, "until": until, "totals": totals, "people": people})


@router.get("/log/verify")
def audit_log_verify(member_id: str | None = Depends(resolve_member)) -> dict:
    """Recompute the chain that links every entry to the one before it; says whether any entry was altered or removed."""
    with connect() as conn:
        _reader(conn, member_id)
        result = audit.verify_chain(conn)
    audit.record("audit.verify", member_id=member_id, detail=result)
    return {"service": "audit", **result}

