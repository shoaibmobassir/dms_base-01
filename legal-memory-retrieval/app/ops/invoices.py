"""Invoices: draft from recorded work, edit, and move through the approval stages live (plan 48, 2.3–2.4).

Draft → Partner review → Finance review → Approved → Sent → Part-paid / Paid (or Written off / Cancelled).
Every stage has an owner; every move is logged, emitted to the live stream and notified to the next owner.
Time and expenses on a live invoice are locked to it; cancelling or removing a line releases them.
A draft carries a provisional number; the firm's sequential invoice number is given when it is sent.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app import access
from app.audit import events as audit
from app.firm import FirmError, check_version, db_today, emit, guard, new_id, one, settings as firm_settings
from app.ops import codes, common

LIVE = ("draft", "partner_review", "finance_review", "approved", "sent", "part_paid")
EDITABLE = ("draft", "partner_review", "finance_review")
OPEN_FOR_PAYMENT = ("sent", "part_paid")
STAGE_LABEL = {"draft": "Draft", "partner_review": "Partner review", "finance_review": "Finance review", "approved": "Approved",
               "sent": "Sent", "part_paid": "Part-paid", "paid": "Paid", "written_off": "Written off", "cancelled": "Cancelled"}


def _invoice(conn, invoice_id: str, *, lock: bool = False) -> dict:
    query = "SELECT * FROM invoices WHERE invoice_id = %s"
    row = one(conn, query + (" FOR UPDATE" if lock else ""), (invoice_id,))
    if row is None:
        raise FirmError(404, "Invoice not found")
    return row


def may_see(conn, actor: str | None, inv: dict) -> bool:
    if actor is not None and inv["stage_owner"] == actor:
        return not common.screened(conn, actor, inv["matter_id"])
    return common.sees_billing(conn, actor, inv["matter_id"])


def _require_see(conn, actor: str | None, inv: dict) -> None:
    if not may_see(conn, actor, inv):
        raise FirmError(404, "Invoice not found")


def view(conn, actor: str | None, invoice_id: str) -> dict:
    inv = _invoice(conn, invoice_id)
    _require_see(conn, actor, inv)
    out = dict(inv)
    out["stage_label"] = STAGE_LABEL[inv["stage"]]
    out["matter"] = one(conn, "SELECT matter_id, matter_code, matter_number, title, client_name, status FROM matters WHERE matter_id = %s",
                        (inv["matter_id"],))
    out["lines"] = conn.execute("""SELECT l.*, m.name AS member_name FROM invoice_lines l LEFT JOIN members m ON m.member_id = l.member_id
                                   WHERE l.invoice_id = %s ORDER BY l.sort_order, l.work_date NULLS LAST""", (invoice_id,)).fetchall()
    out["history"] = conn.execute("""SELECT s.*, m.name AS actor_name FROM invoice_stage_log s LEFT JOIN members m ON m.member_id = s.actor
                                     WHERE s.invoice_id = %s ORDER BY s.at""", (invoice_id,)).fetchall()
    out["payments"] = conn.execute("SELECT * FROM payments WHERE invoice_id = %s ORDER BY received_on", (invoice_id,)).fetchall()
    out["stage_owner_name"] = common.member_name(conn, inv["stage_owner"])
    out["balance_minor"] = inv["total_minor"] - inv["paid_minor"]
    out["actions"] = actions(conn, actor, inv)
    if inv["due_on"] and inv["stage"] in OPEN_FOR_PAYMENT:
        out["days_overdue"] = max(0, (date.fromisoformat(db_today(conn)) - inv["due_on"]).days)
    return out


def actions(conn, actor: str | None, inv: dict) -> list[str]:
    """What this person may do to the invoice now: the page shows buttons from this, the server enforces the same."""
    s = inv["stage"]
    bill = _may(lambda: common.require_billing(conn, actor, inv["matter_id"]))
    partner = common.level(conn, actor, inv["matter_id"], frozen_ok=True) == "manage"
    finance = access.has_permission(conn, actor, "finance.manage")
    out: list[str] = []
    if s == "draft" and bill:
        out += ["edit", "submit", "cancel"]
    if s == "partner_review" and (partner or finance):
        out += ["edit", "approve", "send_back", "cancel"]
    if s == "finance_review" and finance:
        out += ["edit", "approve", "send_back", "cancel"]
    if s == "approved" and finance:
        out += ["send", "cancel"]
    if s in OPEN_FOR_PAYMENT and finance:
        out += ["record_payment", "write_off"]
    return out


def _may(fn) -> bool:
    try:
        fn()
        return True
    except FirmError:
        return False


def _recompute(conn, invoice_id: str) -> None:
    t = one(conn, """SELECT coalesce(sum(amount_minor) FILTER (WHERE kind <> 'expense'), 0)::bigint AS fees,
                            coalesce(sum(amount_minor) FILTER (WHERE kind = 'expense'), 0)::bigint AS expenses
                     FROM invoice_lines WHERE invoice_id = %s""", (invoice_id,))
    inv = one(conn, "SELECT discount_minor, tax_bps FROM invoices WHERE invoice_id = %s", (invoice_id,))
    base = max(0, t["fees"] + t["expenses"] - inv["discount_minor"])
    tax = (base * inv["tax_bps"] + 5000) // 10000
    conn.execute("""UPDATE invoices SET fees_minor = %s, expenses_minor = %s, tax_minor = %s, total_minor = %s,
                           row_version = row_version + 1, updated_at = now() WHERE invoice_id = %s""",
                 (t["fees"], t["expenses"], tax, base + tax, invoice_id))


def _log(conn, invoice_id: str, before: str | None, after: str, actor: str | None, note: str = "") -> None:
    conn.execute("INSERT INTO invoice_stage_log (invoice_id, from_stage, to_stage, actor, note) VALUES (%s, %s, %s, %s, %s)",
                 (invoice_id, before, after, actor, note[:2000]))


# ── drafting ────────────────────────────────────────────────────────────────

@guard
def draft(conn, actor: str | None, matter_id: str, data: dict | None = None) -> dict:
    """A draft invoice from everything recorded and not yet billed up to ``period_end`` (default today)."""
    data = data or {}
    m = common.require_matter(conn, matter_id)
    common.require_billing(conn, actor, matter_id)
    conn.execute("SELECT matter_id FROM matters WHERE matter_id = %s FOR UPDATE", (matter_id,))
    t = common.billing_terms(conn, matter_id)
    today = date.fromisoformat(db_today(conn))
    end = common.as_date(data.get("period_end") or today, "period_end")
    start = common.as_date(data["period_start"], "period_start") if data.get("period_start") else None
    if one(conn, "SELECT 1 AS ok FROM invoices WHERE matter_id = %s AND stage = 'draft'", (matter_id,)) and not data.get("allow_second"):
        raise FirmError(409, "This matter already has a draft invoice; finish or cancel it first")
    invoice_id = new_id("INV")
    conn.execute("""INSERT INTO invoices (invoice_id, invoice_number, matter_id, client_id, period_start, period_end, currency,
                                          tax_bps, stage, stage_owner, created_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'draft', %s, %s)""",
                 (invoice_id, f"DRAFT-{invoice_id[4:]}", matter_id, m["client_id"], start, end, t["currency"], t["tax_bps"], actor, actor))
    order = 0
    lines: list[tuple] = []
    arrangement = t["arrangement"]
    if arrangement in ("hourly", "capped"):
        for e in conn.execute("""SELECT * FROM time_entries WHERE matter_id = %s AND status = 'recorded' AND billable
                                 AND minutes > 0 AND timer_started_at IS NULL AND work_date <= %s
                                 AND (%s::date IS NULL OR work_date >= %s::date) ORDER BY work_date, created_at FOR UPDATE""",
                              (matter_id, end, start, start)).fetchall():
            order += 1
            lines.append(("time", e["entry_id"], None, None, e["narrative"] or "Professional services", e["member_id"], e["work_date"],
                          e["minutes"], e["rate_minor"], common.fee_for(e["minutes"], e["rate_minor"]), order))
        if arrangement == "capped" and t.get("cap_minor"):
            billed = one(conn, """SELECT coalesce(sum(l.amount_minor), 0)::bigint AS n FROM invoice_lines l JOIN invoices i ON i.invoice_id = l.invoice_id
                                  WHERE i.matter_id = %s AND i.stage <> 'cancelled' AND l.kind IN ('time', 'cap')""", (matter_id,))["n"]
            fees = sum(x[9] for x in lines)
            over = billed + fees - t["cap_minor"]
            if over > 0:
                order += 1
                lines.append(("cap", None, None, None, "Fee cap applied", None, None, None, None, -min(over, fees), order))
    elif arrangement == "fixed":
        billed = one(conn, """SELECT coalesce(sum(l.amount_minor), 0)::bigint AS n FROM invoice_lines l JOIN invoices i ON i.invoice_id = l.invoice_id
                              WHERE i.matter_id = %s AND i.stage <> 'cancelled' AND l.kind = 'fixed'""", (matter_id,))["n"]
        remaining = (t.get("fixed_fee_minor") or 0) - billed
        amount = common.money(data["fixed_amount_minor"], "fixed_amount_minor") if data.get("fixed_amount_minor") is not None else remaining
        if amount > 0:
            order += 1
            lines.append(("fixed", None, None, None, "Agreed fixed fee" + (" (instalment)" if amount < remaining else ""),
                          None, None, None, None, min(amount, remaining), order))
    elif arrangement == "retainer" and t.get("retainer_minor"):
        order += 1
        lines.append(("retainer", None, None, None, f"Retainer for the period ending {end:%d %b %Y}", None, None, None, None,
                      t["retainer_minor"], order))
    elif arrangement == "milestone":
        for ms in conn.execute("SELECT * FROM matter_milestones WHERE matter_id = %s AND status = 'reached' ORDER BY sort_order FOR UPDATE",
                               (matter_id,)).fetchall():
            order += 1
            lines.append(("milestone", None, None, ms["milestone_id"], ms["label"], None, None, None, None, ms["amount_minor"], order))
    for x in conn.execute("""SELECT * FROM expenses WHERE matter_id = %s AND status = 'recorded' AND billable AND incurred_on <= %s
                             ORDER BY incurred_on FOR UPDATE""", (matter_id, end)).fetchall():
        order += 1
        lines.append(("expense", None, x["expense_id"], None, x["description"], x["member_id"], x["incurred_on"], None, None,
                      x["amount_minor"], order))
    for (kind, te, ex, ms, desc, member, wd, minutes, rate, amount, so) in lines:
        conn.execute("""INSERT INTO invoice_lines (line_id, invoice_id, kind, time_entry_id, expense_id, milestone_id, description, member_id,
                                                   work_date, minutes, rate_minor, amount_minor, sort_order)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                     (new_id("IL"), invoice_id, kind, te, ex, ms, desc, member, wd, minutes, rate, amount, so))
        if te:
            conn.execute("UPDATE time_entries SET status = 'billed', invoice_id = %s WHERE entry_id = %s", (invoice_id, te))
        if ex:
            conn.execute("UPDATE expenses SET status = 'billed', invoice_id = %s WHERE expense_id = %s", (invoice_id, ex))
        if ms:
            conn.execute("UPDATE matter_milestones SET status = 'invoiced', invoice_id = %s WHERE milestone_id = %s", (invoice_id, ms))
    if not lines:
        conn.rollback()
        raise FirmError(409, "Nothing to bill yet: no unbilled time, expenses, reached milestones or fee due on this matter")
    _recompute(conn, invoice_id)
    _log(conn, invoice_id, None, "draft", actor, f"{len(lines)} line{'' if len(lines) == 1 else 's'}")
    emit(conn, "ops.invoice.drafted", "invoice", invoice_id, actor=actor, matter_id=matter_id, payload={"lines": len(lines)})
    conn.commit()
    audit.record("ops.invoice.draft", member_id=actor, object_type="invoice", object_id=invoice_id, matter_id=matter_id,
                 detail={"lines": len(lines), "arrangement": arrangement})
    return view(conn, actor, invoice_id)


def _require_edit(conn, actor: str | None, inv: dict) -> None:
    _require_see(conn, actor, inv)
    if "edit" not in actions(conn, actor, inv):
        raise FirmError(403 if inv["stage"] in EDITABLE else 409,
                        "You cannot change this invoice now" if inv["stage"] in EDITABLE else f"The invoice is {STAGE_LABEL[inv['stage']].lower()}")


@guard
def add_line(conn, actor: str | None, invoice_id: str, data: dict) -> dict:
    inv = _invoice(conn, invoice_id, lock=True)
    _require_edit(conn, actor, inv)
    check_version(inv["row_version"], data.get("row_version"), "invoice")
    desc = str(data.get("description") or "").strip()
    if not desc:
        raise FirmError(422, "description: what the line is for")
    amount = data.get("amount_minor")
    if isinstance(amount, bool) or not isinstance(amount, int):
        raise FirmError(422, "amount_minor: a whole number (negative for a credit)")
    kind = data.get("kind") or "adjustment"
    if kind not in ("adjustment", "success", "fixed"):
        raise FirmError(422, "kind: adjustment, success or fixed")
    n = one(conn, "SELECT coalesce(max(sort_order), 0) + 1 AS n FROM invoice_lines WHERE invoice_id = %s", (invoice_id,))["n"]
    conn.execute("INSERT INTO invoice_lines (line_id, invoice_id, kind, description, amount_minor, sort_order) VALUES (%s, %s, %s, %s, %s, %s)",
                 (new_id("IL"), invoice_id, kind, desc[:500], amount, n))
    _recompute(conn, invoice_id)
    emit(conn, "ops.invoice.updated", "invoice", invoice_id, actor=actor, matter_id=inv["matter_id"], payload={})
    conn.commit()
    audit.record("ops.invoice.line.add", member_id=actor, object_type="invoice", object_id=invoice_id, matter_id=inv["matter_id"],
                 detail={"amount_minor": amount, "kind": kind})
    return view(conn, actor, invoice_id)


@guard
def update_line(conn, actor: str | None, invoice_id: str, line_id: str, data: dict) -> dict:
    """Edit a line's narrative (time lines: also minutes, which re-prices it at its recorded rate)."""
    inv = _invoice(conn, invoice_id, lock=True)
    _require_edit(conn, actor, inv)
    check_version(inv["row_version"], data.get("row_version"), "invoice")
    line = one(conn, "SELECT * FROM invoice_lines WHERE line_id = %s AND invoice_id = %s", (line_id, invoice_id))
    if line is None:
        raise FirmError(404, "Line not found")
    sets: dict[str, Any] = {}
    if "description" in data:
        sets["description"] = str(data["description"] or "")[:2000]
    if "minutes" in data and line["kind"] == "time":
        mins = data["minutes"]
        if not isinstance(mins, int) or isinstance(mins, bool) or not 0 <= mins <= 1440:
            raise FirmError(422, "minutes: 0 to 1440")
        sets.update(minutes=mins, amount_minor=common.fee_for(mins, line["rate_minor"] or 0))
    if "amount_minor" in data and line["kind"] in ("adjustment", "success", "fixed"):
        if isinstance(data["amount_minor"], bool) or not isinstance(data["amount_minor"], int):
            raise FirmError(422, "amount_minor: a whole number")
        sets["amount_minor"] = data["amount_minor"]
    if sets:
        cols = ", ".join(f"{k} = %({k})s" for k in sets)
        conn.execute(f"UPDATE invoice_lines SET {cols} WHERE line_id = %(id)s", {**sets, "id": line_id})
        _recompute(conn, invoice_id)
        emit(conn, "ops.invoice.updated", "invoice", invoice_id, actor=actor, matter_id=inv["matter_id"], payload={})
        conn.commit()
        audit.record("ops.invoice.line.update", member_id=actor, object_type="invoice", object_id=invoice_id,
                     matter_id=inv["matter_id"], detail={"line_id": line_id, **{k: str(v) for k, v in sets.items()}})
    return view(conn, actor, invoice_id)


def _release_line(conn, line: dict) -> None:
    if line["time_entry_id"]:
        conn.execute("UPDATE time_entries SET status = 'recorded', invoice_id = NULL WHERE entry_id = %s", (line["time_entry_id"],))
    if line["expense_id"]:
        conn.execute("UPDATE expenses SET status = 'recorded', invoice_id = NULL WHERE expense_id = %s", (line["expense_id"],))
    if line["milestone_id"]:
        conn.execute("UPDATE matter_milestones SET status = 'reached', invoice_id = NULL WHERE milestone_id = %s", (line["milestone_id"],))


@guard
def remove_line(conn, actor: str | None, invoice_id: str, line_id: str, row_version: int | None = None) -> dict:
    """Take a line off; its time or expense goes back to unbilled work."""
    inv = _invoice(conn, invoice_id, lock=True)
    _require_edit(conn, actor, inv)
    check_version(inv["row_version"], row_version, "invoice")
    line = one(conn, "SELECT * FROM invoice_lines WHERE line_id = %s AND invoice_id = %s", (line_id, invoice_id))
    if line is None:
        raise FirmError(404, "Line not found")
    _release_line(conn, line)
    conn.execute("DELETE FROM invoice_lines WHERE line_id = %s", (line_id,))
    _recompute(conn, invoice_id)
    emit(conn, "ops.invoice.updated", "invoice", invoice_id, actor=actor, matter_id=inv["matter_id"], payload={})
    conn.commit()
    audit.record("ops.invoice.line.remove", member_id=actor, object_type="invoice", object_id=invoice_id, matter_id=inv["matter_id"],
                 detail={"line_id": line_id, "kind": line["kind"], "amount_minor": line["amount_minor"]})
    return view(conn, actor, invoice_id)


@guard
def update_header(conn, actor: str | None, invoice_id: str, data: dict, row_version: int | None) -> dict:
    inv = _invoice(conn, invoice_id, lock=True)
    _require_edit(conn, actor, inv)
    check_version(inv["row_version"], row_version, "invoice")
    sets: dict[str, Any] = {}
    if "discount_minor" in data:
        sets["discount_minor"] = common.money(data["discount_minor"], "discount_minor")
    if "tax_bps" in data:
        if not isinstance(data["tax_bps"], int) or not 0 <= data["tax_bps"] <= 10000:
            raise FirmError(422, "tax_bps: 0 to 10000")
        sets["tax_bps"] = data["tax_bps"]
    if "notes" in data:
        sets["notes"] = str(data["notes"] or "")[:4000]
    if sets:
        cols = ", ".join(f"{k} = %({k})s" for k in sets)
        conn.execute(f"UPDATE invoices SET {cols} WHERE invoice_id = %(id)s", {**sets, "id": invoice_id})
        _recompute(conn, invoice_id)
        emit(conn, "ops.invoice.updated", "invoice", invoice_id, actor=actor, matter_id=inv["matter_id"], payload={})
        conn.commit()
    return view(conn, actor, invoice_id)


# ── stages ──────────────────────────────────────────────────────────────────

def _move(conn, actor: str | None, inv: dict, to: str, owner: str | None, note: str = "", **extra: Any) -> None:
    sets = {"stage": to, "stage_owner": owner, **extra}
    cols = ", ".join(f"{k} = %({k})s" for k in sets)
    conn.execute(f"UPDATE invoices SET {cols}, row_version = row_version + 1, updated_at = now() WHERE invoice_id = %(id)s",
                 {**sets, "id": inv["invoice_id"]})
    _log(conn, inv["invoice_id"], inv["stage"], to, actor, note)
    # The earlier "needs you" notices for this bill are settled once it moves on: mark them read for everyone.
    conn.execute("""UPDATE ops_notifications SET read_at = coalesce(read_at, now())
                    WHERE entity_type = 'invoice' AND entity_id = %s AND kind = 'invoice.stage' AND read_at IS NULL""",
                 (inv["invoice_id"],))
    m = one(conn, "SELECT matter_code, title FROM matters WHERE matter_id = %s", (inv["matter_id"],))
    if owner and owner != actor:
        common.notify(conn, owner, "invoice.stage", f"Invoice for {m['matter_code']} needs you: {STAGE_LABEL[to]}",
                      note or m["title"], f"/billing/invoices/{inv['invoice_id']}", "invoice", inv["invoice_id"])
    emit(conn, "ops.invoice.stage", "invoice", inv["invoice_id"], actor=actor, matter_id=inv["matter_id"],
         payload={"from": inv["stage"], "to": to, "owner": owner})


def _first_finance(conn, exclude: str | None = None) -> str | None:
    people = [p for p in common.finance_people(conn) if p != exclude] or common.finance_people(conn)
    return people[0] if people else None


@guard
def transition(conn, actor: str | None, invoice_id: str, action: str, note: str = "", row_version: int | None = None) -> dict:
    inv = one(conn, "SELECT * FROM invoices WHERE invoice_id = %s FOR UPDATE", (invoice_id,))
    if inv is None:
        raise FirmError(404, "Invoice not found")
    _require_see(conn, actor, inv)
    check_version(inv["row_version"], row_version, "invoice")
    allowed = actions(conn, actor, inv)
    if action not in allowed:
        raise FirmError(409 if may_see(conn, actor, inv) else 403,
                        f"Cannot {action.replace('_', ' ')} an invoice at {STAGE_LABEL[inv['stage']].lower()}"
                        + ("" if allowed else ": nothing for you to do at this stage"))
    partner_step, finance_step = firm_settings.get(conn, "ops.partner_review"), firm_settings.get(conn, "ops.finance_review")
    leads = common.matter_leads(conn, inv["matter_id"])
    s = inv["stage"]
    if action == "submit":
        if inv["total_minor"] <= 0:
            raise FirmError(409, "The invoice has nothing to bill")
        if partner_step:
            _move(conn, actor, inv, "partner_review", (leads or [actor])[0], note)
        elif finance_step:
            _move(conn, actor, inv, "finance_review", _first_finance(conn), note)
        else:
            _move(conn, actor, inv, "approved", _first_finance(conn), note)
    elif action == "approve":
        if s == "partner_review" and finance_step:
            _move(conn, actor, inv, "finance_review", _first_finance(conn, actor), note)
        else:
            _move(conn, actor, inv, "approved", _first_finance(conn), note)
    elif action == "send_back":
        if not note.strip():
            raise FirmError(422, "Say what needs changing")
        _move(conn, actor, inv, "draft", inv["created_by"], note)
    elif action == "send":
        issued = date.fromisoformat(db_today(conn))
        terms = common.billing_terms(conn, inv["matter_id"])
        number = codes.invoice_number(conn, issued)
        _move(conn, actor, inv, "sent", None, note, invoice_number=number, issued_on=issued,
              due_on=issued + timedelta(days=int(terms["payment_terms_days"])))
        for lead in leads:
            if lead != actor:
                common.notify(conn, lead, "invoice.sent", f"Invoice {number} sent", "", f"/billing/invoices/{invoice_id}", "invoice", invoice_id)
    elif action == "cancel":
        for line in conn.execute("SELECT * FROM invoice_lines WHERE invoice_id = %s", (invoice_id,)).fetchall():
            _release_line(conn, line)
        _move(conn, actor, inv, "cancelled", None, note)
    elif action == "write_off":
        if not note.strip():
            raise FirmError(422, "Say why the balance is written off")
        _move(conn, actor, inv, "written_off", None, note)
    else:
        raise FirmError(422, "Unknown action")
    conn.commit()
    audit.record(f"ops.invoice.{action}", member_id=actor, object_type="invoice", object_id=invoice_id, matter_id=inv["matter_id"],
                 detail={"from": s, "note": note[:500]})
    return view(conn, actor, invoice_id)


# ── lists ───────────────────────────────────────────────────────────────────

def list_invoices(conn, actor: str | None, *, stage: str | None = None, matter_id: str | None = None,
                  client_id: str | None = None, mine: bool = False, limit: int = 200) -> list[dict]:
    where, params = ["1=1"], {"me": actor, "limit": limit}
    if stage == "awaiting_me":
        where.append("i.stage_owner = %(me)s AND i.stage IN ('draft', 'partner_review', 'finance_review', 'approved')")
    elif stage == "open":
        where.append("i.stage IN ('sent', 'part_paid')")
    elif stage == "in_progress":
        where.append("i.stage IN ('draft', 'partner_review', 'finance_review', 'approved')")
    elif stage:
        where.append("i.stage = %(stage)s")
        params["stage"] = stage
    if matter_id:
        where.append("i.matter_id = %(matter)s")
        params["matter"] = matter_id
    if client_id:
        where.append("i.client_id = %(client)s")
        params["client"] = client_id
    if mine or not common.firm_view(conn, actor):
        where.append("""(i.stage_owner = %(me)s OR EXISTS (SELECT 1 FROM matter_members mm WHERE mm.matter_id = i.matter_id
                         AND mm.member_id = %(me)s AND lower(mm.role_on_matter) = 'lead' AND mm.ended_at IS NULL))""")
    rows = conn.execute(f"""SELECT i.*, m.matter_code, m.title AS matter_title, m.client_name, o.name AS stage_owner_name,
                                   (current_date - i.due_on) AS days_overdue
                            FROM invoices i JOIN matters m ON m.matter_id = i.matter_id LEFT JOIN members o ON o.member_id = i.stage_owner
                            WHERE {' AND '.join(where)}
                            ORDER BY CASE WHEN i.stage IN ('sent', 'part_paid') THEN i.due_on END NULLS LAST, i.updated_at DESC
                            LIMIT %(limit)s""", params).fetchall()
    out = []
    for r in rows:
        if not may_see(conn, actor, r):
            continue
        out.append({**r, "stage_label": STAGE_LABEL[r["stage"]], "balance_minor": r["total_minor"] - r["paid_minor"],
                    "days_overdue": r["days_overdue"] if r["stage"] in OPEN_FOR_PAYMENT and r["days_overdue"] is not None else None})
    return out
