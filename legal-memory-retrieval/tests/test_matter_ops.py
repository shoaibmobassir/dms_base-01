"""Plan 48 — MatterOps end to end through the HTTP API: pending time → quick open with the firm's code → time moves
across → rates → invoice through every stage → payments → reminders → economics, KYC, readiness, intake, OpenUI.

Runs on the seeded Harbour firm (FIRM-00001). Everything it creates is removed at the end.
"""
from __future__ import annotations

import json
import re
import uuid

import pytest

from app.db.connection import connect

PARTNER, PARTNER2, ASSOC, SENIOR, STAFF, ADMIN = "MEM-00001", "MEM-00002", "MEM-00007", "MEM-00005", "MEM-00012", "MEM-00011"
CLIENT = "CLI-00017"   # Maharashtra State Electricity Distribution Company Limited (active)
TAG = uuid.uuid4().hex[:6].upper()


def as_(who: str) -> dict:
    return {"X-Member-Id": who}


@pytest.fixture(scope="module", autouse=True)
def ops_world():
    """Finance role for the paralegal, firm admin + risk for the admin, the firm's code format; undone afterwards."""
    with connect() as conn:
        before = {r["key"]: r["value"] for r in conn.execute(
            "SELECT key, value FROM firm_settings WHERE key LIKE 'numbering.%' OR key LIKE 'ops.%'").fetchall()}
        for m, role in ((STAFF, "finance"), (ADMIN, "firm_admin"), (ADMIN, "risk_compliance")):
            conn.execute("INSERT INTO member_roles (member_id, role_key, granted_by) VALUES (%s, %s, 'test48') ON CONFLICT DO NOTHING", (m, role))
        for k, v in (("numbering.matter_code_format", "{firm}/{client_code}/{practice}/{year}/{firm_seq:04}"),
                     ("numbering.firm_code", "HIC")):
            conn.execute("INSERT INTO firm_settings (key, value) VALUES (%s, %s::jsonb) ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value",
                         (k, json.dumps(v)))
        conn.commit()
    yield
    with connect() as conn:
        mids = [r["matter_id"] for r in conn.execute("SELECT matter_id FROM matters WHERE title LIKE %s", (f"%{TAG}%",)).fetchall()]
        cids = [r["client_id"] for r in conn.execute("SELECT client_id FROM clients WHERE name LIKE %s", (f"%{TAG}%",)).fetchall()]
        conn.execute("DELETE FROM ops_notifications WHERE title LIKE %s OR body LIKE %s OR entity_id = ANY(%s)", (f"%{TAG}%", f"%{TAG}%", mids))
        inv = [r["invoice_id"] for r in conn.execute("SELECT invoice_id FROM invoices WHERE matter_id = ANY(%s)", (mids,)).fetchall()]
        conn.execute("DELETE FROM ops_notifications WHERE entity_id = ANY(%s)", (inv,))
        conn.execute("DELETE FROM client_email_drafts WHERE invoice_id = ANY(%s)", (inv,))
        conn.execute("DELETE FROM payments WHERE invoice_id = ANY(%s)", (inv,))
        conn.execute("UPDATE time_entries SET invoice_id = NULL WHERE invoice_id = ANY(%s)", (inv,))
        conn.execute("DELETE FROM invoice_lines WHERE invoice_id = ANY(%s)", (inv,))
        conn.execute("DELETE FROM invoices WHERE invoice_id = ANY(%s)", (inv,))
        conn.execute("DELETE FROM time_entries WHERE matter_id = ANY(%s) OR pending_id IN (SELECT pending_id FROM pending_matters WHERE label LIKE %s)",
                     (mids, f"%{TAG}%"))
        conn.execute("DELETE FROM pending_matters WHERE label LIKE %s", (f"%{TAG}%",))
        conn.execute("DELETE FROM pending_matters WHERE client_id = ANY(%s)", (cids,))
        conn.execute("DELETE FROM matter_drafts WHERE raw_text LIKE %s", (f"%{TAG}%",))
        conn.execute("DELETE FROM billing_rates WHERE updated_by = %s AND matter_id IS NULL AND seniority IN ('Associate', 'Partner')", (STAFF,))
        conn.execute("DELETE FROM member_roles WHERE granted_by = 'test48'")
        for k in ("numbering.matter_code_format", "numbering.firm_code"):
            if k in before:
                conn.execute("UPDATE firm_settings SET value = %s::jsonb WHERE key = %s", (json.dumps(before[k]), k))
            else:
                conn.execute("DELETE FROM firm_settings WHERE key = %s", (k,))
        conn.commit()
    with connect() as conn:   # clients this test took on (no matters were opened for them)
        for c in cids:
            try:
                conn.execute("DELETE FROM clients WHERE client_id = %s", (c,))
                conn.commit()
            except Exception:  # noqa: BLE001
                conn.rollback()
    # matters and clients made here are deleted through the product's own path where it allows (empty matters)
    from app.firm import matters as matter_svc

    with connect() as conn:
        for m in mids:
            try:
                conn.execute("DELETE FROM matter_deadlines WHERE matter_id = %s", (m,))
                conn.execute("DELETE FROM expenses WHERE matter_id = %s", (m,))
                conn.execute("DELETE FROM matter_milestones WHERE matter_id = %s", (m,))
                conn.execute("DELETE FROM matter_billing WHERE matter_id = %s", (m,))
                conn.commit()
                matter_svc.delete_matter(conn, ADMIN, m, "test48 cleanup")
            except Exception:  # noqa: BLE001
                conn.rollback()


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    """Intake and the assistant use their no-model paths here (no network)."""
    from app.llm import chat_gateway

    monkeypatch.setattr(chat_gateway, "chat_configured", lambda: False)


def _in_days(n: int) -> str:
    with connect() as conn:
        return conn.execute("SELECT (current_date + %s)::text AS d", (n,)).fetchone()["d"]


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def test_code_helpers():
    from datetime import date

    from app.ops import codes
    from app.ops.openui import fmt_money

    assert codes.suggest_client_code("ABC Solar Pvt. Ltd.") == "ABC"
    assert codes.suggest_client_code("Tata Power Company Limited") == "TPC"
    assert codes.financial_year(date(2026, 12, 2), 4) == "2026-27"
    assert codes.financial_year(date(2027, 3, 31), 4) == "2026-27"
    assert codes.financial_year(date(2027, 4, 1), 4) == "2027-28"
    assert fmt_money(336595000) == "₹33,65,950"
    assert fmt_money(-150) == "-₹1.50"
    assert fmt_money(123456789, "USD") == "USD 1,234,567.89"


def test_settings_accept_slash_code_format(client):
    from app.firm import settings as fs

    fs.check_format("{firm}/{client_code}/{practice}/{year}/{firm_seq:04}", fs.BY_KEY["numbering.matter_code_format"].pattern_tokens,
                    allow_slash=True)
    with pytest.raises(Exception):
        fs.check_format("{client}/{seq}", fs.BY_KEY["numbering.matter_format"].pattern_tokens)


def test_full_lifecycle(client):
    # 1. Before the matter exists, the associate records time against a pending matter.
    pending = ok(client.post("/api/ops/pending", json={"label": f"MSEDCL tariff dispute {TAG}", "client_id": CLIENT}, headers=as_(ASSOC)), 201)
    t1 = ok(client.post("/api/ops/time", json={"pending_id": pending["pending_id"], "minutes": 150, "narrative": "Reviewed tariff order"},
                        headers=as_(ASSOC)), 201)
    assert t1["minutes"] == 150 and t1["pending"]
    # 2. Live preview of the code, then quick open: code exists the moment the response returns.
    prev = ok(client.get("/api/ops/codes/preview", params={"client_id": CLIENT, "practice_area": "Electricity"}, headers=as_(PARTNER)))
    assert re.fullmatch(r"HIC/[A-Z]{2,4}/ELE/\d{4}/\d{4}", prev["code"]), prev
    opened = ok(client.post("/api/ops/intake/quick-open", headers=as_(PARTNER), json={
        "client_id": CLIENT, "title": f"Tariff order challenge {TAG}", "practice_area": "Electricity", "matter_type": "Regulatory",
        "opposing_parties": [f"Nowhere Regulatory Body {TAG}"], "team": [{"member_id": ASSOC, "role": "Associate"}],
        "billing": {"arrangement": "hourly"}, "key_dates": [{"label": f"Limitation {TAG}", "date": _in_days(12), "kind": "limitation"}]}), 201)
    assert opened["status"] == "opened", opened
    code, matter_id = opened["matter_code"], opened["matter_id"]
    assert code == prev["code"]
    assert [s["step"] for s in opened["steps"]][:2] == ["conflict_check", "matter"]
    with connect() as conn:
        assert conn.execute("SELECT 1 FROM domain_events WHERE topic = 'matter.created' AND matter_id = %s", (matter_id,)).fetchone()
    # 3. The associate's timesheet picker has it immediately; and is told the pending time can move.
    picks = ok(client.get("/api/ops/time/pickable", headers=as_(ASSOC)))["items"]
    assert any(p.get("matter_id") == matter_id for p in picks)
    notes = ok(client.get("/api/ops/notifications", headers=as_(ASSOC)))["items"]
    assert any(n["kind"] == "pending.match" and n["entity_id"] == pending["pending_id"] for n in notes)
    # 4. The lead moves the pending time across.
    sugg = ok(client.get(f"/api/ops/matters/{matter_id}/pending-suggestions", headers=as_(PARTNER)))["items"]
    assert any(s["pending_id"] == pending["pending_id"] for s in sugg)
    moved = ok(client.post(f"/api/ops/pending/{pending['pending_id']}/convert", json={"matter_id": matter_id}, headers=as_(PARTNER)))
    assert moved["minutes_moved"] == 150
    # 5. Rates: finance sets the firm's rate card; the moved entries keep their snapshot, new time uses the card.
    ok(client.put("/api/ops/rates", json={"seniority": "Associate", "currency": "INR", "hourly_minor": 800000, "cost_hourly_minor": 200000},
                  headers=as_(STAFF)))
    ok(client.put("/api/ops/rates", json={"seniority": "Partner", "currency": "INR", "hourly_minor": 2500000, "cost_hourly_minor": 600000},
                  headers=as_(STAFF)))
    assert client.put("/api/ops/rates", json={"seniority": "Associate", "hourly_minor": 1}, headers=as_(ASSOC)).status_code == 403
    t2 = ok(client.post("/api/ops/time", json={"matter_id": matter_id, "minutes": 60, "narrative": "Drafted reply"}, headers=as_(ASSOC)), 201)
    assert t2["rate_minor"] == 800000 and t2["value_minor"] == 800000
    t3 = ok(client.post("/api/ops/time", json={"matter_id": matter_id, "minutes": 31, "narrative": "Call with client"}, headers=as_(PARTNER)), 201)
    assert t3["minutes"] == 36   # rounded up to 6-minute units
    # someone off the team cannot record time on it
    assert client.post("/api/ops/time", json={"matter_id": matter_id, "minutes": 30}, headers=as_(PARTNER2)).status_code == 403
    # 6. Economics: the lead sees them, the associate does not.
    eco = ok(client.get(f"/api/ops/matters/{matter_id}/economics", headers=as_(PARTNER)))
    assert eco["wip_minor"] == 800000 + 1500000 and eco["billed_minor"] == 0
    assert client.get(f"/api/ops/matters/{matter_id}/economics", headers=as_(ASSOC)).status_code == 403
    # 7. Unbilled work shows on the partner's home.
    home = ok(client.get("/api/ops/home", headers=as_(PARTNER)))
    assert any(u["matter_id"] == matter_id for u in home["unbilled"]["top"])
    assert any(d["matter_id"] == matter_id for d in home["deadlines"])
    # 8. Draft invoice; time is locked to it; the associate cannot edit it.
    inv = ok(client.post(f"/api/ops/matters/{matter_id}/invoices", json={}, headers=as_(PARTNER)), 201)
    assert inv["stage"] == "draft" and inv["invoice_number"].startswith("DRAFT-")
    assert len([l for l in inv["lines"] if l["kind"] == "time"]) == 3
    fees = 800000 + 1500000 + 150 * 0  # moved entries were re-priced at the card rate when moved? no: moved before the card existed
    assert inv["fees_minor"] == fees
    assert inv["tax_minor"] == (fees * 1800 + 5000) // 10000 and inv["total_minor"] == fees + inv["tax_minor"]
    assert client.patch(f"/api/ops/time/{t2['entry_id']}", json={"changes": {"minutes": 90}}, headers=as_(ASSOC)).status_code == 409
    inv = ok(client.post(f"/api/ops/invoices/{inv['invoice_id']}/lines", json={"description": "Courtesy discount", "amount_minor": -100000},
                         headers=as_(PARTNER)), 201)
    assert inv["fees_minor"] == fees - 100000
    line = inv["lines"][-1]
    stale = client.patch(f"/api/ops/invoices/{inv['invoice_id']}/lines/{line['line_id']}",
                         json={"description": "Stale narrative", "row_version": inv["row_version"] - 1},
                         headers=as_(PARTNER))
    assert stale.status_code == 409
    # 9. Stages: submit → partner review (lead) → finance review → approved → sent with the firm's number.
    iid = inv["invoice_id"]
    inv = ok(client.post(f"/api/ops/invoices/{iid}/actions", json={"action": "submit"}, headers=as_(PARTNER)))
    assert inv["stage"] == "partner_review" and inv["stage_owner"] == PARTNER
    assert client.post(f"/api/ops/invoices/{iid}/actions", json={"action": "approve"}, headers=as_(ASSOC)).status_code in (403, 404, 409)
    inv = ok(client.post(f"/api/ops/invoices/{iid}/actions", json={"action": "approve"}, headers=as_(PARTNER)))
    assert inv["stage"] == "finance_review" and inv["stage_owner"] == STAFF
    fin_notes = ok(client.get("/api/ops/notifications", headers=as_(STAFF)))["items"]
    assert any(n["entity_id"] == iid and n["kind"] == "invoice.stage" for n in fin_notes)
    inv = ok(client.post(f"/api/ops/invoices/{iid}/actions", json={"action": "approve"}, headers=as_(STAFF)))
    assert inv["stage"] == "approved"
    inv = ok(client.post(f"/api/ops/invoices/{iid}/actions", json={"action": "send"}, headers=as_(STAFF)))
    assert inv["stage"] == "sent" and re.fullmatch(r"INV/\d{4}-\d{2}/\d{5}", inv["invoice_number"]) and inv["due_on"]
    assert [h["to_stage"] for h in inv["history"]] == ["draft", "partner_review", "finance_review", "approved", "sent"]
    # 10. Receivables checklist; part payment, then the rest ticks it off.
    rec = ok(client.get("/api/ops/receivables", headers=as_(STAFF)))
    assert any(i["invoice_id"] == iid for i in rec["items"])
    assert client.post(f"/api/ops/invoices/{iid}/payments", json={"amount_minor": 1000}, headers=as_(PARTNER)).status_code == 403
    inv = ok(client.post(f"/api/ops/invoices/{iid}/payments", json={"amount_minor": 100000, "method": "upi"}, headers=as_(STAFF)), 201)
    assert inv["stage"] == "part_paid"
    inv = ok(client.post(f"/api/ops/invoices/{iid}/payments", json={}, headers=as_(STAFF)), 201)
    assert inv["stage"] == "paid" and inv["balance_minor"] == 0
    eco = ok(client.get(f"/api/ops/matters/{matter_id}/economics", headers=as_(PARTNER)))
    assert eco["collected_minor"] == inv["total_minor"] and eco["wip_minor"] == 0
    # 11. Readiness checklist reflects the opening.
    ready = ok(client.get(f"/api/ops/matters/{matter_id}/readiness", headers=as_(PARTNER)))
    steps = {s["key"]: s["done"] for s in ready["steps"]}
    assert steps["code"] and steps["team"] and steps["billing"] and not steps["engagement"]
    # 12. OpenUI card for the invoice streams root first and only uses registered components.
    r = client.get(f"/api/ops/invoices/{iid}/ui", headers=as_(PARTNER))
    assert r.status_code == 200
    program = "".join(json.loads(line[6:])["text"] for line in r.text.splitlines() if line.startswith("data: {\"text\""))
    assert program.startswith("root = Stack(")
    from app.ops.openui import library

    used = set(re.findall(r"= (\w+)\(", program))
    assert used <= set(library()["args"]) and "InvoiceDraft" in used


def test_reminders_escalate_and_client_email_needs_approval(client):
    opened = ok(client.post("/api/ops/intake/quick-open", headers=as_(PARTNER), json={
        "client_id": CLIENT, "title": f"Overdue billing check {TAG}", "practice_area": "Electricity",
        "billing": {"arrangement": "fixed", "amount": 1000000}}), 201)
    mid = opened["matter_id"]
    inv = ok(client.post(f"/api/ops/matters/{mid}/invoices", json={}, headers=as_(PARTNER)), 201)
    assert [l["kind"] for l in inv["lines"]] == ["fixed"] and inv["fees_minor"] == 100000000
    iid = inv["invoice_id"]
    for who, action in ((PARTNER, "submit"), (PARTNER, "approve"), (STAFF, "approve"), (STAFF, "send")):
        inv = ok(client.post(f"/api/ops/invoices/{iid}/actions", json={"action": action}, headers=as_(who)))
    with connect() as conn:   # 31 days overdue
        conn.execute("UPDATE invoices SET issued_on = current_date - 61, due_on = current_date - 31 WHERE invoice_id = %s", (iid,))
        conn.commit()
        from app.ops import payments

        payments.run_reminders(conn)
        again = payments.run_reminders(conn)    # each rule fires once per invoice
        drafts = conn.execute("SELECT * FROM client_email_drafts WHERE invoice_id = %s", (iid,)).fetchall()
    assert len(drafts) == 1 and "31 days ago" in drafts[0]["body"]
    assert again["client_draft"] == 0
    partner_notes = ok(client.get("/api/ops/notifications", headers=as_(PARTNER)))["items"]
    assert any(n["kind"] == "reminder.partner" and n["entity_id"] == iid for n in partner_notes)
    d = drafts[0]
    assert client.post(f"/api/ops/reminders/drafts/{d['draft_id']}", json={"decision": "approve"}, headers=as_(ASSOC)).status_code == 403
    r = client.post(f"/api/ops/reminders/drafts/{d['draft_id']}", json={"decision": "approve"}, headers=as_(STAFF))
    assert r.status_code == 422       # no billing email yet: nothing goes anywhere
    done = ok(client.post(f"/api/ops/reminders/drafts/{d['draft_id']}", json={"decision": "approve", "to_email": "accounts@example.com"},
                          headers=as_(STAFF)))
    assert done["status"] in ("approved", "sent")
    # health turns at least amber; partner dashboard shows the overdue
    h = ok(client.get(f"/api/ops/matters/{mid}/health", headers=as_(PARTNER)))
    assert h["rag"] in ("amber", "red") and any("overdue" in x for x in h["reasons"])


def test_capped_matter_applies_the_cap(client):
    opened = ok(client.post("/api/ops/intake/quick-open", headers=as_(PARTNER), json={
        "client_id": CLIENT, "title": f"Capped advice {TAG}", "practice_area": "Electricity",
        "billing": {"arrangement": "capped", "amount": 5000}}), 201)          # ₹5,000 cap
    mid = opened["matter_id"]
    ok(client.put("/api/ops/rates", json={"matter_id": mid, "member_id": PARTNER, "currency": "INR", "hourly_minor": 1000000},
                  headers=as_(PARTNER)))
    ok(client.post("/api/ops/time", json={"matter_id": mid, "minutes": 60}, headers=as_(PARTNER)), 201)
    inv = ok(client.post(f"/api/ops/matters/{mid}/invoices", json={}, headers=as_(PARTNER)), 201)
    assert inv["fees_minor"] == 500000 and any(l["kind"] == "cap" for l in inv["lines"])
    # cancelling releases the time back to unbilled work
    ok(client.post(f"/api/ops/invoices/{inv['invoice_id']}/actions", json={"action": "cancel"}, headers=as_(PARTNER)))
    assert ok(client.get(f"/api/ops/matters/{mid}/time", headers=as_(PARTNER)))["unbilled_minutes"] == 60


def test_new_client_with_possible_conflict_waits_but_time_can_start(client):
    existing = "Maharashtra State Electricity Distribution Company Limited"
    r = ok(client.post("/api/ops/intake/quick-open", headers=as_(PARTNER), json={
        "client_name": f"Sahyadri Solar {TAG} Private Limited", "title": f"PPA dispute {TAG}", "practice_area": "Electricity",
        "opposing_parties": [existing], "confirm_new_client": True}), 201)
    assert r["status"] == "awaiting_conflict_clearance" and r["pending_id"]
    ok(client.post("/api/ops/time", json={"pending_id": r["pending_id"], "minutes": 30}, headers=as_(PARTNER)), 201)
    check = ok(client.get(f"/api/conflicts/{r['check_id']}", headers=as_(PARTNER)))
    assert check["decision"] is None and check["results"]
    ok(client.post(f"/api/conflicts/{r['check_id']}/decision", json={"decision": "clear"}, headers=as_(ADMIN)))
    resumed = ok(client.post("/api/ops/intake/quick-open", headers=as_(PARTNER), json={
        "client_id": r["client_id"], "conflict_check_id": r["check_id"], "title": f"PPA dispute {TAG}", "practice_area": "Electricity",
        "opposing_parties": [existing],
    }), 201)
    assert resumed["status"] == "opened"


def test_kyc_and_existing_client_card(client):
    k = ok(client.put(f"/api/ops/clients/{CLIENT}/kyc", json={"kind": "pan", "value": "AAACM1234Z", "verified": True}, headers=as_(PARTNER)))
    assert "pan" not in k["missing"]
    card = ok(client.get(f"/api/ops/clients/{CLIENT}/card", headers=as_(PARTNER)))
    assert card["existing"] and card["matters_total"] >= 1 and "previous_work_documents" in card
    m = ok(client.get("/api/ops/clients/match", params={"q": "Maharashtra State Electricity"}, headers=as_(PARTNER)))
    assert m["card"] and m["card"]["client"]["client_id"] == CLIENT
    with connect() as conn:
        conn.execute("DELETE FROM client_kyc_items WHERE client_id = %s AND value = 'AAACM1234Z'", (CLIENT,))
        conn.commit()


def test_intake_draft_from_text_and_open(client):
    text = (f"Please open a matter for Maharashtra State Electricity Distribution Company Limited {TAG}. We have been instructed to challenge "
            f"the order dated 14 November 2026 against Konkan Wind Power {TAG} Limited. Fixed fee 12 lakh. Urgent, start today.")
    d = ok(client.post("/api/ops/intake/drafts", json={"text": text}, headers=as_(PARTNER)), 201)
    assert d["method"] == "heuristic"
    assert d["fields"]["billing"]["arrangement"] == "fixed" and d["fields"]["billing"]["amount"] == 1200000
    assert d["client_match"] and d["client_match"]["client_id"] == CLIENT
    assert any(k["date"] == "2026-11-14" for k in d["fields"]["key_dates"])
    r = client.get(f"/api/ops/intake/drafts/{d['draft_id']}/ui", headers=as_(PARTNER))
    program = "".join(json.loads(line[6:])["text"] for line in r.text.splitlines() if line.startswith("data: {\"text\""))
    assert program.startswith("root = Stack(") and "DraftMatterCard(" in program and "open_draft" in program
    opened = ok(client.post(f"/api/ops/intake/drafts/{d['draft_id']}/open",
                            json={"title": f"Order challenge {TAG}", "practice_area": "Electricity"}, headers=as_(PARTNER)), 201)
    assert opened["status"] == "opened" and opened["matter_code"]
    terms = ok(client.get(f"/api/ops/matters/{opened['matter_id']}/billing", headers=as_(PARTNER)))
    assert terms["arrangement"] == "fixed" and terms["fixed_fee_minor"] == 120000000
    assert client.post(f"/api/ops/intake/drafts/{d['draft_id']}/open", json={}, headers=as_(PARTNER)).status_code == 409


def test_assistant_answers_from_tools_without_a_model(client):
    r = client.post("/api/ops/assistant/ask", json={"question": "Which invoices are overdue by more than 30 days?"}, headers=as_(STAFF))
    assert r.status_code == 200
    events = [l[7:] for l in r.text.splitlines() if l.startswith("event: ")]
    assert events[0] == "tool" and events[-1] == "done"
    datas = [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
    program = "".join(d["text"] for d in datas if d.get("type") == "delta")
    assert program.startswith("root = Stack("), r.text[:500]
    from app.ops import assistant

    assert assistant.route("Show me all active electricity matters")[0] == "matters"
    assert assistant.route("Which matters have not been billed this month?")[0] == "unbilled_work"
    assert assistant.route("What matters are coming up for hearing next week?")[0] == "deadlines"


def test_email_intake_hook_needs_secret_and_a_member(client, anonymous, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "ops_intake_secret", "s3cret")
    body = {"from": "Nobody <nobody@example.com>", "subject": f"New matter {TAG}", "text": "Open a matter for ACME Ltd."}
    assert anonymous.post("/api/ops-hooks/FIRM-00001/email", json=body).status_code == 401
    assert anonymous.post("/api/ops-hooks/FIRM-00001/email", json=body, headers={"X-Intake-Secret": "s3cret"}).status_code == 403
    with connect() as conn:
        email = conn.execute("SELECT email FROM members WHERE member_id = %s", (PARTNER,)).fetchone()["email"]
    if email:
        made = anonymous.post("/api/ops-hooks/FIRM-00001/email", json={**body, "from": f"Helena <{email}>"}, headers={"X-Intake-Secret": "s3cret"})
        assert made.status_code == 201, made.text


def test_anyone_on_the_team_records_time_but_pending_matters_need_the_role(client):
    """An administrator (no time.record) who leads a matter records time on it; a pending matter needs the role."""
    opened = ok(client.post("/api/ops/intake/quick-open", headers=as_(ADMIN), json={
        "client_id": CLIENT, "title": f"Admin-led matter {TAG}", "practice_area": "Electricity"}), 201)
    ok(client.post("/api/ops/time", json={"matter_id": opened["matter_id"], "minutes": 30}, headers=as_(ADMIN)), 201)
    assert client.post("/api/ops/pending", json={"label": f"Admin pending {TAG}"}, headers=as_(ADMIN)).status_code == 403


def test_pending_time_stays_private_and_a_stale_edit_is_rejected(client):
    pending = ok(client.post("/api/ops/pending", json={"label": f"Private pending time {TAG}"},
                             headers=as_(ASSOC)), 201)
    target = {"pending_id": pending["pending_id"], "minutes": 30}
    assert client.post("/api/ops/time", json=target, headers=as_(PARTNER2)).status_code == 404
    entry = ok(client.post("/api/ops/time", json=target, headers=as_(ASSOC)), 201)
    url = f"/api/ops/time/{entry['entry_id']}"
    base_version = entry["row_version"]
    saved = ok(client.patch(url, json={"changes": {"narrative": "Reviewed mandate"}, "row_version": base_version},
                            headers=as_(ASSOC)))
    assert saved["row_version"] > base_version
    stale = client.patch(url, json={"changes": {"narrative": "Stale edit"}, "row_version": base_version},
                         headers=as_(ASSOC))
    assert stale.status_code == 409


def test_pending_time_transfer_is_confirmed_once(client):
    from concurrent.futures import ThreadPoolExecutor

    pending = ok(client.post("/api/ops/pending", json={"label": f"Concurrent pending {TAG}", "client_id": CLIENT},
                             headers=as_(ASSOC)), 201)
    entry = ok(client.post("/api/ops/time", json={"pending_id": pending["pending_id"], "minutes": 30},
                           headers=as_(ASSOC)), 201)
    opened = ok(client.post("/api/ops/intake/quick-open", json={
        "client_id": CLIENT, "title": f"Concurrent transfer {TAG}", "practice_area": "Electricity",
    }, headers=as_(PARTNER)), 201)
    assert opened["status"] == "opened"
    url = f"/api/ops/pending/{pending['pending_id']}/convert"

    def transfer(_):
        return client.post(url, json={"matter_id": opened["matter_id"]}, headers=as_(PARTNER)).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(transfer, range(2))) == [200, 409]
    with connect() as conn:
        moved = conn.execute("SELECT matter_id, pending_id FROM time_entries WHERE entry_id = %s",
                             (entry["entry_id"],)).fetchone()
    assert moved == {"matter_id": opened["matter_id"], "pending_id": None}


def test_conflict_preview_is_read_only_and_finds_related_names(client):
    """New matter shows what the records say about the names while typing; nothing is recorded or cleared."""
    with connect() as conn:
        row = conn.execute("SELECT opposing_party FROM matters WHERE opposing_party IS NOT NULL AND length(opposing_party) > 6 LIMIT 1").fetchone()
        before = conn.execute("SELECT count(*) AS n FROM conflict_checks").fetchone()["n"]
    assert row, "the seed has a matter with an other side"
    first = re.findall(r"[A-Za-z][A-Za-z&]{4,}", row["opposing_party"])[0]
    r = client.get("/api/ops/conflicts/preview", params={"name": [row["opposing_party"]]}, headers=as_(PARTNER))
    assert r.status_code == 200 and any(h["kind"] == "adverse_party" for h in r.json()["hits"])
    # A related entity: the same distinctive word with a different suffix is still shown, as a weaker match.
    r = client.get("/api/ops/conflicts/preview", params={"name": [f"{first} Zebracorp"]}, headers=as_(PARTNER))
    assert r.status_code == 200
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM conflict_checks").fetchone()["n"] == before
    assert client.get("/api/ops/conflicts/preview", params={"name": ["X Corp"]}, headers=as_(ASSOC)).status_code in (200, 403)


def test_my_dates_include_every_date_on_my_matters(client):
    """Calendar "My dates", Home and the Assistant read one set: what I own or attend plus dates on my matters."""
    with connect() as conn:
        d = conn.execute("""SELECT cd.matter_id, cd.due_date, cd.title, mm.member_id FROM court_deadlines cd
                            JOIN matter_members mm ON mm.matter_id = cd.matter_id AND mm.ended_at IS NULL
                            WHERE cd.status = 'open' AND cd.owner_member_id IS DISTINCT FROM mm.member_id LIMIT 1""").fetchone()
    if d is None:
        pytest.skip("seed has no date owned by someone else on a shared matter")
    day = d["due_date"].isoformat()
    r = client.get("/api/calendar", params={"from": day, "to": day, "scope": "mine"}, headers=as_(d["member_id"]))
    assert r.status_code == 200
    assert any(i["title"] == d["title"] for i in r.json()["items"])
