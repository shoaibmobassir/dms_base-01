"""KYC vault, matter readiness checklist and deadline / limitation flags (plan 48, 3.4–3.5)."""
from __future__ import annotations

from datetime import date, timedelta

from app import access
from app.audit import events as audit
from app.firm import FirmError, db_today, emit, guard, new_id, one, settings as firm_settings
from app.ops import common

KYC_KINDS = ("pan", "gst", "incorporation", "signatory", "address", "bank", "beneficial_owner", "other")
KYC_LABEL = {"pan": "PAN", "gst": "GST registration", "incorporation": "Incorporation documents", "signatory": "Authorised signatory",
             "address": "Registered address", "bank": "Bank details", "beneficial_owner": "Beneficial ownership", "other": "Other"}
DEADLINE_KINDS = ("limitation", "hearing", "filing", "notice", "renewal", "deadline")


def _may_kyc(conn, actor: str | None, client_id: str) -> bool:
    if access.has_permission(conn, actor, "clients.create") or common.firm_view(conn, actor):
        return True
    return bool(one(conn, """SELECT 1 AS ok FROM matter_members mm JOIN matters m ON m.matter_id = mm.matter_id
                             WHERE m.client_id = %s AND mm.member_id = %s AND mm.ended_at IS NULL""", (client_id, actor)))


def required_kyc(conn) -> list[str]:
    raw = str(firm_settings.get(conn, "ops.kyc_required") or "")
    return [k.strip() for k in raw.split(",") if k.strip() in KYC_KINDS]


def kyc(conn, actor: str | None, client_id: str) -> dict:
    if one(conn, "SELECT 1 AS ok FROM clients WHERE client_id = %s", (client_id,)) is None:
        raise FirmError(404, "Client not found")
    if not _may_kyc(conn, actor, client_id):
        raise FirmError(403, "KYC is for the people who take on clients, finance, and the client's matter teams")
    items = conn.execute("SELECT * FROM client_kyc_items WHERE client_id = %s ORDER BY kind, created_at", (client_id,)).fetchall()
    have = {i["kind"] for i in items if i["value"] or i["document_id"]}
    today = date.fromisoformat(db_today(conn))
    expired = {i["kind"] for i in items if i["expires_on"] and i["expires_on"] < today}
    req = required_kyc(conn)
    missing = [k for k in req if k not in have or k in expired]
    return {"client_id": client_id, "items": [dict(i, label=KYC_LABEL[i["kind"]]) for i in items],
            "required": [{"kind": k, "label": KYC_LABEL[k], "done": k in have and k not in expired} for k in req],
            "missing": missing, "complete": not missing}


@guard
def set_kyc(conn, actor: str | None, client_id: str, data: dict) -> dict:
    if not _may_kyc(conn, actor, client_id):
        raise FirmError(403, "You cannot change this client's KYC")
    kind = data.get("kind")
    if kind not in KYC_KINDS:
        raise FirmError(422, f"kind: one of {', '.join(KYC_KINDS)}")
    value = str(data.get("value") or "").strip()[:500]
    doc = data.get("document_id") or None
    expires = common.as_date(data["expires_on"], "expires_on") if data.get("expires_on") else None
    verified = bool(data.get("verified"))
    existing = one(conn, "SELECT item_id FROM client_kyc_items WHERE client_id = %s AND kind = %s", (client_id, kind)) if kind != "other" else None
    if existing:
        iid = existing["item_id"]
        conn.execute("""UPDATE client_kyc_items SET value = %s, document_id = %s, expires_on = %s,
                               verified_by = CASE WHEN %s THEN %s END, verified_at = CASE WHEN %s THEN now() END WHERE item_id = %s""",
                     (value, doc, expires, verified, actor, verified, iid))
    else:
        iid = new_id("KYC")
        conn.execute("""INSERT INTO client_kyc_items (item_id, client_id, kind, value, document_id, expires_on, verified_by, verified_at, created_by)
                        VALUES (%s, %s, %s, %s, %s, %s, CASE WHEN %s THEN %s END, CASE WHEN %s THEN now() END, %s)""",
                     (iid, client_id, kind, value, doc, expires, verified, actor, verified, actor))
    emit(conn, "ops.kyc.updated", "client", client_id, actor=actor, payload={"kind": kind})
    conn.commit()
    audit.record("ops.kyc.set", member_id=actor, object_type="client", object_id=client_id, detail={"kind": kind, "verified": verified})
    return kyc(conn, actor, client_id)


def readiness(conn, actor: str | None, matter_id: str) -> dict:
    """The matter-readiness checklist (doc §8.4): conflict, KYC, engagement letter, code, team, billing."""
    m = common.require_matter(conn, matter_id)
    if common.LEVELS.get(common.level(conn, actor, matter_id), 0) < 1 and not common.firm_view(conn, actor):
        raise FirmError(404, "Matter not found or access denied")
    row = one(conn, """SELECT m.conflict_check_id, c.decision AS conflict_decision,
                              (SELECT count(*) FROM matter_members mm WHERE mm.matter_id = m.matter_id AND mm.ended_at IS NULL) AS team
                       FROM matters m LEFT JOIN conflict_checks c ON c.check_id = m.conflict_check_id WHERE m.matter_id = %s""", (matter_id,))
    terms = common.billing_terms(conn, matter_id)
    k = kyc(conn, None, m["client_id"]) if m["client_id"] and _may_kyc(conn, actor, m["client_id"]) else None
    steps = [
        {"key": "conflict", "label": "Conflict cleared", "done": row["conflict_decision"] in ("clear", "waived"),
         "detail": row["conflict_decision"] or ("not required" if not firm_settings.get(conn, "matters.require_conflict_check") else "no check recorded")},
        {"key": "kyc", "label": "KYC complete", "done": bool(k and k["complete"]),
         "detail": "complete" if k and k["complete"] else (("missing: " + ", ".join(KYC_LABEL[x] for x in k["missing"])) if k else "not visible to you")},
        {"key": "engagement", "label": "Engagement letter signed", "done": terms["engagement_status"] == "signed",
         "detail": terms["engagement_status"]},
        {"key": "code", "label": "Matter code generated", "done": bool(m["matter_code"]), "detail": m["matter_code"]},
        {"key": "team", "label": "Team allocated", "done": row["team"] > 1, "detail": f"{row['team']} on the team"},
        {"key": "billing", "label": "Billing activated", "done": not terms.get("is_default") and terms["billing_active"],
         "detail": terms["arrangement"] + ("" if not terms.get("is_default") else " (firm default, not confirmed)")},
    ]
    if row["conflict_decision"] is None and not firm_settings.get(conn, "matters.require_conflict_check"):
        steps[0]["done"] = True
    return {"matter_id": matter_id, "matter_code": m["matter_code"], "status": m["status"], "steps": steps,
            "ready": all(s["done"] for s in steps), "done": sum(1 for s in steps if s["done"]), "total": len(steps)}


# ── deadlines / limitation ──────────────────────────────────────────────────

@guard
def add_deadline(conn, actor: str | None, matter_id: str, data: dict) -> dict:
    """A deadline on a date, or a limitation computed from a trigger date (e.g. an order) plus a period in days."""
    common.require_matter(conn, matter_id)
    if common.LEVELS.get(common.level(conn, actor, matter_id, frozen_ok=False), 0) < 2:
        raise FirmError(403, "Only the matter team can add deadlines")
    kind = data.get("kind") or "deadline"
    if kind not in DEADLINE_KINDS:
        raise FirmError(422, f"kind: one of {', '.join(DEADLINE_KINDS)}")
    label = str(data.get("label") or "").strip()
    if not label:
        raise FirmError(422, "label: what falls due")
    basis = str(data.get("basis") or "").strip()[:300]
    if data.get("due_on"):
        due = common.as_date(data["due_on"], "due_on")
    elif data.get("from_date") and isinstance(data.get("period_days"), int):
        start = common.as_date(data["from_date"], "from_date")
        due = start + timedelta(days=data["period_days"])
        basis = basis or f"{start:%d %b %Y} + {data['period_days']} days"
    else:
        raise FirmError(422, "Give due_on, or from_date and period_days")
    did = new_id("DL")
    conn.execute("INSERT INTO matter_deadlines (deadline_id, matter_id, kind, label, due_on, basis, created_by) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                 (did, matter_id, kind, label[:300], due, basis, actor))
    emit(conn, "ops.deadline.added", "deadline", did, actor=actor, matter_id=matter_id, payload={"due_on": str(due), "kind": kind})
    conn.commit()
    audit.record("ops.deadline.add", member_id=actor, object_type="deadline", object_id=did, matter_id=matter_id,
                 detail={"kind": kind, "due_on": str(due), "basis": basis})
    return dict(one(conn, "SELECT * FROM matter_deadlines WHERE deadline_id = %s", (did,)),
                note="Computed dates are a reminder, not legal advice: confirm the limitation period for this proceeding.")


@guard
def complete_deadline(conn, actor: str | None, deadline_id: str, done: bool = True) -> dict:
    d = one(conn, "SELECT * FROM matter_deadlines WHERE deadline_id = %s", (deadline_id,))
    if d is None:
        raise FirmError(404, "Deadline not found")
    if common.LEVELS.get(common.level(conn, actor, d["matter_id"], frozen_ok=True), 0) < 2:
        raise FirmError(403, "Only the matter team can change deadlines")
    conn.execute("UPDATE matter_deadlines SET done_at = CASE WHEN %s THEN now() END WHERE deadline_id = %s", (done, deadline_id))
    emit(conn, "ops.deadline.updated", "deadline", deadline_id, actor=actor, matter_id=d["matter_id"], payload={"done": done})
    conn.commit()
    return one(conn, "SELECT * FROM matter_deadlines WHERE deadline_id = %s", (deadline_id,))


def matter_deadlines(conn, actor: str | None, matter_id: str) -> list[dict]:
    if common.LEVELS.get(common.level(conn, actor, matter_id), 0) < 1:
        raise FirmError(404, "Matter not found or access denied")
    return conn.execute("SELECT *, (due_on - current_date) AS days_left FROM matter_deadlines WHERE matter_id = %s ORDER BY done_at NULLS FIRST, due_on",
                        (matter_id,)).fetchall()


def upcoming(conn, actor: str | None, days: int = 14) -> list[dict]:
    """Open deadlines in the next ``days`` (and any overdue) on matters the caller is on."""
    rows = conn.execute(
        """SELECT d.*, (d.due_on - current_date) AS days_left, m.matter_code, m.title AS matter_title
           FROM matter_deadlines d JOIN matters m ON m.matter_id = d.matter_id
           WHERE d.done_at IS NULL AND d.due_on <= current_date + %(days)s
             AND EXISTS (SELECT 1 FROM matter_members mm WHERE mm.matter_id = d.matter_id AND mm.member_id = %(me)s AND mm.ended_at IS NULL)
           ORDER BY d.due_on LIMIT 50""", {"days": days, "me": actor}).fetchall()
    return [r for r in rows if access.can_see_matter(conn, actor, r["matter_id"])]
