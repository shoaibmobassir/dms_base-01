"""Billing terms, rates, milestones, expenses and matter economics (plan 48, 2.1, 2.2, 2.9)."""
from __future__ import annotations

from typing import Any

from app import access
from app.audit import events as audit
from app.firm import FirmError, check_version, db_today, emit, guard, new_id, one
from app.ops import common

ARRANGEMENTS = ("hourly", "fixed", "retainer", "capped", "milestone", "success")
FREQUENCIES = ("monthly", "quarterly", "milestone", "completion")
ENGAGEMENT = ("none", "issued", "signed")


# ── terms ───────────────────────────────────────────────────────────────────

def get_terms(conn, actor: str | None, matter_id: str) -> dict:
    common.require_matter(conn, matter_id)
    if not common.sees_billing(conn, actor, matter_id) and common.level(conn, actor, matter_id) == "none":
        raise FirmError(404, "Matter not found or access denied")
    terms = dict(common.billing_terms(conn, matter_id))
    terms["milestones"] = conn.execute("SELECT * FROM matter_milestones WHERE matter_id = %s ORDER BY sort_order, created_at",
                                       (matter_id,)).fetchall()
    terms["can_edit"] = _may_bill(conn, actor, matter_id)
    if not common.sees_billing(conn, actor, matter_id):   # associates see the arrangement, not the money
        for k in ("fixed_fee_minor", "retainer_minor", "cap_minor", "success_fee_minor", "estimated_value_minor"):
            terms[k] = None
        terms["milestones"] = [{**m, "amount_minor": None} for m in terms["milestones"]]
    return terms


def _may_bill(conn, actor: str | None, matter_id: str) -> bool:
    try:
        common.require_billing(conn, actor, matter_id)
        return True
    except FirmError:
        return False


@guard
def set_terms(conn, actor: str | None, matter_id: str, data: dict, row_version: int | None = None) -> dict:
    common.require_matter(conn, matter_id)
    common.require_billing(conn, actor, matter_id)
    conn.execute("SELECT matter_id FROM matters WHERE matter_id = %s FOR UPDATE", (matter_id,))
    current = common.billing_terms(conn, matter_id)
    if not current.get("is_default"):
        check_version(current["row_version"], row_version, "billing terms")
    v: dict[str, Any] = {k: current.get(k) for k in (
        "arrangement", "currency", "fixed_fee_minor", "retainer_minor", "cap_minor", "success_fee_minor", "success_terms",
        "estimated_value_minor", "tax_bps", "payment_terms_days", "frequency", "instructions", "engagement_status",
        "engagement_document_id", "billing_active")}
    if "arrangement" in data:
        if data["arrangement"] not in ARRANGEMENTS:
            raise FirmError(422, f"arrangement: one of {', '.join(ARRANGEMENTS)}")
        v["arrangement"] = data["arrangement"]
    if "currency" in data:
        v["currency"] = common.currency(data["currency"])
    for k in ("fixed_fee_minor", "retainer_minor", "cap_minor", "success_fee_minor", "estimated_value_minor"):
        if k in data:
            v[k] = common.money(data[k], k, allow_none=True)
    for k, lo, hi in (("tax_bps", 0, 10000), ("payment_terms_days", 0, 365)):
        if k in data:
            if not isinstance(data[k], int) or isinstance(data[k], bool) or not lo <= data[k] <= hi:
                raise FirmError(422, f"{k}: between {lo} and {hi}")
            v[k] = data[k]
    if "frequency" in data:
        if data["frequency"] not in FREQUENCIES:
            raise FirmError(422, f"frequency: one of {', '.join(FREQUENCIES)}")
        v["frequency"] = data["frequency"]
    if "engagement_status" in data:
        if data["engagement_status"] not in ENGAGEMENT:
            raise FirmError(422, f"engagement_status: one of {', '.join(ENGAGEMENT)}")
        v["engagement_status"] = data["engagement_status"]
    for k in ("success_terms", "instructions"):
        if k in data:
            v[k] = str(data[k] or "")[:4000]
    if "engagement_document_id" in data:
        v["engagement_document_id"] = data["engagement_document_id"] or None
    if "billing_active" in data:
        v["billing_active"] = bool(data["billing_active"])
    a = v["arrangement"]
    if a == "fixed" and not v["fixed_fee_minor"]:
        raise FirmError(422, "A fixed-fee matter needs its fee (fixed_fee_minor)")
    if a == "retainer" and not v["retainer_minor"]:
        raise FirmError(422, "A retainer matter needs the retainer per period (retainer_minor)")
    if a == "capped" and not v["cap_minor"]:
        raise FirmError(422, "A capped matter needs its cap (cap_minor)")
    conn.execute(
        """INSERT INTO matter_billing (matter_id, arrangement, currency, fixed_fee_minor, retainer_minor, cap_minor, success_fee_minor,
                                       success_terms, estimated_value_minor, tax_bps, payment_terms_days, frequency, instructions,
                                       engagement_status, engagement_document_id, billing_active, updated_by)
           VALUES (%(m)s, %(arrangement)s, %(currency)s, %(fixed_fee_minor)s, %(retainer_minor)s, %(cap_minor)s, %(success_fee_minor)s,
                   %(success_terms)s, %(estimated_value_minor)s, %(tax_bps)s, %(payment_terms_days)s, %(frequency)s, %(instructions)s,
                   %(engagement_status)s, %(engagement_document_id)s, %(billing_active)s, %(actor)s)
           ON CONFLICT (matter_id) DO UPDATE SET
               arrangement = EXCLUDED.arrangement, currency = EXCLUDED.currency, fixed_fee_minor = EXCLUDED.fixed_fee_minor,
               retainer_minor = EXCLUDED.retainer_minor, cap_minor = EXCLUDED.cap_minor, success_fee_minor = EXCLUDED.success_fee_minor,
               success_terms = EXCLUDED.success_terms, estimated_value_minor = EXCLUDED.estimated_value_minor,
               tax_bps = EXCLUDED.tax_bps, payment_terms_days = EXCLUDED.payment_terms_days, frequency = EXCLUDED.frequency,
               instructions = EXCLUDED.instructions, engagement_status = EXCLUDED.engagement_status,
               engagement_document_id = EXCLUDED.engagement_document_id, billing_active = EXCLUDED.billing_active,
               updated_by = EXCLUDED.updated_by, updated_at = now(), row_version = matter_billing.row_version + 1""",
        {**v, "m": matter_id, "actor": actor})
    emit(conn, "ops.billing.updated", "matter", matter_id, actor=actor, matter_id=matter_id, payload={"arrangement": a})
    conn.commit()
    audit.record("ops.billing.set", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={k: v[k] for k in ("arrangement", "currency", "tax_bps", "payment_terms_days", "engagement_status")})
    return get_terms(conn, actor, matter_id)


# ── milestones ──────────────────────────────────────────────────────────────

@guard
def add_milestone(conn, actor: str | None, matter_id: str, data: dict) -> dict:
    common.require_billing(conn, actor, matter_id)
    label = str(data.get("label") or "").strip()
    if not 1 <= len(label) <= 200:
        raise FirmError(422, "label: e.g. 'Filing'")
    mid = new_id("MS")
    n = one(conn, "SELECT coalesce(max(sort_order), 0) + 10 AS n FROM matter_milestones WHERE matter_id = %s", (matter_id,))["n"]
    conn.execute("INSERT INTO matter_milestones (milestone_id, matter_id, label, amount_minor, sort_order) VALUES (%s, %s, %s, %s, %s)",
                 (mid, matter_id, label, common.money(data.get("amount_minor"), "amount_minor"), n))
    emit(conn, "ops.billing.updated", "matter", matter_id, actor=actor, matter_id=matter_id, payload={"milestone": mid})
    conn.commit()
    return one(conn, "SELECT * FROM matter_milestones WHERE milestone_id = %s", (mid,))


@guard
def reach_milestone(conn, actor: str | None, matter_id: str, milestone_id: str, reached: bool = True) -> dict:
    row = one(conn, "SELECT * FROM matter_milestones WHERE milestone_id = %s AND matter_id = %s", (milestone_id, matter_id))
    if row is None:
        raise FirmError(404, "Milestone not found")
    if common.LEVELS.get(common.level(conn, actor, matter_id, frozen_ok=False), 0) < 2:
        raise FirmError(403, "Only the matter team can mark a milestone")
    if row["status"] == "invoiced":
        raise FirmError(409, "Already invoiced")
    conn.execute("UPDATE matter_milestones SET status = %s, reached_at = CASE WHEN %s THEN now() END WHERE milestone_id = %s",
                 ("reached" if reached else "pending", reached, milestone_id))
    emit(conn, "ops.billing.updated", "matter", matter_id, actor=actor, matter_id=matter_id, payload={"milestone": milestone_id})
    conn.commit()
    audit.record("ops.milestone.reach", member_id=actor, object_type="milestone", object_id=milestone_id, matter_id=matter_id,
                 detail={"reached": reached})
    return one(conn, "SELECT * FROM matter_milestones WHERE milestone_id = %s", (milestone_id,))


# ── rates ───────────────────────────────────────────────────────────────────

def list_rates(conn, actor: str | None, matter_id: str | None = None) -> list[dict]:
    if matter_id:
        if not common.sees_billing(conn, actor, matter_id):
            raise FirmError(403, "Only the people who manage this matter, or finance, see its rates")
    elif not (common.firm_view(conn, actor) or access.has_permission(conn, actor, "billing.manage")):
        raise FirmError(403, "Your role does not see rates")
    return conn.execute(
        """SELECT r.*, m.name AS member_name FROM billing_rates r LEFT JOIN members m ON m.member_id = r.member_id
           WHERE r.matter_id IS NOT DISTINCT FROM %s ORDER BY r.seniority NULLS LAST, m.name""", (matter_id,)).fetchall()


@guard
def set_rate(conn, actor: str | None, data: dict) -> dict:
    matter_id = data.get("matter_id") or None
    if matter_id:
        common.require_billing(conn, actor, matter_id)
    elif not access.has_permission(conn, actor, "finance.manage"):
        raise FirmError(403, "Firm rate cards are set by finance")
    member_id, seniority = data.get("member_id") or None, (str(data.get("seniority") or "").strip() or None)
    if not member_id and not seniority:
        raise FirmError(422, "Give a person or a seniority (e.g. Partner)")
    cur = common.currency(data.get("currency") or "INR")
    hourly = common.money(data.get("hourly_minor"), "hourly_minor")
    cost = common.money(data.get("cost_hourly_minor", 0), "cost_hourly_minor")
    existing = one(conn, """SELECT rate_id FROM billing_rates WHERE matter_id IS NOT DISTINCT FROM %s AND member_id IS NOT DISTINCT FROM %s
                            AND lower(coalesce(seniority, '')) = lower(coalesce(%s, '')) AND currency = %s""",
                   (matter_id, member_id, seniority, cur))
    if existing:
        rid = existing["rate_id"]
        conn.execute("UPDATE billing_rates SET hourly_minor = %s, cost_hourly_minor = %s, updated_by = %s, updated_at = now() WHERE rate_id = %s",
                     (hourly, cost, actor, rid))
    else:
        rid = new_id("RATE")
        conn.execute("""INSERT INTO billing_rates (rate_id, matter_id, member_id, seniority, currency, hourly_minor, cost_hourly_minor, updated_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""", (rid, matter_id, member_id, seniority, cur, hourly, cost, actor))
    emit(conn, "ops.rates.updated", "rate", rid, actor=actor, matter_id=matter_id, payload={})
    conn.commit()
    audit.record("ops.rate.set", member_id=actor, object_type="rate", object_id=rid, matter_id=matter_id,
                 detail={"member_id": member_id, "seniority": seniority, "hourly_minor": hourly, "currency": cur})
    return one(conn, "SELECT * FROM billing_rates WHERE rate_id = %s", (rid,))


@guard
def delete_rate(conn, actor: str | None, rate_id: str) -> None:
    row = one(conn, "SELECT * FROM billing_rates WHERE rate_id = %s", (rate_id,))
    if row is None:
        raise FirmError(404, "Rate not found")
    if row["matter_id"]:
        common.require_billing(conn, actor, row["matter_id"])
    elif not access.has_permission(conn, actor, "finance.manage"):
        raise FirmError(403, "Firm rate cards are set by finance")
    conn.execute("DELETE FROM billing_rates WHERE rate_id = %s", (rate_id,))
    conn.commit()


# ── expenses ────────────────────────────────────────────────────────────────

@guard
def add_expense(conn, actor: str | None, matter_id: str, data: dict) -> dict:
    m = common.require_matter(conn, matter_id)
    if m["status"] in access.FROZEN:
        raise FirmError(409, "The matter is closed")
    if common.LEVELS.get(common.level(conn, actor, matter_id, frozen_ok=False), 0) < 2:
        raise FirmError(403, "Only the matter team can add expenses")
    desc = str(data.get("description") or "").strip()
    if not 1 <= len(desc) <= 500:
        raise FirmError(422, "description: what the expense was")
    eid = new_id("EXP")
    conn.execute("""INSERT INTO expenses (expense_id, matter_id, member_id, incurred_on, description, amount_minor, currency, billable)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                 (eid, matter_id, actor, common.as_date(data.get("incurred_on") or db_today(conn), "incurred_on"), desc,
                  common.money(data.get("amount_minor"), "amount_minor"), common.billing_terms(conn, matter_id)["currency"],
                  bool(data.get("billable", True))))
    emit(conn, "ops.expense.added", "expense", eid, actor=actor, matter_id=matter_id, payload={})
    conn.commit()
    audit.record("ops.expense.add", member_id=actor, object_type="expense", object_id=eid, matter_id=matter_id,
                 detail={"amount_minor": data.get("amount_minor")})
    return one(conn, "SELECT * FROM expenses WHERE expense_id = %s", (eid,))


def list_expenses(conn, actor: str | None, matter_id: str) -> list[dict]:
    if not common.sees_billing(conn, actor, matter_id):
        return conn.execute("SELECT * FROM expenses WHERE matter_id = %s AND member_id = %s ORDER BY incurred_on DESC",
                            (matter_id, actor)).fetchall()
    return conn.execute("SELECT * FROM expenses WHERE matter_id = %s ORDER BY incurred_on DESC", (matter_id,)).fetchall()


# ── economics ───────────────────────────────────────────────────────────────

def economics(conn, actor: str | None, matter_id: str) -> dict:
    """Value, billed, collected, internal cost, margin, remaining fee, realisation (doc §5.5, §9.2)."""
    m = common.require_matter(conn, matter_id)
    if not common.sees_billing(conn, actor, matter_id):
        raise FirmError(403, "Matter economics are for the people who manage the matter, and finance")
    t = common.billing_terms(conn, matter_id)
    time = one(conn, """SELECT coalesce(sum(minutes), 0)::bigint AS minutes,
                               coalesce(sum(minutes) FILTER (WHERE billable), 0)::bigint AS billable_minutes,
                               coalesce(sum((minutes * cost_minor + 30) / 60), 0)::bigint AS cost_minor,
                               coalesce(sum((minutes * rate_minor + 30) / 60) FILTER (WHERE billable), 0)::bigint AS standard_value_minor,
                               coalesce(sum((minutes * rate_minor + 30) / 60) FILTER (WHERE billable AND status = 'recorded'), 0)::bigint AS wip_minor,
                               coalesce(sum(minutes) FILTER (WHERE billable AND status = 'recorded'), 0)::bigint AS wip_minutes
                        FROM time_entries WHERE matter_id = %s""", (matter_id,))
    inv = one(conn, """SELECT coalesce(sum(fees_minor + expenses_minor - discount_minor), 0)::bigint AS billed_minor,
                              coalesce(sum(paid_minor), 0)::bigint AS collected_minor,
                              coalesce(sum(total_minor - paid_minor) FILTER (WHERE stage IN ('sent', 'part_paid')), 0)::bigint AS outstanding_minor
                       FROM invoices WHERE matter_id = %s AND stage NOT IN ('cancelled', 'draft')""", (matter_id,))
    exp = one(conn, "SELECT coalesce(sum(amount_minor) FILTER (WHERE status = 'recorded' AND billable), 0)::bigint AS unbilled_minor "
                    "FROM expenses WHERE matter_id = %s", (matter_id,))
    value = {"fixed": t.get("fixed_fee_minor"), "capped": t.get("cap_minor"),
             "milestone": one(conn, "SELECT coalesce(sum(amount_minor), 0)::bigint AS n FROM matter_milestones WHERE matter_id = %s",
                              (matter_id,))["n"] or None}.get(t["arrangement"]) or t.get("estimated_value_minor")
    billed, cost = inv["billed_minor"], time["cost_minor"]
    hours = time["minutes"] / 60
    return {
        "matter_id": matter_id, "matter_code": m["matter_code"], "arrangement": t["arrangement"], "currency": t["currency"],
        "value_minor": value, "billed_minor": billed, "collected_minor": inv["collected_minor"],
        "outstanding_minor": inv["outstanding_minor"], "remaining_fee_minor": (value - billed) if value else None,
        "internal_cost_minor": cost, "margin_minor": billed - cost,
        "projected_margin_minor": (value - cost) if value else None,
        "hours": round(hours, 2), "billable_hours": round(time["billable_minutes"] / 60, 2),
        "standard_value_minor": time["standard_value_minor"],
        "wip_minor": time["wip_minor"], "wip_hours": round(time["wip_minutes"] / 60, 2),
        "unbilled_expenses_minor": exp["unbilled_minor"],
        "realisation_per_hour_minor": int(billed / hours) if hours else None,
        "cap_used_pct": round(100 * (billed + time["wip_minor"]) / t["cap_minor"], 1) if t.get("cap_minor") else None,
    }
