#!/usr/bin/env python3
"""Fill every MatterOps workflow with demo data (plan 48), on top of scripts/seed_matter_ops_demo.py.

What it adds, all through the product's own services (permissions, codes, events, audit), acting as real members:
  * billing terms (every arrangement), engagement status, expenses
  * time: today and the past two weeks for the partner and the senior associate, on matters they work on
  * deadlines: limitation dates counted from an order, hearings, filings; one missed, one done
  * invoices at every stage: draft, sent back with a note, partner review, finance review, approved, sent (not yet
    due), part paid, paid, overdue, cancelled, written off; with the reminder rules fired
  * intake: an email, a WhatsApp message, a pasted instruction and a form waiting as drafts; one new client whose name
    is close to an existing one, so the conflict check has something to say
  * unmatched time (pending matters) from the associate

Refuses to run against a database whose name is not --allow, and refuses a second run on the same firm.

    python scripts/seed_matter_ops_workflows.py --firm FIRM-00002 --allow legal_memory_p48
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402
from app.firm import FirmError  # noqa: E402

# (matter, arrangement, terms) for the partner's matters; the associate's two matters follow.
NARRATIVES = {
    "MTR-2026-10001": ["Reviewed draft PPM and side letters", "Call with the fund administrator on KYC", "Marked up the LPA"],
    "MTR-2026-10010": ["Drafted feeder fund term sheet", "Reviewed offshore structure memo", "Call with tax counsel"],
    "MTR-2026-10020": ["Reviewed wage records and the show-cause notice", "Drafted written statement", "Conference with the HR head"],
    "MTR-2026-10023": ["Prepared scheme petition and annexures", "Reviewed creditor meeting notice", "Call with the registrar's office"],
    "MTR-2026-10034": ["Drafted management company shareholder agreement", "Reviewed licence conditions", "Filed incorporation forms"],
    "MTR-2026-10008": ["Reviewed the whistleblower complaint and annexures", "Interview notes: compliance head", "Drafted internal findings memo"],
    "MTR-2026-10030": ["Research on exit mechanics in the JV agreement", "Drafted notice of arbitration", "Call with the nominee arbitrator"],
}
TERMS = {
    "MTR-2026-10001": {"arrangement": "retainer", "retainer_minor": 2500000, "payment_terms_days": 30, "engagement_status": "signed"},
    "MTR-2026-10010": {"arrangement": "hourly", "payment_terms_days": 30, "engagement_status": "signed"},
    "MTR-2026-10020": {"arrangement": "capped", "cap_minor": 4000000, "payment_terms_days": 45, "engagement_status": "signed"},
    "MTR-2026-10023": {"arrangement": "fixed", "fixed_fee_minor": 6500000, "payment_terms_days": 30, "engagement_status": "issued"},
    "MTR-2026-10034": {"arrangement": "hourly", "payment_terms_days": 15, "engagement_status": "signed"},
    "MTR-2026-10008": {"arrangement": "hourly", "payment_terms_days": 30, "engagement_status": "signed"},
    "MTR-2026-10030": {"arrangement": "hourly", "payment_terms_days": 30, "engagement_status": "signed"},
}
DEADLINES = {   # (kind, label, offset_days from today | ("order", days since order, period))
    "MTR-2026-10001": [("filing", "File Form PAS-4 with the registrar", 6), ("deadline", "Respond to investor comments on the LPA", 2)],
    "MTR-2026-10010": [("hearing", "Hearing before the tribunal: directions", 9), ("filing", "File compilation of documents", 4)],
    "MTR-2026-10020": [("limitation", "Appeal against the labour court order", ("order", 22, 30)), ("hearing", "Conciliation meeting", 12)],
    "MTR-2026-10023": [("hearing", "First motion hearing, scheme petition", 5), ("notice", "Publish notice of the creditors' meeting", -3)],
    "MTR-2026-10034": [("filing", "Licence application to the regulator", 14), ("renewal", "Renew the office lease", 40)],
    "MTR-2026-10008": [("limitation", "Reply to the show-cause notice", ("order", 12, 15)), ("deadline", "Findings memo to the board", 3)],
    "MTR-2026-10030": [("hearing", "Procedural meeting with the tribunal", 7), ("filing", "Statement of claim", 21),
                       ("limitation", "Challenge to the interim order", ("order", 50, 60))],
}
INTAKE = [
    ("email", "ritu.menon@brightwater-hydro.example", """Subject: New matter: arbitration against our EPC contractor

Dear Aster Rowe team,

Brightwater Hydro Pvt Ltd needs to start arbitration against Kestrel Civil Works Ltd over delay and defects on our 40 MW
small hydro project in Himachal Pradesh. The EPC contract is dated 12 March 2024 and has an ICC arbitration clause (seat Delhi).
Our claim is around Rs 14 crore plus interest. Could Jonas Berg lead? We would like to sign an engagement letter this week.

Regards,
Ritu Menon, General Counsel"""),
    ("whatsapp", "+91 98100 55512", "Hi Jonas, Keystone Education Trust here. Northbridge has sent a fresh legal notice demanding 38 lakh. "
                                    "Reply due in 10 days. Can we open a separate file for the reply? Same team as the arbitration please."),
    ("text", "", "Instruction from Meridian Pulse Energy Ltd: advise on the termination of the 25 year PPA with the state DISCOM after "
                 "the DISCOM stopped paying. Estimated value Rs 62 crore. Opposite side: Northern State Power Distribution Company. "
                 "Partner: Devon Reeves. Practice area: Electricity."),
    ("form", "", "New client Summit Peak Capitals LLP wants a review of a shareholders' agreement for a portfolio company. "
                 "Value about 8 crore. Please check conflicts, we may already act for a Summit entity."),
]
TODAY = date.today()


def day(offset: int) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--firm", required=True)
    ap.add_argument("--allow", required=True, help="database name this may write to")
    ap.add_argument("--partner", default="MEM-00007")
    ap.add_argument("--associate", default="MEM-00016")
    ap.add_argument("--finance", default="MEM-00010")
    args = ap.parse_args()
    db = settings.database_url.rsplit("/", 1)[-1].split("?")[0]
    if db != args.allow:
        sys.exit(f"refusing: DATABASE_URL points at {db}, not {args.allow}")
    from app.ops import billing, common, intake, invoices, payments, readiness, time as t

    partner, associate, finance = args.partner, args.associate, args.finance
    with use_firm(args.firm), connect() as conn:
        if conn.execute("SELECT 1 FROM matter_deadlines LIMIT 1").fetchone():
            sys.exit("refusing: this firm already has deadlines, so this seed has run")
        who = {m: partner for m in TERMS}
        who.update({"MTR-2026-10008": associate, "MTR-2026-10030": associate})
        lead_of = {r["matter_id"]: r["member_id"] for r in conn.execute(
            "SELECT matter_id, member_id FROM matter_members WHERE matter_id = ANY(%s) AND member_id = ANY(%s) AND ended_at IS NULL",
            (list(TERMS), [partner, associate])).fetchall()}
        # The associate's matters are led by a partner; terms and invoices there are set by whoever may bill.
        billers = {}
        for mid in TERMS:
            leads = common.matter_leads(conn, mid)
            billers[mid] = leads[0] if leads else partner

        # 1. terms, expenses, time, deadlines
        for mid, terms in TERMS.items():
            try:
                billing.set_terms(conn, finance, mid, terms)
            except FirmError as exc:
                print("terms", mid, exc.detail)
            who_records = [lead_of.get(mid, who[mid])]
            for k, narrative in enumerate(NARRATIVES[mid]):
                for offset in ([0] if k == 0 else [-(k * 4 + 1)]):
                    for person in who_records:
                        t.record(conn, person, {"matter_id": mid, "minutes": [90, 120, 60, 150][k % 4], "narrative": narrative,
                                                "work_date": day(offset)})
            for offset, narrative in ((-9, "Conference with counsel"), (-12, "Reviewed correspondence and updated the chronology")):
                t.record(conn, who_records[0], {"matter_id": mid, "minutes": 75, "narrative": narrative, "work_date": day(offset)})
            try:
                billing.add_expense(conn, who_records[0], mid, {"description": "Court fee and certified copies", "amount_minor": 1850000,
                                                                  "incurred_on": day(-6)})
            except FirmError as exc:
                print("expense", mid, exc.detail)
            for kind, label, when in DEADLINES[mid]:
                try:
                    if isinstance(when, tuple):
                        row = readiness.add_deadline(conn, billers[mid], mid, {"kind": kind, "label": label,
                                                                                 "from_date": day(-when[1]), "period_days": when[2]})
                    else:
                        row = readiness.add_deadline(conn, billers[mid], mid, {"kind": kind, "label": label, "due_on": day(when)})
                    print("deadline", mid, kind, row["due_on"])
                except FirmError as exc:
                    print("deadline", mid, exc.detail)
        # one finished date, so the done state shows
        done = conn.execute("SELECT deadline_id, matter_id FROM matter_deadlines WHERE kind = 'filing' ORDER BY due_on LIMIT 1").fetchone()
        if done:
            readiness.complete_deadline(conn, billers[done["matter_id"]], done["deadline_id"], True)

        # 2. unmatched time from the associate (pending matters waiting to be opened)
        clients = conn.execute("SELECT client_id, name FROM clients WHERE status = 'active' AND merged_into IS NULL ORDER BY client_id LIMIT 6").fetchall()
        for i, label in enumerate(["Brightwater Hydro: first call and document review", "Kestrel dispute: early case assessment"]):
            try:
                p = t.create_pending(conn, associate, {"label": label, "client_id": clients[i]["client_id"]})
                t.record(conn, associate, {"pending_id": p["pending_id"], "minutes": [120, 45][i],
                                           "narrative": "Initial reading before the matter was opened", "work_date": day(-1 - i)})
            except FirmError as exc:
                print("pending", exc.detail)

        # 3. invoices at every stage
        plan = [("MTR-2026-10010", "paid"), ("MTR-2026-10001", "part_paid"), ("MTR-2026-10020", "overdue"), ("MTR-2026-10023", "finance_review"),
                ("MTR-2026-10034", "sent_returned"), ("MTR-2026-10008", "partner_review"), ("MTR-2026-10030", "draft")]
        for mid, goal in plan:
            lead = billers[mid]
            try:
                inv = invoices.draft(conn, lead, mid, {})
            except FirmError as exc:
                print("no invoice", mid, exc.detail)
                continue
            iid = inv["invoice_id"]
            steps = {"draft": [], "partner_review": [(lead, "submit")], "finance_review": [(lead, "submit"), (lead, "approve")],
                     "sent_returned": [(lead, "submit"), (lead, "send_back", "Please split the research time from the drafting time.")]
                     }.get(goal, [(lead, "submit"), (lead, "approve"), (finance, "approve"), (finance, "send")])
            for step in steps:
                invoices.transition(conn, step[0], iid, step[1], *(step[2:] if len(step) > 2 else ()))
            if goal == "paid":
                payments.record_payment(conn, finance, iid, {"method": "bank_transfer", "reference": "UTR" + iid[-8:]})
            elif goal == "part_paid":
                total = conn.execute("SELECT total_minor FROM invoices WHERE invoice_id = %s", (iid,)).fetchone()["total_minor"]
                payments.record_payment(conn, finance, iid, {"amount_minor": total // 3, "method": "upi"})
            elif goal == "overdue":
                conn.execute("UPDATE invoices SET issued_on = current_date - 55, due_on = current_date - 10 WHERE invoice_id = %s", (iid,))
                conn.commit()
            print("invoice", iid, goal)
        # a cancelled and a written-off bill, on matters from the first seed
        for mid, goal in (("MTR-2026-10139", "cancelled"), ("MTR-2026-10140", "written_off")):
            leads = common.matter_leads(conn, mid)
            if not leads:
                continue
            lead = leads[0]
            try:
                t.record(conn, lead, {"matter_id": mid, "minutes": 60, "narrative": "Preliminary review", "work_date": day(-20)})
                iid = invoices.draft(conn, lead, mid, {})["invoice_id"]
                if goal == "cancelled":
                    invoices.transition(conn, lead, iid, "cancel", "Raised on the wrong matter")
                else:
                    for who_, act in ((lead, "submit"), (lead, "approve"), (finance, "approve"), (finance, "send")):
                        invoices.transition(conn, who_, iid, act)
                    invoices.transition(conn, finance, iid, "write_off", "Client insolvent; partner agreed to write off")
                print("invoice", iid, goal)
            except FirmError as exc:
                print("skip", mid, goal, exc.detail)

        # 4. intake waiting on the partner
        for source, sender, text in INTAKE:
            try:
                d = intake.create_draft(conn, partner, text, source, sender)
                print("intake", source, d["draft_id"])
            except FirmError as exc:
                print("intake", source, exc.detail)

        print("reminders", payments.run_reminders(conn))


if __name__ == "__main__":
    main()
