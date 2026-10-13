"""Plan 23 pile 2: a practice system brings its clients and matters in, and they stay in step.

Through the HTTP API against the real database. Everything created is removed.
"""
from __future__ import annotations

import uuid

import pytest

from app import access
from app.auth import deps
from app.db.connection import connect
from tests.conftest import as_member

_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")
P = "/api/integrations/practice/elite"


@pytest.fixture
def world(seeded, client):
    from app.documents.editing import wait_for_indexing

    with connect() as conn:
        boss = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'firm_admin' AND m.active ORDER BY 1")
            if access.has_permission(conn, r["member_id"], "users.manage")]
        partners = [dict(r) for r in conn.execute(
            """SELECT m.member_id, m.email FROM member_roles mr JOIN members m USING (member_id)
               WHERE mr.role_key = 'partner' AND m.active AND m.email IS NOT NULL ORDER BY 1""")
            if access.member_roles(conn, r["member_id"]) == ["partner"]]
    if not boss or not partners:
        pytest.skip("needs an administrator and a partner with an email address")
    tag = uuid.uuid4().hex[:8]
    made = client.post("/api/people", headers=as_member(boss[0]), json={"name": f"Sync Service {tag}", "role": "Service account", "roles": ["integration"]})
    assert made.status_code == 201, made.text
    box = {"boss": boss[0], "partner": partners[0]["member_id"], "partner_email": partners[0]["email"], "service": made.json()["member_id"], "tag": tag}
    yield box
    wait_for_indexing()
    with connect() as conn:
        matters = [r["matter_id"] for r in conn.execute("SELECT matter_id FROM matters WHERE source_system = 'elite' AND source_id LIKE %s", (f"%{tag}%",)).fetchall()]
        for mid in matters:
            conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
            for t in _MATTER_TABLES:
                conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        clients = [r["client_id"] for r in conn.execute("SELECT client_id FROM clients WHERE name LIKE %s", (f"%{tag}%",)).fetchall()]
        conn.execute("DELETE FROM matter_tombstones WHERE client_id = ANY(%s)", (clients,))
        checks = [r["intake_check_id"] for r in conn.execute("SELECT intake_check_id FROM clients WHERE client_id = ANY(%s)", (clients,)).fetchall()]
        conn.execute("DELETE FROM clients WHERE client_id = ANY(%s)", (clients,))
        conn.execute("DELETE FROM conflict_checks WHERE check_id = ANY(%s) OR requested_by = %s", (checks, box["service"]))
        for t in ("matter_screens", "matter_members", "member_roles", "team_members", "api_keys", "member_recents"):
            conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (box["service"],))
        conn.execute("DELETE FROM members WHERE member_id = %s", (box["service"],))
        conn.commit()
    deps.forget_active(box["service"])


def test_a_client_and_its_matter_arrive_and_stay_in_step(client, world):
    svc, tag = as_member(world["service"]), world["tag"]
    name = f"Tarn Valley Mills {tag}"
    # Only the service account's role brings records in; a partner's does not.
    assert client.put(f"{P}/clients/C-{tag}", json={"name": name}, headers=as_member(world["partner"])).status_code == 403
    assert client.put(f"/api/integrations/practice/Bad Name/clients/C-{tag}", json={"name": name}, headers=svc).status_code == 422

    first = client.put(f"{P}/clients/C-{tag}", json={"name": name, "industry": "Textiles"}, headers=svc)
    assert first.status_code == 200, first.text
    c = first.json()
    assert c["created"] and c["status"] == "active" and c["client_number"] and (c["source_system"], c["source_id"]) == ("elite", f"C-{tag}")
    # Said again, it is the same record; renamed there, it is renamed here.
    again = client.put(f"{P}/clients/C-{tag}", json={"name": f"Tarn Valley Mills Ltd {tag}"}, headers=svc).json()
    assert not again["created"] and again["client_id"] == c["client_id"] and again["name"] == f"Tarn Valley Mills Ltd {tag}"
    assert client.get(f"{P}/clients/C-{tag}", headers=svc).json()["client_id"] == c["client_id"]
    assert client.get(f"{P}/clients/C-unknown-{tag}", headers=svc).status_code == 404

    # A matter needs its client sent first, and a lead who is a person here.
    body = {"title": f"Mill lease renewal {tag}", "client_source_id": f"C-{tag}", "lead_email": world["partner_email"].upper(),
            "number": f"EL-{tag}", "practice_area": "Real Estate", "opened_date": "2026-09-01"}
    assert client.put(f"{P}/matters/M-{tag}", json={**body, "client_source_id": "C-nobody"}, headers=svc).status_code == 422
    assert client.put(f"{P}/matters/M-{tag}", json={**body, "lead_email": "nobody@nowhere.example"}, headers=svc).status_code == 422
    assert client.put(f"{P}/matters/M-{tag}", json={**body, "status": "paused"}, headers=svc).status_code == 422
    made = client.put(f"{P}/matters/M-{tag}", json=body, headers=svc)
    assert made.status_code == 200, made.text
    m = made.json()
    assert m["created"] and m["status"] == "Open" and m["matter_number"] == f"EL-{tag}" and m["client_id"] == c["client_id"]
    assert m["lead_email"].lower() == world["partner_email"].lower() and m["notes"] == []
    # The lead finds it by the practice system's number, and it is theirs to run.
    mine = client.get(f"/api/matters/{m['matter_id']}", headers=as_member(world["partner"]))
    assert mine.status_code == 200 and mine.json()["matter"]["matter_number"] == f"EL-{tag}"
    found = client.get("/api/matters", params={"q": f"EL-{tag}"}, headers=as_member(world["partner"])).json()["items"]
    assert [x["matter_id"] for x in found] == [m["matter_id"]]

    # Later calls bring it up to date: a new title, then closed there, then reopened.
    body = {**body, "title": f"Mill lease renewal 2026 {tag}"}
    renamed = client.put(f"{P}/matters/M-{tag}", json=body, headers=svc).json()
    assert not renamed["created"] and renamed["title"] == f"Mill lease renewal 2026 {tag}" and renamed["matter_id"] == m["matter_id"]
    closed = client.put(f"{P}/matters/M-{tag}", json={**body, "status": "closed", "outcome": "Lease renewed", "closed_date": "2026-10-10"}, headers=svc).json()
    assert closed["status"] == "Closed"
    with connect() as conn:
        row = conn.execute("SELECT outcome, closed_date::text AS d FROM matters WHERE matter_id = %s", (m["matter_id"],)).fetchone()
        actions = [r["action"] for r in conn.execute("SELECT action FROM audit_events WHERE matter_id = %s ORDER BY seq", (m["matter_id"],)).fetchall()]
    assert (row["outcome"], row["d"]) == ("Lease renewed", "2026-10-10")
    assert client.put(f"{P}/matters/M-{tag}", json={**body, "status": "closed"}, headers=svc).json()["status"] == "Closed"      # said twice: nothing more happens
    reopened = client.put(f"{P}/matters/M-{tag}", json=body, headers=svc).json()
    assert reopened["status"] == "Open"
    assert [a for a in actions if a in ("matter.create", "integration.matter.linked", "matter.update", "matter.close")] == [
        "matter.create", "integration.matter.linked", "matter.update", "matter.close"]
    # A different lead sent later is reported, not applied: who leads a matter is decided here.
    other = client.put(f"{P}/matters/M-{tag}", json={**body, "lead_email": "someone.else@firm.example"}, headers=svc).json()
    assert other["lead_email"].lower() == world["partner_email"].lower() and "lead differs" in other["notes"][0]
    # The same number cannot be given to a second matter.
    clash = client.put(f"{P}/matters/M2-{tag}", json={**body, "title": f"Another {tag}"}, headers=svc)
    assert clash.status_code == 409 and "already in use" in clash.text


def test_the_service_account_opens_nothing_else(client, world):
    svc, tag = as_member(world["service"]), world["tag"]
    client.put(f"{P}/clients/C-{tag}", json={"name": f"Quill Harbour Trust {tag}"}, headers=svc)
    m = client.put(f"{P}/matters/M-{tag}", json={"title": f"Trust deed review {tag}", "client_source_id": f"C-{tag}", "lead_email": world["partner_email"]}, headers=svc).json()
    # Its key works for the sync and for nothing else: not the matter it just made, not documents, not search, not people.
    for method, url in (("get", f"/api/matters/{m['matter_id']}"), ("get", "/api/matters"), ("get", "/api/documents"), ("get", "/api/clients"),
                        ("get", "/api/admin/users"), ("get", "/api/search?q=trust"), ("post", "/api/uploads/batches"), ("get", "/api/integrations/webhooks")):
        r = getattr(client, method)(url, headers=svc)
        assert r.status_code == 403 and "practice-system sync" in r.text, (url, r.status_code, r.text[:200])
    assert client.get(f"{P}/matters/M-{tag}", headers=svc).status_code == 200


def test_an_existing_client_is_adopted_and_a_look_alike_waits_for_risk(client, world):
    svc, tag = as_member(world["service"]), world["tag"]
    partner = as_member(world["partner"])
    # A client entered here by hand under exactly the same name is that client: it is tied, not entered twice.
    name = f"Brackwater Estates {tag}"
    check = client.post("/api/conflicts/check", json={"names": [name], "purpose": "new client"}, headers=partner).json()
    by_hand = client.post("/api/clients", json={"name": name, "check_id": check["check_id"]}, headers=partner).json()
    tied = client.put(f"{P}/clients/CX-{tag}", json={"name": name}, headers=svc).json()
    assert not tied["created"] and tied["client_id"] == by_hand["client_id"] and tied["source_id"] == f"CX-{tag}"
    # A second record of the practice system cannot claim the same client.
    assert client.put(f"{P}/clients/CY-{tag}", json={"name": name}, headers=svc).status_code == 409

    # A client whose name matches another matter's opposing party is not live until Risk decides, and neither is a matter for it.
    made = client.post("/api/matters", headers=partner, json={"title": f"Sync test {tag}", "client_id": by_hand["client_id"], "practice_area": "Corporate",
                                                              "lead_member_id": world["partner"], "opposing_party": f"Osprey Ridge Holdings {tag}"})
    assert made.status_code == 201, made.text
    with connect() as conn:      # so the fixture removes it with the rest
        conn.execute("UPDATE matters SET source_system = 'elite', source_id = %s WHERE matter_id = %s", (f"by-hand-{tag}", made.json()["matter_id"]))
        conn.commit()
    waiting = client.put(f"{P}/clients/CZ-{tag}", json={"name": f"Osprey Ridge Holdings {tag}"}, headers=svc).json()
    assert waiting["created"] and waiting["status"] == "prospective" and waiting["waiting_for_conflict_decision"]
    held = client.put(f"{P}/matters/MZ-{tag}", json={"title": f"Acquisition {tag}", "client_source_id": f"CZ-{tag}", "lead_email": world["partner_email"]}, headers=svc)
    assert held.status_code == 409 and "waiting for a conflict decision" in held.text
