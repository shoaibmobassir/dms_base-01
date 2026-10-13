"""Plan 21 S16: reading the audit trail on screen: newest first, with names, filtered; as a spreadsheet; who did
how much; and a check that nothing was altered.

Through the HTTP API against the real database. The audit trail is kept for good, so these tests look for
their own entries (by a matter made for them) and never count the whole trail.
"""
from __future__ import annotations

import io
import uuid
from datetime import date, timedelta

import pytest

from app import access
from app.db.connection import connect
from tests.conftest import as_member

CLIENT = "CLI-00901"  # Acme Technologies (active)
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")


@pytest.fixture(scope="module")
def world(seeded, client):
    from app.documents.editing import wait_for_indexing
    from app.ingest.purge import purge_documents

    with connect() as conn:
        def only(role):
            return [r["member_id"] for r in conn.execute(
                "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = %s AND m.active ORDER BY 1", (role,))
                if access.member_roles(conn, r["member_id"]) == [role]]
        partners, earners = only("partner"), only("fee_earner")
        readers = [r["member_id"] for r in conn.execute("SELECT member_id FROM members WHERE active ORDER BY 1").fetchall()
                   if access.has_permission(conn, r["member_id"], "audit.read")]
    if not partners or len(earners) < 2 or not readers:
        pytest.skip("needs a partner, two fee earners and someone who can read the audit trail")
    lead, member, outsider = partners[0], earners[0], earners[1]
    r = client.post("/api/matters", headers=as_member(lead), json={
        "title": f"Audit view test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": "team",
        "lead_member_id": lead, "team": [{"member_id": member, "role": "Associate"}]})
    assert r.status_code == 201, r.text
    matter = r.json()
    wait_for_indexing()
    up = client.post("/api/uploads/batches", data={"matter_id": matter["matter_id"]}, headers=as_member(member),
                     files=[("files", (f"audited-{uuid.uuid4().hex[:8]}.txt", io.BytesIO(uuid.uuid4().hex.encode()), "text/plain"))])
    assert up.status_code == 200, up.text
    assert client.post(f"/api/uploads/batches/{up.json()['batch_id']}/run", headers=as_member(member)).status_code == 200
    wait_for_indexing()
    with connect() as conn:
        did = conn.execute("SELECT document_id FROM upload_batch_files WHERE batch_id = %s", (up.json()["batch_id"],)).fetchone()["document_id"]
    # What the trail should show: two openings and a download by the member, and an outsider turned away.
    for _ in range(2):
        assert client.get(f"/api/documents/{did}", headers=as_member(member)).status_code == 200
    assert client.get(f"/api/documents/{did}/download", headers=as_member(member)).status_code == 200
    assert client.post("/api/uploads/batches", data={"matter_id": matter["matter_id"]}, headers=as_member(outsider),
                       files=[("files", ("x.txt", io.BytesIO(b"x"), "text/plain"))]).status_code == 404
    yield {"reader": readers[0], "lead": lead, "member": member, "outsider": outsider, "matter": matter, "doc": did}
    wait_for_indexing()
    with connect() as conn:
        mid = matter["matter_id"]
        with conn.transaction():
            purge_documents(conn, [did])
        conn.execute("DELETE FROM source_file_permissions WHERE source_file_id IN (SELECT source_file_id FROM source_files WHERE matter_id = %s)", (mid,))
        conn.execute("DELETE FROM source_files WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
        conn.execute("DELETE FROM upload_batches WHERE matter_id = %s", (mid,))
        for t in _MATTER_TABLES:
            conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        conn.commit()


def _log(client, world, who="reader", **params):
    r = client.get("/api/audit/log", params=params, headers=as_member(world[who]))
    assert r.status_code == 200, r.text
    return r.json()


def test_the_trail_reads_newest_first_with_names(client, world):
    mid, number = world["matter"]["matter_id"], world["matter"]["matter_number"]
    assert client.get("/api/audit/log", headers=as_member(world["lead"])).status_code == 403
    log = _log(client, world, matter=number)                       # by the number people see
    items = log["items"]
    assert items and all(e["matter_id"] == mid or e["object_id"] == mid for e in items)
    assert [e["seq"] for e in items] == sorted((e["seq"] for e in items), reverse=True)
    views = [e for e in items if e["action"] == "document.view"]
    assert len(views) == 2 and views[0]["member_name"] and views[0]["document_title"].startswith("audited-") and views[0]["area"] == "Documents"
    assert views[0]["matter_number"] == number and views[0]["matter_title"] == world["matter"]["title"]
    assert {"value": "document", "label": "Documents"} in log["areas"]
    assert _log(client, world, matter=mid)["items"][0]["seq"] == items[0]["seq"]              # the internal key works too


def test_filters_narrow_it_and_pages_go_back(client, world):
    mid = world["matter"]["matter_id"]
    by_member = _log(client, world, matter=mid, member=world["member"])["items"]
    assert by_member and {e["member_id"] for e in by_member} == {world["member"]}
    refused = _log(client, world, matter=mid, outcome="denied")["items"]
    assert refused and {e["member_id"] for e in refused} == {world["outsider"]} and all(e["outcome"] == "denied" for e in refused)
    docs = _log(client, world, matter=mid, area="document")["items"]
    assert docs and all(e["action"].startswith("document.") for e in docs)
    assert [e["action"] for e in _log(client, world, matter=mid, q="download")["items"]] == ["document.download"]
    from app import clock

    today, tomorrow = clock.today().isoformat(), (clock.today() + timedelta(days=1)).isoformat()   # the firm's day, as the server counts it
    assert _log(client, world, matter=mid, since=today, until=today)["items"]
    assert _log(client, world, matter=mid, since=tomorrow)["items"] == [] and _log(client, world, matter=mid, until="2020-01-01")["items"] == []
    assert client.get("/api/audit/log", params={"since": "last week"}, headers=as_member(world["reader"])).status_code == 422

    everything = _log(client, world, matter=mid, limit=500)["items"]
    first = _log(client, world, matter=mid, limit=2)
    assert len(first["items"]) == 2 and first["next_before_seq"] == first["items"][-1]["seq"]
    second = _log(client, world, matter=mid, limit=2, before_seq=first["next_before_seq"])
    assert [e["seq"] for e in first["items"] + second["items"]] == [e["seq"] for e in everything][:4]


def test_the_same_as_a_spreadsheet_and_looking_is_recorded(client, world):
    mid = world["matter"]["matter_id"]
    sheet = client.get("/api/audit/log", params={"matter": mid, "format": "csv"}, headers=as_member(world["reader"]))
    assert sheet.status_code == 200 and sheet.headers["content-type"].startswith("text/csv") and "audit-trail.csv" in sheet.headers["content-disposition"]
    lines = sheet.text.splitlines()
    assert lines[0] == "Sequence,When,Who,Action,Outcome,On,Matter,From,Detail" and any("document.download" in line for line in lines[1:])
    with connect() as conn:
        looked = conn.execute("""SELECT detail FROM audit_events WHERE action = 'audit.view' AND member_id = %s AND detail->'filters'->>'matter' = %s
                                 ORDER BY seq DESC LIMIT 1""", (world["reader"], mid)).fetchone()
    assert looked and looked["detail"]["format"] == "csv"


def test_who_did_how_much(client, world):
    assert client.get("/api/audit/usage", headers=as_member(world["lead"])).status_code == 403
    from app import clock

    today = clock.today().isoformat()
    usage = client.get("/api/audit/usage", params={"since": today, "until": today}, headers=as_member(world["reader"])).json()
    people = {p["member_id"]: p for p in usage["people"]}
    me = people[world["member"]]
    assert me["views"] >= 2 and me["downloads"] >= 1 and me["actions"] >= 3 and me["days_active"] == 1 and me["name"]
    assert people[world["outsider"]]["denied"] >= 1
    assert usage["totals"]["actions"] >= me["actions"] and usage["totals"]["people"] >= 2
    assert client.get("/api/audit/usage", params={"since": "2019-01-01", "until": "2019-12-31"}, headers=as_member(world["reader"])).json()["people"] == []


def test_the_chain_can_be_checked(client, world):
    assert client.get("/api/audit/log/verify", headers=as_member(world["lead"])).status_code == 403
    out = client.get("/api/audit/log/verify", headers=as_member(world["reader"])).json()
    assert out["events"] > 0 and isinstance(out["intact"], bool) and ("first_broken_seq" in out)
