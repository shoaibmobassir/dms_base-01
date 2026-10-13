"""Plan 21 S11c: client walls, lifting a screen with two people, and the access report.

Through the HTTP API against the real database. People and matters made here are removed (a person's
screens and wall rows go with them).
"""
from __future__ import annotations

import io
import uuid

import pytest

from app import access
from app.db.connection import connect
from tests.conftest import as_member

CLIENT = "CLI-00901"  # Acme Technologies (active)
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")


@pytest.fixture(scope="module")
def world(seeded, client):
    with connect() as conn:
        boss = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'firm_admin' AND m.active ORDER BY 1")
            if access.has_permission(conn, r["member_id"], "users.manage") and access.has_permission(conn, r["member_id"], "settings.manage")]
        partners = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'partner' AND m.active ORDER BY 1")
            if access.member_roles(conn, r["member_id"]) == ["partner"]]
    if not boss or not partners:
        pytest.skip("needs an administrator and a partner")
    made = {}
    for key, role in (("risk", "risk_compliance"), ("risk2", "risk_compliance"), ("ann", "fee_earner"), ("ben", "fee_earner")):
        r = client.post("/api/people", headers=as_member(boss[0]),
                        json={"name": f"Walls Test {key.title()} {uuid.uuid4().hex[:6]}", "role": "Associate", "roles": [role]})
        assert r.status_code == 201, r.text
        made[key] = r.json()["member_id"]
    box = {"boss": boss[0], "lead": partners[0], **made, "matters": []}
    yield box
    from app.documents.editing import wait_for_indexing
    from app.ingest.purge import purge_documents

    wait_for_indexing()
    with connect() as conn:
        conn.execute("DELETE FROM screen_removals WHERE member_id = ANY(%s) OR requested_by = ANY(%s)", (list(made.values()), list(made.values())))
        for mid in box["matters"]:
            docs = [r["document_id"] for r in conn.execute("SELECT document_id FROM documents WHERE matter_id = %s", (mid,)).fetchall()]
            if docs:
                with conn.transaction():
                    purge_documents(conn, docs)
            conn.execute("DELETE FROM source_file_permissions WHERE source_file_id IN (SELECT source_file_id FROM source_files WHERE matter_id = %s)", (mid,))
            conn.execute("DELETE FROM source_files WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
            conn.execute("DELETE FROM upload_batches WHERE matter_id = %s", (mid,))
            for t in _MATTER_TABLES:
                conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        for pid in made.values():
            for t in ("client_screens", "matter_screens", "matter_members", "member_roles", "team_members", "api_keys", "member_recents"):
                conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (pid,))
            conn.execute("DELETE FROM members WHERE member_id = %s", (pid,))
        conn.commit()


@pytest.fixture
def two_people(client, world):
    """The firm's rule switched on for one test (the suite runs with it pinned off)."""
    boss = as_member(world["boss"])
    assert client.put("/api/settings/walls.two_person_removal", json={"value": True}, headers=boss).status_code == 200
    yield
    assert client.put("/api/settings/walls.two_person_removal", json={"value": False}, headers=boss).status_code == 200


def _matter(client, world, mode="open", lead="lead", team=(), expect=201):
    r = client.post("/api/matters", headers=as_member(world["lead"]), json={
        "title": f"Walls test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": mode,
        "lead_member_id": world[lead], "team": [{"member_id": world[m], "role": "Associate"} for m in team]})
    assert r.status_code == expect, r.text
    if r.status_code != 201:
        return r
    world["matters"].append(r.json()["matter_id"])
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    return r.json()["matter_id"]


def _sees(client, member, mid) -> bool:
    return client.get(f"/api/matters/{mid}", headers=as_member(member)).status_code == 200


# ── client walls ─────────────────────────────────────────────────────────────

def test_a_client_wall_screens_a_person_from_every_matter_of_the_client(client, world):
    risk, ann = as_member(world["risk"]), world["ann"]
    first = _matter(client, world, team=["ann"])
    assert _sees(client, ann, first)
    assert client.post(f"/api/access/clients/{CLIENT}/screens", json={"member_id": ann, "reason": "acted against Acme"}, headers=as_member(world["lead"])).status_code == 403
    assert client.post(f"/api/access/clients/{CLIENT}/screens", json={"member_id": ann, "reason": "x"}, headers=risk).status_code == 422
    up = client.post(f"/api/access/clients/{CLIENT}/screens", json={"member_id": ann, "reason": "acted against Acme"}, headers=risk)
    assert up.status_code == 201 and up.json()["matters"] >= 1, up.text
    assert not _sees(client, ann, first)

    # A matter opened later is behind the wall too, and the person cannot be put on it.
    refused = _matter(client, world, team=["ann"], expect=409)
    assert "client wall" in refused.text and refused.json()["detail"]["screened"] == [ann]
    later = _matter(client, world, mode="open")
    assert not _sees(client, ann, later) and _sees(client, world["ben"], later)

    listed = client.get(f"/api/access/clients/{CLIENT}/screens", headers=risk).json()["items"]
    assert [s["member_id"] for s in listed if s["member_id"] == ann] == [ann]
    assert any(s["member_id"] == ann and s["client_id"] == CLIENT for s in client.get("/api/access/client-screens", headers=risk).json()["items"])
    screens = client.get(f"/api/access/matters/{later}", headers=risk).json()["screens"]
    assert [(s["member_id"], s["via_client"]) for s in screens] == [(ann, True)]
    # The screen on one matter is part of the client wall: it is lifted with the wall, not on its own.
    assert client.delete(f"/api/access/matters/{later}/screens/{ann}", headers=risk).status_code == 409

    assert client.delete(f"/api/access/clients/{CLIENT}/screens/{ann}", headers=risk).status_code == 204
    assert _sees(client, ann, first) and _sees(client, ann, later)
    assert client.get(f"/api/access/matters/{later}", headers=risk).json()["screens"] == []


def test_a_person_who_leads_the_clients_open_matter_is_handed_over_first(client, world):
    mid = _matter(client, world, lead="ben")
    r = client.post(f"/api/access/clients/{CLIENT}/screens", json={"member_id": world["ben"], "reason": "moved to the other side"}, headers=as_member(world["risk"]))
    assert r.status_code == 409 and "hand those over first" in r.text
    assert _sees(client, world["ben"], mid)


# ── two people to lift a screen ──────────────────────────────────────────────

def test_without_the_rule_a_screen_is_lifted_in_one_step(client, world):
    mid, risk = _matter(client, world), as_member(world["risk"])
    assert client.post(f"/api/access/matters/{mid}/screens", json={"member_id": world["ann"], "reason": "conflict"}, headers=risk).status_code == 201
    assert client.delete(f"/api/access/matters/{mid}/screens/{world['ann']}", headers=risk).status_code == 204
    assert client.delete(f"/api/access/matters/{mid}/screens/{world['ann']}", headers=risk).status_code == 404


def test_lifting_a_screen_takes_a_second_person(client, world, two_people):
    mid, ann = _matter(client, world), world["ann"]
    risk, risk2 = as_member(world["risk"]), as_member(world["risk2"])
    assert client.post(f"/api/access/matters/{mid}/screens", json={"member_id": ann, "reason": "conflict"}, headers=risk).status_code == 201
    summary = client.get(f"/api/access/matters/{mid}", headers=risk).json()
    assert summary["two_person_removal"] is True and summary["pending_removals"] == []

    assert client.delete(f"/api/access/matters/{mid}/screens/{ann}", headers=risk).status_code == 422       # a reason is needed
    asked = client.delete(f"/api/access/matters/{mid}/screens/{ann}?reason=conflict+resolved", headers=risk)
    assert asked.status_code == 202 and asked.json()["lifted"] is False, asked.text
    rid = asked.json()["pending"]["request_id"]
    assert not _sees(client, ann, mid)                                                                      # still screened
    assert client.delete(f"/api/access/matters/{mid}/screens/{ann}?reason=again", headers=risk2).status_code == 409   # already asked
    assert [p["request_id"] for p in client.get(f"/api/access/matters/{mid}", headers=risk).json()["pending_removals"]] == [rid]

    mine = next(r for r in client.get("/api/access/screen-removals", headers=risk).json()["items"] if r["request_id"] == rid)
    theirs = next(r for r in client.get("/api/access/screen-removals", headers=risk2).json()["items"] if r["request_id"] == rid)
    assert mine["can_decide"] is False and theirs["can_decide"] is True and theirs["scope_label"]
    assert client.post(f"/api/access/screen-removals/{rid}/decision", json={"approve": True}, headers=risk).status_code == 403   # not the one who asked
    assert client.post(f"/api/access/screen-removals/{rid}/decision", json={"approve": True}, headers=as_member(world["lead"])).status_code == 403
    assert client.get("/api/access/screen-removals", headers=as_member(world["lead"])).status_code == 403

    done = client.post(f"/api/access/screen-removals/{rid}/decision", json={"approve": True, "note": "checked with GC"}, headers=risk2)
    assert done.status_code == 200 and done.json()["status"] == "approved" and done.json()["decided_by"] == world["risk2"]
    assert _sees(client, ann, mid)
    assert client.post(f"/api/access/screen-removals/{rid}/decision", json={"approve": True}, headers=risk2).status_code == 409
    with connect() as conn:
        trail = [r["action"] for r in conn.execute(
            "SELECT action FROM audit_events WHERE matter_id = %s AND action LIKE 'access.unscreen%%' ORDER BY seq", (mid,)).fetchall()]
    assert trail == ["access.unscreen.requested", "access.unscreen"]


def test_the_second_person_can_refuse_and_the_screen_stays(client, world, two_people):
    mid, ben = _matter(client, world), world["ben"]
    risk, risk2 = as_member(world["risk"]), as_member(world["risk2"])
    assert client.post(f"/api/access/matters/{mid}/screens", json={"member_id": ben, "reason": "conflict"}, headers=risk).status_code == 201
    rid = client.delete(f"/api/access/matters/{mid}/screens/{ben}?reason=please", headers=risk2).json()["pending"]["request_id"]
    no = client.post(f"/api/access/screen-removals/{rid}/decision", json={"approve": False, "note": "still conflicted"}, headers=risk)
    assert no.status_code == 200 and no.json()["status"] == "refused"
    assert not _sees(client, ben, mid)
    assert rid not in [r["request_id"] for r in client.get("/api/access/screen-removals", headers=risk).json()["items"]]


def test_a_client_wall_is_lifted_by_two_people_too(client, world, two_people):
    risk, risk2, ann = as_member(world["risk"]), as_member(world["risk2"]), world["ann"]
    mid = _matter(client, world)
    assert client.post(f"/api/access/clients/{CLIENT}/screens", json={"member_id": ann, "reason": "acted against Acme"}, headers=risk).status_code == 201
    asked = client.delete(f"/api/access/clients/{CLIENT}/screens/{ann}?reason=engagement+ended", headers=risk)
    assert asked.status_code == 202 and asked.json()["pending"]["scope"] == "client"
    assert not _sees(client, ann, mid)
    ok = client.post(f"/api/access/screen-removals/{asked.json()['pending']['request_id']}/decision", json={"approve": True}, headers=risk2)
    assert ok.status_code == 200
    assert _sees(client, ann, mid)
    assert client.get(f"/api/access/clients/{CLIENT}/screens", headers=risk).json()["items"] == [] or \
        ann not in [s["member_id"] for s in client.get(f"/api/access/clients/{CLIENT}/screens", headers=risk).json()["items"]]


# ── access report ────────────────────────────────────────────────────────────

def test_the_access_report_says_who_did_what_and_who_was_turned_away(client, world):
    from app.documents.editing import wait_for_indexing

    mid = _matter(client, world, mode="team", team=["ann"])
    lead, ann, ben = as_member(world["lead"]), as_member(world["ann"]), as_member(world["ben"])
    up = client.post("/api/uploads/batches", data={"matter_id": mid}, headers=lead,
                     files=[("files", (f"memo-{uuid.uuid4().hex[:6]}.txt", io.BytesIO(uuid.uuid4().hex.encode()), "text/plain"))])
    assert up.status_code == 200, up.text
    assert client.post(f"/api/uploads/batches/{up.json()['batch_id']}/run", headers=lead).status_code == 200
    wait_for_indexing()
    with connect() as conn:
        did = conn.execute("SELECT document_id FROM upload_batch_files WHERE batch_id = %s", (up.json()["batch_id"],)).fetchone()["document_id"]
    assert client.get(f"/api/documents/{did}", headers=ann).status_code == 200
    assert client.get(f"/api/documents/{did}", headers=ann).status_code == 200
    assert client.get(f"/api/documents/{did}/download", headers=ann).status_code == 200
    turned_away = client.post("/api/uploads/batches", data={"matter_id": mid}, headers=ben,
                              files=[("files", ("x.txt", io.BytesIO(b"x"), "text/plain"))])
    assert turned_away.status_code == 404

    assert client.get(f"/api/access/matters/{mid}/report", headers=ann).status_code == 403                 # on the team, not a manager
    assert client.get(f"/api/access/matters/{mid}/report?from=yesterday", headers=lead).status_code == 422
    report = client.get(f"/api/access/matters/{mid}/report", headers=lead)
    assert report.status_code == 200, report.text
    people = {p["member_id"]: p for p in report.json()["people"]}
    assert people[world["ann"]]["views"] == 2 and people[world["ann"]]["downloads"] == 1 and people[world["ann"]]["documents"] == 1
    assert people[world["ben"]]["denied"] >= 1 and people[world["ben"]]["views"] == 0
    assert any(d["member_id"] == world["ben"] for d in report.json()["denied"])
    assert client.get(f"/api/access/matters/{mid}/report?from=2020-01-01&to=2020-12-31", headers=lead).json()["people"] == []

    sheet = client.get(f"/api/access/matters/{mid}/report?format=csv", headers=as_member(world["risk"]))    # Risk reads it without a place on the matter
    assert sheet.status_code == 200 and sheet.headers["content-type"].startswith("text/csv")
    assert sheet.text.splitlines()[0].startswith("Person,Title,Actions") and "Turned away" in sheet.text
