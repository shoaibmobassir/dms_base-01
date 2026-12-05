#!/usr/bin/env python3
"""Seed MatterOps demo data for one firm (plan 48): rates, a pending matter with time, matters opened through quick open,
time from the team, invoices at every approval stage, payments, an overdue invoice with its reminders.

Everything goes through the product's own services (permissions, codes, events, audit), acting as real members.
Refuses to run against a database whose name is not in --allow (never the shared one by accident).

    python scripts/seed_matter_ops_demo.py --firm FIRM-00002 --allow legal_memory_p48
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402
from app.firm import FirmError  # noqa: E402

RATES = {"Partner": (2500000, 700000), "Counsel": (1800000, 500000), "Senior Associate": (1500000, 400000),
         "Associate": (800000, 220000), "Junior": (500000, 150000), "Paralegal": (300000, 100000)}
NARRATIVES = ["Reviewed tariff order and prepared issues list", "Drafted reply to show-cause notice", "Call with client on strategy",
              "Research on limitation under section 125", "Revised grounds of appeal", "Prepared list of dates and synopsis",
              "Conference with counsel", "Reviewed PPA termination clauses", "Drafted written submissions", "Prepared compilation of documents"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--firm", required=True)
    ap.add_argument("--allow", required=True, help="database name this may write to")
    ap.add_argument("--seed", type=int, default=48)
    args = ap.parse_args()
    db = settings.database_url.rsplit("/", 1)[-1].split("?")[0]
    if db != args.allow:
        sys.exit(f"refusing: DATABASE_URL points at {db}, not {args.allow}")
    rng = random.Random(args.seed)
    from app.ops import billing, intake, invoices, payments, time as t

    with use_firm(args.firm), connect() as conn:
        people = conn.execute("""SELECT m.member_id, m.name, m.role, array_agg(mr.role_key) AS roles FROM members m
                                 JOIN member_roles mr USING (member_id) WHERE m.active AND NOT coalesce(m.is_service, false)
                                 AND m.name NOT ILIKE '%%demo%%' AND m.name NOT ILIKE 'e2e%%' AND m.name NOT ILIKE '%%owner%%'
                                 GROUP BY 1, 2, 3 ORDER BY 1""").fetchall()
        partners = [p for p in people if "partner" in p["roles"]]
        associates = [p for p in people if "fee_earner" in p["roles"]]
        admin = conn.execute("""SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'firm_admin'
                                AND m.active ORDER BY (m.name ILIKE '%%owner%%') DESC LIMIT 1""").fetchone()["member_id"]
        fin = conn.execute("SELECT member_id FROM member_roles WHERE role_key = 'finance' LIMIT 1").fetchone()
        finance = fin["member_id"] if fin else admin
        if not fin:   # make one paralegal/staff member Finance so invoices have a finance reviewer
            cand = next((p for p in people if "partner" not in p["roles"] and "fee_earner" not in p["roles"]), None)
            if cand:
                conn.execute("INSERT INTO member_roles (member_id, role_key, granted_by) VALUES (%s, 'finance', 'seed48') ON CONFLICT DO NOTHING",
                             (cand["member_id"],))
                conn.commit()
                finance = cand["member_id"]
        for sen, (rate, cost) in RATES.items():
            billing.set_rate(conn, finance, {"seniority": sen, "currency": "INR", "hourly_minor": rate, "cost_hourly_minor": cost})
        clients = conn.execute("SELECT client_id, name FROM clients WHERE status = 'active' AND merged_into IS NULL ORDER BY client_id LIMIT 8").fetchall()
        print(f"{len(partners)} partners, {len(associates)} associates, finance {finance}, {len(clients)} clients")

        opened = []
        plans = [("hourly", None), ("fixed", 1200000), ("capped", 1500000), ("retainer", 500000), ("hourly", None), ("milestone", None)]
        for i, (arr, amount) in enumerate(plans):
            lead = partners[i % len(partners)]
            team = rng.sample(associates, k=min(2, len(associates)))
            c = clients[i % len(clients)]
            pending = t.create_pending(conn, team[0]["member_id"], {"label": f"{c['name']} – new instruction {i + 1}", "client_id": c["client_id"]})
            t.record(conn, team[0]["member_id"], {"pending_id": pending["pending_id"], "minutes": rng.choice([90, 120, 180]),
                                                  "narrative": "Initial review before the matter was opened"})
            try:
                r = intake.quick_open(conn, lead["member_id"], {
                    "client_id": c["client_id"], "title": rng.choice(["DISCOM tariff dispute", "PPA termination arbitration", "Writ against CERC order",
                                                                      "Share purchase advice", "Regulatory compliance review", "Transmission charges appeal"]) + f" ({i + 1})",
                    "practice_area": rng.choice(["Electricity", "Arbitration", "Corporate", "Regulatory"]),
                    "team": [{"member_id": a["member_id"], "role": "Associate"} for a in team],
                    "billing": {"arrangement": arr, "amount": amount}})
            except FirmError as exc:
                print("skip", c["name"], exc.detail)
                continue
            mid = r["matter_id"]
            t.convert(conn, lead["member_id"], pending["pending_id"], mid)
            if arr == "milestone":
                for label, amt in (("Filing", 30000000), ("First hearing", 20000000), ("Final arguments", 50000000)):
                    billing.add_milestone(conn, lead["member_id"], mid, {"label": label, "amount_minor": amt})
            conn.execute("UPDATE matter_billing SET engagement_status = %s WHERE matter_id = %s", (rng.choice(["signed", "issued", "none"]), mid))
            conn.commit()
            for _ in range(rng.randint(6, 14)):
                who = rng.choice(team + [lead])
                t.record(conn, who["member_id"], {"matter_id": mid, "minutes": rng.choice([30, 60, 90, 120, 180, 240]),
                                                  "narrative": rng.choice(NARRATIVES),
                                                  "work_date": conn.execute("SELECT (current_date - %s)::text AS d", (rng.randint(0, 50),)).fetchone()["d"]})
            opened.append((mid, lead["member_id"], arr))
            print("opened", r["matter_code"], arr)

        # invoices at different stages
        targets = ["paid", "part_paid", "overdue", "finance_review", "partner_review", "draft"]
        for (mid, lead, arr), goal in zip(opened, targets):
            if arr == "milestone":
                ms = conn.execute("SELECT milestone_id FROM matter_milestones WHERE matter_id = %s ORDER BY sort_order LIMIT 1", (mid,)).fetchone()
                billing.reach_milestone(conn, lead, mid, ms["milestone_id"])
            try:
                inv = invoices.draft(conn, lead, mid, {})
            except FirmError as exc:
                print("no invoice", mid, exc.detail)
                continue
            iid = inv["invoice_id"]
            steps = {"draft": [], "partner_review": [(lead, "submit")], "finance_review": [(lead, "submit"), (lead, "approve")]}.get(
                goal, [(lead, "submit"), (lead, "approve"), (finance, "approve"), (finance, "send")])
            for who, action in steps:
                invoices.transition(conn, who, iid, action)
            if goal == "paid":
                payments.record_payment(conn, finance, iid, {"method": "bank_transfer", "reference": "UTR" + str(rng.randint(10**9, 10**10))})
            elif goal == "part_paid":
                total = conn.execute("SELECT total_minor FROM invoices WHERE invoice_id = %s", (iid,)).fetchone()["total_minor"]
                payments.record_payment(conn, finance, iid, {"amount_minor": total // 2, "method": "upi"})
            elif goal == "overdue":
                conn.execute("UPDATE invoices SET issued_on = current_date - 50, due_on = current_date - 20 WHERE invoice_id = %s", (iid,))
                conn.commit()
            print("invoice", iid, goal)
        print("reminders", payments.run_reminders(conn))


if __name__ == "__main__":
    main()
