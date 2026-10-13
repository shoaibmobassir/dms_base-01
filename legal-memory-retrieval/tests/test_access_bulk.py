"""Plan 21 S11b: view-only matters, putting documents back on the matter's access, the same access
change on many matters, and handing one person's matters to another.

Through the HTTP API against the real database. People and matters made here are removed.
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
    """A seeded partner as lead, and people made for this module: Risk, and three fee earners with no other matters."""
    with connect() as conn:
        boss = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'firm_admin' AND m.active ORDER BY 1")
            if access.has_permission(conn, r["member_id"], "users.manage")]
        partners = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'partner' AND m.active ORDER BY 1")
            if access.member_roles(conn, r["member_id"]) == ["partner"]]
    if not boss or not partners:
        pytest.skip("needs an administrator and a partner")
    made = {}
    for key, role in (("risk", "risk_compliance"), ("ann", "fee_earner"), ("ben", "fee_earner"), ("cal", "fee_earner")):
        r = client.post("/api/people", headers=as_member(boss[0]),
                        json={"name": f"Bulk Test {key.title()} {uuid.uuid4().hex[:6]}", "role": "Associate", "roles": [role]})
        assert r.status_code == 201, r.text
        made[key] = r.json()["member_id"]
    box = {"lead": partners[0], **made, "matters": []}
    yield box
    from app.documents.editing import wait_for_indexing
    from app.ingest.purge import purge_documents

    wait_for_indexing()
    with connect() as conn:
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
            for t in ("matter_members", "member_roles", "team_members", "api_keys", "member_recents"):
                conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (pid,))
            conn.execute("DELETE FROM members WHERE member_id = %s", (pid,))
        conn.commit()


def _matter(client, world, mode="open", lead="lead", team=()) -> str:
    r = client.post("/api/matters", headers=as_member(world["lead"]), json={
        "title": f"Bulk test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": mode,
        "lead_member_id": world[lead], "team": [{"member_id": world[m], "role": "Associate"} for m in team]})
    assert r.status_code == 201, r.text
    world["matters"].append(r.json()["matter_id"])
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    return r.json()["matter_id"]


def _doc(client, member, mid) -> str:
    from app.documents.editing import wait_for_indexing

    up = client.post("/api/uploads/batches", data={"matter_id": mid}, headers=as_member(member),
                     files=[("files", (f"paper-{uuid.uuid4().hex[:8]}.txt", io.BytesIO(f"A paper. {uuid.uuid4().hex}".encode()), "text/plain"))])
    assert up.status_code == 200, up.text
    bid = up.json()["batch_id"]
    assert client.post(f"/api/uploads/batches/{bid}/run", headers=as_member(member)).status_code == 200
    wait_for_indexing()
    with connect() as conn:
        return conn.execute("SELECT document_id FROM upload_batch_files WHERE batch_id = %s", (bid,)).fetchone()["document_id"]


def _level(client, member, mid) -> str:
    r = client.get(f"/api/matters/{mid}", headers=as_member(member))
    return r.json()["abilities"]["level"] if r.status_code == 200 else "none"


# ── view-only ────────────────────────────────────────────────────────────────

def test_in_a_view_only_matter_readers_cannot_download(client, world):
    mid = _matter(client, world, mode="open", team=["ann"])
    did = _doc(client, world["lead"], mid)
    lead, ann, ben = (as_member(world[k]) for k in ("lead", "ann", "ben"))
    assert client.get(f"/api/documents/{did}/download", headers=ben).status_code == 200
    assert client.put(f"/api/access/matters/{mid}/view-only", json={"on": True}, headers=ann).status_code == 403   # team, not a manager
    on = client.put(f"/api/access/matters/{mid}/view-only", json={"on": True}, headers=lead)
    assert on.status_code == 200 and on.json()["readers_view_only"] is True
    assert client.get(f"/api/access/matters/{mid}", headers=lead).json()["readers_view_only"] is True

    refused = client.get(f"/api/documents/{did}/download", headers=ben)
    assert refused.status_code == 403 and "view-only" in refused.text
    assert client.get(f"/api/documents/{did}", headers=ben).status_code == 200                # still readable
    detail = client.get(f"/api/documents/{did}", headers=ben).json()
    assert (detail.get("document") or detail)["can_download"] is False
    assert client.get(f"/api/documents/{did}/download", headers=ann).status_code == 200       # the team works as before
    mine = client.get(f"/api/documents/{did}", headers=ann).json()
    assert (mine.get("document") or mine)["can_download"] is True
    with connect() as conn:
        denied = conn.execute("""SELECT detail FROM audit_events WHERE action = 'document.download' AND outcome = 'denied'
                                 AND object_id = %s AND member_id = %s""", (did, world["ben"])).fetchone()
    assert denied and denied["detail"]["reason"] == "view_only"

    assert client.put(f"/api/access/matters/{mid}/view-only", json={"on": False}, headers=lead).status_code == 200
    assert client.get(f"/api/documents/{did}/download", headers=ben).status_code == 200


# ── documents back on the matter's access ────────────────────────────────────

def test_restricted_documents_can_be_put_back_on_the_matters_access(client, world):
    mid = _matter(client, world, mode="open", team=["ann"])
    wall, own = _doc(client, world["ann"], mid), _doc(client, world["ann"], mid)
    lead, ann, ben, risk = (as_member(world[k]) for k in ("lead", "ann", "ben", "risk"))
    assert client.put(f"/api/editor/documents/{wall}/privacy", json={"visibility": "restricted", "shares": []}, headers=ann).status_code == 200
    assert client.put(f"/api/editor/documents/{own}/privacy", json={"visibility": "private", "shares": []}, headers=ann).status_code == 200
    assert client.get(f"/api/documents/{wall}", headers=ben).status_code == 404

    listed = client.get(f"/api/access/matters/{mid}/document-access", headers=lead).json()["items"]
    assert {d["document_id"]: d["visibility"] for d in listed} == {wall: "restricted", own: "private"}
    assert client.get(f"/api/access/matters/{mid}/document-access", headers=ben).status_code == 403
    assert client.post(f"/api/access/matters/{mid}/document-access/reset", json={"reason": "x"}, headers=lead).status_code == 422
    assert client.post(f"/api/access/matters/{mid}/document-access/reset", json={"reason": "wall lifted", "include_private": True}, headers=lead).status_code == 403

    done = client.post(f"/api/access/matters/{mid}/document-access/reset", json={"reason": "wall lifted"}, headers=lead)
    assert done.status_code == 200 and done.json()["reset"] == 1
    assert client.get(f"/api/documents/{wall}", headers=ben).status_code == 200
    assert client.get(f"/api/documents/{own}", headers=ben).status_code == 404               # a person's private paper stays theirs
    everything = client.post(f"/api/access/matters/{mid}/document-access/reset", json={"reason": "leaver's papers", "include_private": True}, headers=risk)
    assert everything.status_code == 200 and everything.json()["reset"] == 1
    assert client.get(f"/api/documents/{own}", headers=ben).status_code == 200


# ── many matters at once ─────────────────────────────────────────────────────

def test_risk_makes_the_same_change_on_many_matters(client, world):
    a, b = _matter(client, world, mode="team"), _matter(client, world, mode="team")
    risk, cal = as_member(world["risk"]), world["cal"]
    body = {"matter_ids": [a, b, "MTR-NOPE", a], "action": "grant", "principal_id": cal, "level": "edit", "reason": "secondment to the deal team"}
    assert client.post("/api/access/bulk", json=body, headers=as_member(world["lead"])).status_code == 403
    assert client.post("/api/access/bulk", json={**body, "reason": "x"}, headers=risk).status_code == 422
    out = client.post("/api/access/bulk", json=body, headers=risk)
    assert out.status_code == 200, out.text
    assert out.json()["done"] == 2 and out.json()["failed"] == 1
    assert [r["ok"] for r in out.json()["results"]] == [True, True, False]
    assert _level(client, cal, a) == "edit" and _level(client, cal, b) == "edit"

    wall = client.post("/api/access/bulk", json={**body, "matter_ids": [a], "action": "screen", "reason": "acted for the seller"}, headers=risk)
    assert wall.json()["done"] == 1 and _level(client, cal, a) == "none" and _level(client, cal, b) == "edit"
    again = client.post("/api/access/bulk", json={**body, "matter_ids": [a, b]}, headers=risk).json()
    assert [r["ok"] for r in again["results"]] == [False, True] and "screened" in again["results"][0]["error"]
    assert client.post("/api/access/bulk", json={**body, "matter_ids": [a], "action": "unscreen"}, headers=risk).json()["done"] == 1
    gone = client.post("/api/access/bulk", json={**body, "matter_ids": [a, b], "action": "revoke"}, headers=risk).json()
    assert gone["done"] == 2 and _level(client, cal, b) == "none"


# ── handover ─────────────────────────────────────────────────────────────────

def test_one_persons_matters_are_handed_to_another(client, world):
    ann, ben = world["ann"], world["ben"]
    led = _matter(client, world, mode="team", lead="ann")                  # Ann leads it
    staffed = _matter(client, world, mode="team", team=["ann"])            # Ann is on the team
    granted = _matter(client, world, mode="restricted")                    # Ann holds a personal grant
    walled = _matter(client, world, mode="team", team=["ann"])             # Ben is screened from this one
    lead, risk = as_member(world["lead"]), as_member(world["risk"])
    g = client.post(f"/api/access/matters/{granted}/grants", headers=lead,
                    json={"principal_type": "member", "principal_id": ann, "level": "edit", "reason": "specialist"})
    assert g.status_code == 201, g.text
    assert client.post(f"/api/access/matters/{walled}/screens", headers=risk, json={"member_id": ben, "reason": "conflict"}).status_code == 201

    # Limited to these four: Ann is on other matters from the tests above.
    body = {"from_member": ann, "to_member": ben, "matter_ids": [led, staffed, granted, walled]}
    assert client.post("/api/access/handover/plan", json=body, headers=lead).status_code == 403
    assert client.post("/api/access/handover/plan", json={"from_member": ann, "to_member": ann}, headers=risk).status_code == 422
    plan = {r["matter_id"]: r for r in client.post("/api/access/handover/plan", json=body, headers=risk).json()["items"]}
    assert set(plan) == {led, staffed, granted, walled}
    assert plan[led]["team_role"] == "Lead" and plan[granted]["grant_level"] == "edit" and plan[walled]["other_screened"] is True
    assert _level(client, ben, led) == "none"                               # the plan changed nothing

    assert client.post("/api/access/handover", json={**body, "reason": ""}, headers=risk).status_code == 422
    out = client.post("/api/access/handover", json={**body, "reason": "Ann is leaving the firm"}, headers=risk)
    assert out.status_code == 200, out.text
    assert out.json()["moved"] == 3 and [s["matter_id"] for s in out.json()["skipped"]] == [walled]

    assert _level(client, ben, led) == "manage" and _level(client, ben, staffed) == "edit" and _level(client, ben, granted) == "edit"
    assert _level(client, ann, led) == "none" and _level(client, ann, staffed) == "none" and _level(client, ann, granted) == "none"
    assert _level(client, ann, walled) == "edit" and _level(client, ben, walled) == "none"   # skipped: nothing changed there
    with connect() as conn:
        leads = [r["member_id"] for r in conn.execute(
            "SELECT member_id FROM matter_members WHERE matter_id = %s AND lower(role_on_matter) = 'lead' AND (ended_at IS NULL OR ended_at >= current_date)", (led,))]
        # Counted by matter: the audit trail is kept for good, and test people's ids are reused between runs.
        logged = conn.execute("SELECT count(*) AS n FROM audit_events WHERE action = 'access.handover' AND matter_id = ANY(%s)",
                              ([led, staffed, granted, walled],)).fetchone()["n"]
    assert leads == [ben] and logged == 3


def test_a_handover_can_add_the_second_person_and_keep_the_first(client, world):
    ann, cal = world["ann"], world["cal"]
    mid = _matter(client, world, mode="team", lead="ann")
    out = client.post("/api/access/handover", headers=as_member(world["risk"]),
                      json={"from_member": ann, "to_member": cal, "matter_ids": [mid], "reason": "cover during leave", "keep_from": True})
    assert out.status_code == 200 and out.json()["moved"] == 1
    assert _level(client, ann, mid) == "manage" and _level(client, cal, mid) == "edit"       # still one lead: Ann
