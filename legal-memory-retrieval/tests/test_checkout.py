"""Plan 21 S9: check-out and check-in, the note a new version needs, and official and locked versions.

Through the HTTP API against the real database. Everything created here is removed.
"""
from __future__ import annotations

import io
import json
import uuid

import pytest

from app import access
from app.db.connection import connect
from tests.conftest import as_member

CLIENT = "CLI-00901"  # Acme Technologies (active)
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")
E = "/api/editor/documents"


@pytest.fixture(scope="module")
def cast(seeded, client):
    """The lead, a team member, a colleague who can only read, and an administrator with no place on the matter."""
    with connect() as conn:
        def holders(role):
            return [r["member_id"] for r in conn.execute(
                "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = %s AND m.active ORDER BY 1", (role,))]
        partners = [m for m in holders("partner") if access.member_roles(conn, m) == ["partner"]]
        earners = [m for m in holders("fee_earner") if access.member_roles(conn, m) == ["fee_earner"]]
        boss = [m for m in holders("firm_admin") if access.has_permission(conn, m, "users.manage")]
    if not partners or len(earners) < 2 or not boss:
        pytest.skip("needs a partner, two fee earners and an administrator")
    r = client.post("/api/people", headers=as_member(boss[0]),
                    json={"name": f"Checkout Test Admin {uuid.uuid4().hex[:6]}", "role": "Staff", "roles": ["firm_admin"]})
    assert r.status_code == 201, r.text
    admin = r.json()["member_id"]
    yield {"lead": partners[0], "member": earners[0], "reader": earners[1], "admin": admin}
    with connect() as conn:
        for t in ("matter_members", "member_roles", "team_members", "api_keys"):
            conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (admin,))
        conn.execute("DELETE FROM members WHERE member_id = %s", (admin,))
        conn.commit()


@pytest.fixture
def doc(client, cast):
    """A document (one version, a real file) in a matter open to the firm, led by the lead, with one team member."""
    from app.documents.editing import wait_for_indexing
    from app.ingest.purge import purge_documents

    with connect() as conn:
        settings_before = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM firm_settings").fetchall()}
    r = client.post("/api/matters", headers=as_member(cast["lead"]), json={
        "title": f"Checkout test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": "open",
        "lead_member_id": cast["lead"], "team": [{"member_id": cast["member"], "role": "Associate"}]})
    assert r.status_code == 201, r.text
    mid = r.json()["matter_id"]
    wait_for_indexing()
    name = f"agreement-{uuid.uuid4().hex[:8]}.txt"
    up = client.post("/api/uploads/batches", data={"matter_id": mid}, headers=as_member(cast["lead"]),
                     files=[("files", (name, io.BytesIO(f"Draft one of the agreement. {uuid.uuid4().hex}".encode()), "text/plain"))])
    assert up.status_code == 200, up.text
    bid = up.json()["batch_id"]
    assert client.post(f"/api/uploads/batches/{bid}/run", headers=as_member(cast["lead"])).status_code == 200
    wait_for_indexing()
    with connect() as conn:
        did = conn.execute("SELECT document_id FROM upload_batch_files WHERE batch_id = %s", (bid,)).fetchone()["document_id"]
    yield {"id": did, "matter": mid, "name": name}
    wait_for_indexing()
    with connect() as conn:
        left = [r["document_id"] for r in conn.execute("SELECT document_id FROM documents WHERE matter_id = %s", (mid,)).fetchall()]
        if left:
            with conn.transaction():
                purge_documents(conn, left)
        conn.execute("DELETE FROM source_file_permissions WHERE source_file_id IN (SELECT source_file_id FROM source_files WHERE matter_id = %s)", (mid,))
        conn.execute("DELETE FROM source_files WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
        conn.execute("DELETE FROM upload_batches WHERE matter_id = %s", (mid,))
        for t in _MATTER_TABLES:
            conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM firm_settings")
        for key, value in settings_before.items():
            conn.execute("INSERT INTO firm_settings (key, value) VALUES (%s, %s::jsonb)", (key, json.dumps(value)))
        conn.commit()


def _file(text: str = "", name: str = "agreement.txt"):
    return {"file": (name, io.BytesIO((text or f"Edited text {uuid.uuid4().hex}").encode()), "text/plain")}


def _version(client, member, did, note="tidied clause 4", **kw):
    r = client.post(f"{E}/{did}/versions", data={"note": note}, files=_file(**kw), headers=as_member(member))
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    return r


def _status(client, member, did) -> dict:
    r = client.get(f"{E}/{did}/checkout", headers=as_member(member))
    assert r.status_code == 200, r.text
    return r.json()


def _commits(client, member, did) -> list[dict]:
    r = client.get(f"{E}/{did}/commits", headers=as_member(member))
    assert r.status_code == 200, r.text
    body = r.json()
    return body["items"] if isinstance(body, dict) else body


# ── check-out ────────────────────────────────────────────────────────────────

def test_checking_out_claims_the_document_and_others_can_only_read(client, cast, doc):
    did = doc["id"]
    before = _status(client, cast["member"], did)
    assert before["checkout"] is None and before["can_check_out"] and before["can_edit"]

    out = client.post(f"{E}/{did}/checkout", json={"note": "redrafting the indemnity"}, headers=as_member(cast["member"]))
    assert out.status_code == 200, out.text
    mine = out.json()
    assert mine["mine"] and mine["checkout"]["member_id"] == cast["member"] and mine["checkout"]["note"] == "redrafting the indemnity"
    assert mine["checkout"]["overdue"] is False

    theirs = _status(client, cast["lead"], did)
    assert not theirs["mine"] and not theirs["can_check_out"] and theirs["can_release"]
    again = client.post(f"{E}/{did}/checkout", json={}, headers=as_member(cast["lead"]))
    assert again.status_code == 409 and again.json()["detail"]["reason"] == "checked_out"
    refused = _version(client, cast["lead"], did)
    assert refused.status_code == 409 and "has this document checked out" in refused.json()["detail"]["message"]
    assert client.get(f"/api/documents/{did}", headers=as_member(cast["reader"])).status_code == 200
    detail = client.get(f"/api/documents/{did}", headers=as_member(cast["lead"])).json()
    assert (detail.get("document") or detail)["checkout"]["member_id"] == cast["member"]


def test_someone_who_can_only_read_cannot_check_out(client, cast, doc):
    r = client.post(f"{E}/{doc['id']}/checkout", json={}, headers=as_member(cast["reader"]))
    assert r.status_code == 403
    assert _status(client, cast["reader"], doc["id"])["can_check_out"] is False


def test_check_in_makes_the_next_version_and_frees_the_document(client, cast, doc):
    did = doc["id"]
    assert client.post(f"{E}/{did}/checkout", json={}, headers=as_member(cast["member"])).status_code == 200
    not_mine = client.post(f"{E}/{did}/checkin", data={"note": "mine"}, files=_file(), headers=as_member(cast["lead"]))
    assert not_mine.status_code == 409
    back = client.post(f"{E}/{did}/checkin", data={"note": "indemnity capped at fees"}, files=_file(), headers=as_member(cast["member"]))
    assert back.status_code == 201, back.text
    assert back.json()["version_number"] == 2 and back.json()["checkout"] is None
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    log = _commits(client, cast["lead"], did)
    assert log[0]["version_number"] == 2 and log[0]["message"] == "indemnity capped at fees" and log[0]["is_current"]
    assert _version(client, cast["lead"], did).status_code == 201  # free again
    events = [e["action"] for e in client.get(f"{E}/{did}/history", headers=as_member(cast["lead"])).json()["items"]]
    assert "checkout" in events and "checkin" in events


def test_check_in_can_keep_the_document_checked_out(client, cast, doc):
    did = doc["id"]
    assert client.post(f"{E}/{did}/checkout", json={}, headers=as_member(cast["member"])).status_code == 200
    r = client.post(f"{E}/{did}/checkin", data={"note": "interim save", "keep_checked_out": "true"}, files=_file(), headers=as_member(cast["member"]))
    assert r.status_code == 201, r.text
    assert r.json()["mine"] is True and r.json()["checkout"]["member_id"] == cast["member"]


def test_cancelling_gives_the_document_back_without_a_version(client, cast, doc):
    did = doc["id"]
    assert client.delete(f"{E}/{did}/checkout", headers=as_member(cast["member"])).status_code == 409  # nothing to cancel
    assert client.post(f"{E}/{did}/checkout", json={}, headers=as_member(cast["member"])).status_code == 200
    assert client.delete(f"{E}/{did}/checkout", headers=as_member(cast["lead"])).status_code == 409   # not theirs to cancel
    r = client.delete(f"{E}/{did}/checkout", headers=as_member(cast["member"]))
    assert r.status_code == 200 and r.json()["checkout"] is None
    assert len(_commits(client, cast["lead"], did)) == 1


def test_releasing_someone_elses_check_out_needs_standing_and_a_reason(client, cast, doc):
    did = doc["id"]
    assert client.post(f"{E}/{did}/checkout", json={}, headers=as_member(cast["member"])).status_code == 200
    why = {"reason": "on leave until November"}
    assert client.post(f"{E}/{did}/checkout/release", json=why, headers=as_member(cast["reader"])).status_code == 403
    assert client.post(f"{E}/{did}/checkout/release", json={"reason": ""}, headers=as_member(cast["lead"])).status_code == 422
    r = client.post(f"{E}/{did}/checkout/release", json=why, headers=as_member(cast["lead"]))
    assert r.status_code == 200 and r.json()["checkout"] is None
    with connect() as conn:
        logged = conn.execute("SELECT detail FROM audit_events WHERE action = 'document.checkout.release' AND object_id = %s", (did,)).fetchone()
    assert logged["detail"]["reason"] == why["reason"] and logged["detail"]["from_member_id"] == cast["member"]

    # An administrator who can read the matter may release too, by permission rather than by place on the matter.
    assert client.post(f"{E}/{did}/checkout", json={}, headers=as_member(cast["member"])).status_code == 200
    assert _status(client, cast["admin"], did)["can_release"] is True
    assert client.post(f"{E}/{did}/checkout/release", json=why, headers=as_member(cast["admin"])).status_code == 200


def test_checked_out_lists_and_overdue(client, cast, doc):
    did = doc["id"]
    assert client.post(f"{E}/{did}/checkout", json={"days": 2}, headers=as_member(cast["member"])).status_code == 200
    mine = client.get("/api/editor/checked-out", headers=as_member(cast["member"])).json()["items"]
    assert [r["document_id"] for r in mine if r["document_id"] == did] == [did]
    assert did not in [r["document_id"] for r in client.get("/api/editor/checked-out", headers=as_member(cast["lead"])).json()["items"]]
    everyone = client.get("/api/editor/checked-out?scope=all", headers=as_member(cast["lead"])).json()["items"]
    row = next(r for r in everyone if r["document_id"] == did)
    assert row["name"] and row["overdue"] is False and row["matter_id"] == doc["matter"]
    assert did not in [r["document_id"] for r in client.get("/api/editor/checked-out?scope=all&overdue=true", headers=as_member(cast["lead"])).json()["items"]]

    with connect() as conn:
        conn.execute("UPDATE document_checkouts SET due_at = now() - interval '1 day' WHERE document_id = %s", (did,))
        conn.commit()
    late = client.get("/api/editor/checked-out?scope=all&overdue=true", headers=as_member(cast["lead"])).json()["items"]
    assert did in [r["document_id"] for r in late]

    listed = client.get(f"/api/documents?matter_id={doc['matter']}&checked_out=mine", headers=as_member(cast["member"])).json()["items"]
    assert len(listed) == 1 and listed[0]["checked_out_by"] == cast["member"] and listed[0]["checkout_overdue"] is True
    assert client.get(f"/api/documents?matter_id={doc['matter']}&checked_out=mine", headers=as_member(cast["lead"])).json()["items"] == []
    assert len(client.get(f"/api/documents?matter_id={doc['matter']}&checked_out=any", headers=as_member(cast["lead"])).json()["items"]) == 1
    assert client.post(f"{E}/{did}/checkout", json={"days": 91}, headers=as_member(cast["member"])).status_code == 422


def test_a_checked_out_document_cannot_be_archived_by_someone_else(client, cast, doc):
    did = doc["id"]
    assert client.post(f"{E}/{did}/checkout", json={}, headers=as_member(cast["member"])).status_code == 200
    r = client.post(f"/api/documents/{did}/archive", json={"reason": "filed in the wrong matter"}, headers=as_member(cast["lead"]))
    assert r.status_code == 409 and "checked out" in r.text
    assert client.delete(f"{E}/{did}/checkout", headers=as_member(cast["member"])).status_code == 200
    assert client.post(f"/api/documents/{did}/archive", json={"reason": "filed in the wrong matter"}, headers=as_member(cast["lead"])).status_code == 200


# ── new versions ─────────────────────────────────────────────────────────────

def test_a_new_version_needs_a_note_when_the_firm_says_so(client, cast, doc):
    did = doc["id"]
    assert _version(client, cast["member"], did, note="").status_code == 201  # the suite runs with the rule pinned off
    on = client.put("/api/settings/documents.require_version_comment", json={"value": True}, headers=as_member(cast["admin"]))
    assert on.status_code == 200, on.text
    assert _status(client, cast["member"], did)["note_required"] is True
    bare = _version(client, cast["member"], did, note="  ")
    assert bare.status_code == 422 and bare.json()["detail"]["reason"] == "note_required"
    assert _version(client, cast["member"], did, note="fixed the date").status_code == 201
    assert client.post(f"{E}/{did}/checkout", json={}, headers=as_member(cast["member"])).status_code == 200
    assert client.post(f"{E}/{did}/checkin", data={"note": ""}, files=_file(), headers=as_member(cast["member"])).status_code == 422
    assert _status(client, cast["member"], did)["mine"] is True  # a refused check-in leaves it checked out


def test_a_new_version_takes_any_accepted_file_type_and_refuses_the_rest(client, cast, doc):
    did = doc["id"]
    sheet = client.post(f"{E}/{did}/versions", data={"note": "as a table"}, headers=as_member(cast["member"]),
                        files={"file": ("figures.csv", io.BytesIO(b"item,amount\nfees,1200\n"), "text/csv")})
    assert sheet.status_code == 201, sheet.text
    bad = client.post(f"{E}/{did}/versions", data={"note": "no"}, headers=as_member(cast["member"]),
                      files={"file": ("tool.exe", io.BytesIO(b"MZ\x90\x00binary"), "application/octet-stream")})
    assert bad.status_code == 415
    lying = client.post(f"{E}/{did}/versions", data={"note": "no"}, headers=as_member(cast["member"]),
                        files={"file": ("scan.pdf", io.BytesIO(b"this is not a pdf"), "application/pdf")})
    assert lying.status_code == 415


def test_a_new_version_does_not_change_what_people_said_the_document_is(client, cast, doc):
    did = doc["id"]
    said = client.patch(f"/api/documents/{did}/profile", json={"changes": {"status": "Final"}}, headers=as_member(cast["lead"]))
    assert said.status_code == 200, said.text
    assert _version(client, cast["member"], did).status_code == 201
    with connect() as conn:
        assert conn.execute("SELECT status FROM documents WHERE document_id = %s", (did,)).fetchone()["status"] == "Final"


# ── official and locked versions ─────────────────────────────────────────────

def test_one_version_at_a_time_is_the_official_one(client, cast, doc):
    did = doc["id"]
    assert _version(client, cast["member"], did).status_code == 201
    v2, v1 = (c["version_id"] for c in _commits(client, cast["lead"], did))
    assert client.put(f"{E}/{did}/versions/{v1}/official", headers=as_member(cast["reader"])).status_code == 403
    assert client.put(f"{E}/{did}/versions/{v1}/official", headers=as_member(cast["member"])).status_code == 200
    assert client.put(f"{E}/{did}/versions/{v2}/official", headers=as_member(cast["member"])).status_code == 200
    marks = {c["version_id"]: c["is_official"] for c in _commits(client, cast["lead"], did)}
    assert marks == {v1: False, v2: True}
    assert client.put(f"{E}/{did}/versions/VER-NOPE/official", headers=as_member(cast["member"])).status_code == 404
    assert client.delete(f"{E}/{did}/official", headers=as_member(cast["member"])).status_code == 200
    assert not any(c["is_official"] for c in _commits(client, cast["lead"], did))


def test_a_locked_version_cannot_be_deleted_until_it_is_unlocked(client, cast, doc):
    did = doc["id"]
    assert _version(client, cast["member"], did).status_code == 201
    v1 = _commits(client, cast["lead"], did)[1]["version_id"]
    lead, member = as_member(cast["lead"]), as_member(cast["member"])
    assert client.post(f"{E}/{did}/versions/{v1}/lock", json={"reason": "as signed"}, headers=member).status_code == 403
    assert client.post(f"{E}/{did}/versions/{v1}/lock", json={"reason": "as signed"}, headers=lead).status_code == 200
    assert client.post(f"{E}/{did}/versions/{v1}/lock", json={}, headers=lead).status_code == 409
    row = _commits(client, cast["lead"], did)[1]
    assert row["locked_at"] and row["lock_reason"] == "as signed" and row["locked_by_name"]

    purge = client.post(f"{E}/{did}/versions/{v1}/purge", json={"reason": "client asked"}, headers=lead)
    assert purge.status_code == 409 and purge.json()["detail"]["reason"] == "locked"
    assert client.post(f"{E}/{did}/versions/{v1}/unlock", json={"reason": ""}, headers=lead).status_code == 422
    assert client.post(f"{E}/{did}/versions/{v1}/unlock", json={"reason": "locked by mistake"}, headers=lead).status_code == 200
    assert client.post(f"{E}/{did}/versions/{v1}/purge", json={"reason": "client asked"}, headers=lead).status_code == 200
