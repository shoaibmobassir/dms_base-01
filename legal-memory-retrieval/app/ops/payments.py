"""Payments, the receivables checklist, reminders/escalation and client payment behaviour (plan 48, 2.5–2.7)."""
from __future__ import annotations

from datetime import date

from app import access
from app.audit import events as audit
from app.firm import FirmError, db_today, emit, guard, new_id, one
from app.ops import common
from app.ops.invoices import OPEN_FOR_PAYMENT, STAGE_LABEL, _log, _require_see

METHODS = ("bank_transfer", "cheque", "upi", "card", "cash", "tds_adjustment", "other")


def _require_finance(conn, actor: str | None) -> None:
    if not access.has_permission(conn, actor, "finance.manage"):
        raise FirmError(403, "Only finance records payments")


@guard
def record_payment(conn, actor: str | None, invoice_id: str, data: dict) -> dict:
    """Record money received; a full payment ticks the invoice off as paid (the checklist)."""
    _require_finance(conn, actor)
    inv = one(conn, "SELECT * FROM invoices WHERE invoice_id = %s FOR UPDATE", (invoice_id,))
    if inv is None:
        raise FirmError(404, "Invoice not found")
    _require_see(conn, actor, inv)
    if inv["stage"] not in OPEN_FOR_PAYMENT:
        raise FirmError(409, f"The invoice is {STAGE_LABEL[inv['stage']].lower()}; payments are recorded on sent invoices")
    balance = inv["total_minor"] - inv["paid_minor"]
    amount = data.get("amount_minor", balance)
    amount = common.money(amount, "amount_minor")
    if amount <= 0 or amount > balance:
        raise FirmError(422, f"amount_minor: between 1 and the balance ({balance})")
    method = data.get("method") or "bank_transfer"
    if method not in METHODS:
        raise FirmError(422, f"method: one of {', '.join(METHODS)}")
    pid = new_id("PAY")
    received = common.as_date(data.get("received_on") or db_today(conn), "received_on")
    conn.execute("""INSERT INTO payments (payment_id, invoice_id, received_on, amount_minor, method, reference, recorded_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                 (pid, invoice_id, received, amount, method, str(data.get("reference") or "")[:200], actor))
    paid = inv["paid_minor"] + amount
    stage = "paid" if paid >= inv["total_minor"] else "part_paid"
    conn.execute("UPDATE invoices SET paid_minor = %s, stage = %s, row_version = row_version + 1, updated_at = now() WHERE invoice_id = %s",
                 (paid, stage, invoice_id))
    if stage != inv["stage"]:
        _log(conn, invoice_id, inv["stage"], stage, actor, f"Payment {pid}")
    m = one(conn, "SELECT matter_code FROM matters WHERE matter_id = %s", (inv["matter_id"],))
    for lead in common.matter_leads(conn, inv["matter_id"]):
        if lead != actor:
            common.notify(conn, lead, "payment.received",
                          f"{'Paid in full' if stage == 'paid' else 'Part payment'}: {inv['invoice_number']} ({m['matter_code']})",
                          "", f"/billing/invoices/{invoice_id}", "invoice", invoice_id)
    emit(conn, "ops.payment.recorded", "invoice", invoice_id, actor=actor, matter_id=inv["matter_id"],
         payload={"amount_minor": amount, "stage": stage})
    conn.commit()
    audit.record("ops.payment.record", member_id=actor, object_type="invoice", object_id=invoice_id, matter_id=inv["matter_id"],
                 detail={"payment_id": pid, "amount_minor": amount, "method": method, "stage": stage})
    from app.ops.invoices import view

    return view(conn, actor, invoice_id)


def _bucket(days: int | None) -> str:
    if days is None or days <= 0:
        return "current"
    return "1-30" if days <= 30 else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"


def receivables(conn, actor: str | None, *, mine: bool = False) -> dict:
    """Outstanding invoices as a checklist (due soonest first) with aging buckets and totals by currency."""
    everyone = common.firm_view(conn, actor) and not mine
    rows = conn.execute(
        f"""SELECT i.invoice_id, i.invoice_number, i.matter_id, i.client_id, i.currency, i.total_minor, i.paid_minor, i.stage,
                   i.issued_on, i.due_on, (current_date - i.due_on) AS days_overdue, m.matter_code, m.title AS matter_title,
                   m.client_name
            FROM invoices i JOIN matters m ON m.matter_id = i.matter_id
            WHERE i.stage IN ('sent', 'part_paid')
              {'' if everyone else '''AND EXISTS (SELECT 1 FROM matter_members mm WHERE mm.matter_id = i.matter_id AND mm.member_id = %(me)s
                                                 AND lower(mm.role_on_matter) = 'lead' AND mm.ended_at IS NULL)'''}
            ORDER BY i.due_on NULLS LAST""", {"me": actor}).fetchall()
    items, totals, aging = [], {}, {}
    for r in rows:
        if common.screened(conn, actor, r["matter_id"]) or (not everyone and common.level(conn, actor, r["matter_id"]) != "manage"):
            continue
        bal = r["total_minor"] - r["paid_minor"]
        d = r["days_overdue"]
        item = {**r, "balance_minor": bal, "bucket": _bucket(d), "overdue": bool(d and d > 0),
                "due_in_days": (-d if d is not None and d <= 0 else None)}
        items.append(item)
        totals[r["currency"]] = totals.get(r["currency"], 0) + bal
        aging.setdefault(r["currency"], {}).setdefault(item["bucket"], 0)
        aging[r["currency"]][item["bucket"]] += bal
    overdue = {}
    for it in items:
        if it["overdue"]:
            overdue[it["currency"]] = overdue.get(it["currency"], 0) + it["balance_minor"]
    return {"items": items, "outstanding_by_currency": totals, "overdue_by_currency": overdue, "aging": aging,
            "scope": "firm" if everyone else "mine"}


def client_behaviour(conn, actor: str | None, client_id: str) -> dict:
    """Average days to pay, average delay, invoices raised/paid, outstanding (doc §6.3). Finance or a relationship lead."""
    leads_any = one(conn, """SELECT 1 AS ok FROM matter_members mm JOIN matters m ON m.matter_id = mm.matter_id
                             WHERE m.client_id = %s AND mm.member_id = %s AND lower(mm.role_on_matter) = 'lead'""", (client_id, actor))
    if not (common.firm_view(conn, actor) or leads_any):
        raise FirmError(403, "Payment behaviour is for finance and the client's relationship partners")
    # A relationship lead without the firm view sees the bills on matters they lead: the same rows as the client's
    # invoice list, so the summary never counts bills the page cannot show.
    scope = "" if common.firm_view(conn, actor) else (
        " AND EXISTS (SELECT 1 FROM matter_members mm WHERE mm.matter_id = i.matter_id AND mm.member_id = %(me)s"
        " AND lower(mm.role_on_matter) = 'lead' AND mm.ended_at IS NULL)")
    r = one(conn, """
        WITH inv AS (SELECT i.*, (SELECT max(p.received_on) FROM payments p WHERE p.invoice_id = i.invoice_id) AS last_paid
                     FROM invoices i WHERE i.client_id = %(client)s AND i.stage NOT IN ('draft', 'partner_review', 'finance_review', 'approved', 'cancelled')"""
        + scope + """)
        SELECT count(*) AS raised,
               count(*) FILTER (WHERE stage = 'paid') AS paid,
               round(avg(last_paid - issued_on) FILTER (WHERE stage = 'paid'))::int AS avg_days_to_pay,
               round(avg(greatest(0, last_paid - due_on)) FILTER (WHERE stage = 'paid'))::int AS avg_delay_days,
               coalesce(sum(total_minor - paid_minor) FILTER (WHERE stage IN ('sent', 'part_paid')), 0)::bigint AS outstanding_minor,
               coalesce(sum(total_minor - paid_minor) FILTER (WHERE stage IN ('sent', 'part_paid') AND due_on < current_date), 0)::bigint AS overdue_minor,
               coalesce(sum(fees_minor + expenses_minor - discount_minor) FILTER (WHERE issued_on >= date_trunc('year', current_date)), 0)::bigint AS billed_this_year_minor,
               max(currency) AS currency
        FROM inv""", {"client": client_id, "me": actor})
    return dict(r, client_id=client_id)


# ── reminders and escalation (run by the jobs loop) ─────────────────────────

def _client_email(conn, inv: dict, days_overdue: int) -> tuple[str, str, str]:
    """A polite, factual reminder filled from the matter and invoice; finance/partner approves before it goes."""
    c = one(conn, "SELECT name, billing_email, billing_contact FROM clients WHERE client_id = %s", (inv["client_id"],)) or {}
    m = one(conn, "SELECT matter_code, title FROM matters WHERE matter_id = %s", (inv["matter_id"],))
    firm = (one(conn, "SELECT name FROM firms WHERE firm_id = current_firm_id()") or {}).get("name", "")
    amount = f"{inv['currency']} {(inv['total_minor'] - inv['paid_minor']) / 100:,.2f}"
    subject = f"Payment reminder: invoice {inv['invoice_number']} ({m['matter_code']})"
    body = (f"Dear {c.get('billing_contact') or c.get('name') or 'Sir/Madam'},\n\n"
            f"Our records show that invoice {inv['invoice_number']} dated {inv['issued_on']:%d %B %Y} for {m['title']} "
            f"({m['matter_code']}) remains unpaid. The outstanding balance is {amount}, which fell due on {inv['due_on']:%d %B %Y} "
            f"({days_overdue} days ago).\n\nWe would be grateful if you could arrange payment, or let us know if there is anything "
            f"we can clarify. If payment has already been made, please accept our thanks and disregard this note.\n\n"
            f"With regards,\nAccounts, {firm}")
    return c.get("billing_email") or "", subject, body


def run_reminders(conn, today: date | None = None) -> dict:
    """Fire every active rule once per invoice: notifications to finance/partners, client email drafts for approval."""
    today = today or date.fromisoformat(db_today(conn))
    fired = {"finance": 0, "partner": 0, "client_draft": 0}
    rules = conn.execute("SELECT * FROM reminder_rules WHERE active AND firm_id = current_firm_id()").fetchall()
    invoices = conn.execute("SELECT * FROM invoices WHERE stage IN ('sent', 'part_paid') AND due_on IS NOT NULL").fetchall()
    for rule in rules:
        for inv in invoices:
            delta = (today - inv["due_on"]).days
            # before_due N: from N days before the due date up to the due date. after_due N: N or more days late.
            due = -rule["days"] <= delta <= 0 if rule["trigger"] == "before_due" else delta >= rule["days"]
            if not due:
                continue
            took = one(conn, """INSERT INTO reminder_log (rule_id, invoice_id) VALUES (%s, %s)
                               ON CONFLICT DO NOTHING RETURNING rule_id""", (rule["rule_id"], inv["invoice_id"]))
            if not took:
                continue
            m = one(conn, "SELECT matter_code, client_name FROM matters WHERE matter_id = %s", (inv["matter_id"],))
            when = f"due in {-delta} days" if delta < 0 else ("due today" if delta == 0 else f"{delta} days overdue")
            title = f"Invoice {inv['invoice_number']} ({m['client_name']}, {m['matter_code']}) is {when}"
            link = f"/billing/invoices/{inv['invoice_id']}"
            if rule["notify"] == "finance":
                for p in common.finance_people(conn):
                    common.notify(conn, p, "reminder.finance", title, "", link, "invoice", inv["invoice_id"])
            elif rule["notify"] == "partner":
                for p in common.matter_leads(conn, inv["matter_id"]):
                    common.notify(conn, p, "reminder.partner", f"{m['client_name']} has not cleared {inv['invoice_number']}",
                                  title, link, "invoice", inv["invoice_id"])
            else:
                to, subject, body = _client_email(conn, inv, max(delta, 0))
                did = new_id("CED")
                conn.execute("""INSERT INTO client_email_drafts (draft_id, invoice_id, client_id, to_email, subject, body, reason)
                                VALUES (%s, %s, %s, %s, %s, %s, %s)""", (did, inv["invoice_id"], inv["client_id"], to, subject, body, rule["name"]))
                for p in common.finance_people(conn) + common.matter_leads(conn, inv["matter_id"]):
                    common.notify(conn, p, "reminder.client_draft", f"Client reminder ready to approve: {inv['invoice_number']}",
                                  title, "/billing/reminders", "client_email_draft", did)
            fired[rule["notify"]] += 1
            emit(conn, "ops.reminder.fired", "invoice", inv["invoice_id"], actor=None, matter_id=inv["matter_id"],
                 payload={"rule": rule["rule_id"], "notify": rule["notify"]})
    conn.commit()
    return fired


def list_email_drafts(conn, actor: str | None, status: str = "draft") -> list[dict]:
    rows = conn.execute("""SELECT d.*, i.invoice_number, i.matter_id FROM client_email_drafts d LEFT JOIN invoices i ON i.invoice_id = d.invoice_id
                           WHERE d.status = %s ORDER BY d.created_at DESC""", (status,)).fetchall()
    return [r for r in rows if common.firm_view(conn, actor) or (r["matter_id"] and common.level(conn, actor, r["matter_id"]) == "manage")]


@guard
def decide_email_draft(conn, actor: str | None, draft_id: str, decision: str, subject: str | None = None,
                       body: str | None = None, to_email: str | None = None) -> dict:
    """Approve (and send if mail is configured), or discard. Nothing reaches a client without this click."""
    d = one(conn, """SELECT d.*, i.matter_id FROM client_email_drafts d LEFT JOIN invoices i ON i.invoice_id = d.invoice_id
                     WHERE d.draft_id = %s""", (draft_id,))
    if d is None:
        raise FirmError(404, "Draft not found")
    if not (access.has_permission(conn, actor, "finance.manage") or (d["matter_id"] and common.level(conn, actor, d["matter_id"]) == "manage")):
        raise FirmError(403, "Finance or the matter's lead approves client emails")
    if d["status"] != "draft":
        raise FirmError(409, f"Already {d['status']}")
    if decision not in ("approve", "discard"):
        raise FirmError(422, "decision: approve or discard")
    subject = (subject or d["subject"])[:300]
    body = (body or d["body"])[:20000]
    to = (to_email if to_email is not None else d["to_email"]).strip()
    status = "discarded"
    if decision == "approve":
        if "@" not in to:
            raise FirmError(422, "Add the client's billing email first")
        status = "sent" if _send_mail(to, subject, body) else "approved"
    conn.execute("""UPDATE client_email_drafts SET status = %s, subject = %s, body = %s, to_email = %s, decided_by = %s, decided_at = now()
                    WHERE draft_id = %s""", (status, subject, body, to, actor, draft_id))
    emit(conn, "ops.reminder.decided", "client_email_draft", draft_id, actor=actor, matter_id=d["matter_id"], payload={"status": status})
    conn.commit()
    audit.record("ops.client_email." + decision, member_id=actor, object_type="client_email_draft", object_id=draft_id,
                 matter_id=d["matter_id"], detail={"to": to, "status": status})
    return one(conn, "SELECT * FROM client_email_drafts WHERE draft_id = %s", (draft_id,))


def _send_mail(to: str, subject: str, body: str) -> bool:
    """Send through the deployment's SMTP relay when one is configured (SMTP_HOST); otherwise leave it approved for a
    person to send from their own mail client. Returns True only when the relay accepted it."""
    import os
    import smtplib
    from email.message import EmailMessage

    host = os.environ.get("SMTP_HOST")
    if not host:
        return False
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM", "accounts@localhost")
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587")), timeout=20) as s:
            if os.environ.get("SMTP_STARTTLS", "1") == "1":
                s.starttls()
            if os.environ.get("SMTP_USER"):
                s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
            s.send_message(msg)
        return True
    except (OSError, smtplib.SMTPException):
        return False


def list_rules(conn) -> list[dict]:
    return conn.execute("SELECT * FROM reminder_rules ORDER BY trigger DESC, days").fetchall()


@guard
def set_rule(conn, actor: str | None, data: dict) -> dict:
    _require_finance(conn, actor)
    if data.get("trigger") not in ("before_due", "after_due") or data.get("notify") not in ("finance", "partner", "client_draft"):
        raise FirmError(422, "trigger: before_due|after_due; notify: finance|partner|client_draft")
    days = data.get("days")
    if not isinstance(days, int) or not 0 <= days <= 365:
        raise FirmError(422, "days: 0 to 365")
    rid = data.get("rule_id") or new_id("RR")
    conn.execute("""INSERT INTO reminder_rules (rule_id, name, trigger, days, notify, active) VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (rule_id) DO UPDATE SET name = EXCLUDED.name, trigger = EXCLUDED.trigger, days = EXCLUDED.days,
                                                       notify = EXCLUDED.notify, active = EXCLUDED.active""",
                 (rid, str(data.get("name") or "")[:120] or f"{data['trigger']} {days}", data["trigger"], days, data["notify"],
                  bool(data.get("active", True))))
    conn.commit()
    audit.record("ops.reminder_rule.set", member_id=actor, object_type="reminder_rule", object_id=rid, detail=data)
    return one(conn, "SELECT * FROM reminder_rules WHERE rule_id = %s", (rid,))
