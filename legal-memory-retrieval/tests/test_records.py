"""Plan 21 S14: retention schedules, legal holds, declared records, disposal with two people, client-file export.

Through the HTTP API against the real database. People, schedules, holds and matters made here are removed.
"""
from __future__ import annotations

import io
import uuid
import zipfile
from datetime import timedelta

import pytest

from app import clock  # the firm's day, which the app uses (CI runs in UTC)
from app import access
from app.db.connection import connect
from tests.conftest import as_member

CLIENT = "CLI-00901"  # Acme Technologies (active)
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")
R = "/api/records"


@pytest.fixture(scope="module")
def world(seeded, client):
    from app.documents.editing import wait_for_indexing
    from app.ingest.purge import purge_documents

    with connect() as conn:
        boss = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'firm_admin' AND m.active ORDER BY 1")
            if access.has_permission(conn, r["member_id"], "users.manage")]
        partners = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'partner' AND m.active ORDER BY 1")
            if access.member_roles(conn, r["member_id"]) == ["partner"]]
        earners = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'fee_earner' AND m.active ORDER BY 1")
            if access.member_roles(conn, r["member_id"]) == ["fee_earner"]]
    if not boss or not partners or len(earners) < 2:
        pytest.skip("needs an administrator, a partner and two fee earners")
    tag = uuid.uuid4().hex[:6]
    made = {}
    for key in ("rm", "rm2"):
        r = client.post("/api/people", headers=as_member(boss[0]), json={"name": f"Records Test {key} {tag}", "role": "Records", "roles": ["records_manager"]})
        assert r.status_code == 201, r.text
        made[key] = r.json()["member_id"]
    box = {"boss": boss[0], "lead": partners[0], "member": earners[0], "outsider": earners[1], **made, "tag": tag, "matters": [], "schedules": [], "holds": []}
    yield box
    wait_for_indexing()
    with connect() as conn:
        conn.execute("DELETE FROM legal_holds WHERE hold_id = ANY(%s)", (box["holds"],))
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
            conn.execute("DELETE FROM matter_tombstones WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM retention_schedules WHERE schedule_id = ANY(%s) OR name LIKE %s", (box["schedules"], f"T14 %{tag}%"))
        conn.execute("UPDATE retention_schedules SET is_default = true WHERE schedule_id = 'RET-DEFAULT' AND NOT EXISTS (SELECT 1 FROM retention_schedules WHERE is_default)")
        for pid in made.values():
            for t in ("matter_members", "member_roles", "team_members", "api_keys", "member_recents"):
                conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (pid,))
            conn.execute("DELETE FROM members WHERE member_id = %s", (pid,))
        conn.commit()


def _matter(client, world, matter_type="General", mode="team", docs=0, close=False) -> str:
    from app.documents.editing import wait_for_indexing

    r = client.post("/api/matters", headers=as_member(world["lead"]), json={
        "title": f"Records test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "matter_type": matter_type,
        "access_mode": mode, "lead_member_id": world["lead"], "team": [{"member_id": world["member"], "role": "Associate"}]})
    assert r.status_code == 201, r.text
    mid = r.json()["matter_id"]
    world["matters"].append(mid)
    wait_for_indexing()
    for _ in range(docs):
        _doc(client, world, mid)
    if close:
        assert client.post(f"/api/matters/{mid}/close", json={"outcome": "Completed"}, headers=as_member(world["lead"])).status_code == 200
    return mid


def _doc(client, world, mid, who="member") -> str:
    from app.documents.editing import wait_for_indexing

    up = client.post("/api/uploads/batches", data={"matter_id": mid}, headers=as_member(world[who]),
                     files=[("files", (f"paper-{uuid.uuid4().hex[:8]}.txt", io.BytesIO(f"A paper. {uuid.uuid4().hex}".encode()), "text/plain"))])
    assert up.status_code == 200, up.text
    assert client.post(f"/api/uploads/batches/{up.json()['batch_id']}/run", headers=as_member(world[who])).status_code == 200
    wait_for_indexing()
    with connect() as conn:
        return conn.execute("SELECT document_id FROM upload_batch_files WHERE batch_id = %s", (up.json()["batch_id"],)).fetchone()["document_id"]


def _schedule(client, world, **body) -> dict:
    r = client.post(f"{R}/schedules", json=body, headers=as_member(world["rm"]))
    assert r.status_code == 201, r.text
    world["schedules"].append(r.json()["schedule_id"])
    return r.json()


def _past_due(client, world, mid) -> None:
    yesterday = (clock.today() - timedelta(days=1)).isoformat()
    r = client.put(f"{R}/matters/{mid}/retention", json={"due": yesterday, "reason": "test: period ended"}, headers=as_member(world["rm"]))
    assert r.status_code == 200, r.text


# ── schedules ────────────────────────────────────────────────────────────────

def test_schedules_are_for_records_management_and_one_is_the_default(client, world):
    rm, tag = as_member(world["rm"]), world["tag"]
    assert client.get(f"{R}/schedules", headers=as_member(world["lead"])).status_code == 403
    listed = client.get(f"{R}/schedules", headers=rm).json()["items"]
    assert sum(1 for s in listed if s["is_default"]) == 1
    s = _schedule(client, world, name=f"T14 Litigation {tag}", years=12, action="destroy", matter_types=[f"Lit{tag}", f" Lit{tag} "])
    assert s["years"] == 12 and s["action"] == "destroy" and s["matter_types"] == [f"Lit{tag}"] and s["starts_from"] == "closed" and not s["is_default"]
    for bad in ({"name": "x", "years": 5}, {"name": f"T14 bad {tag}", "years": 101}, {"name": f"T14 bad {tag}", "years": 5, "action": "shred"},
                {"name": f"T14 bad {tag}", "years": 5, "starts_from": "never"}, {"name": f"T14 bad {tag}", "years": "ten"}, {"name": f"T14 bad {tag}", "years": 5, "extra": 1}):
        assert client.post(f"{R}/schedules", json=bad, headers=rm).status_code == 422, bad
    assert client.post(f"{R}/schedules", json={"name": f"t14 LITIGATION {tag}", "years": 3}, headers=rm).status_code == 409
    changed = client.patch(f"{R}/schedules/{s['schedule_id']}", json={"years": 10}, headers=rm)
    assert changed.status_code == 200 and changed.json()["years"] == 10 and changed.json()["name"] == f"T14 Litigation {tag}"
    default = next(x for x in listed if x["is_default"])
    assert client.patch(f"{R}/schedules/{default['schedule_id']}", json={"is_default": False}, headers=rm).status_code == 422
    assert client.delete(f"{R}/schedules/{default['schedule_id']}", headers=rm).status_code == 409
    assert client.delete(f"{R}/schedules/{s['schedule_id']}", headers=rm).status_code == 204
    world["schedules"].remove(s["schedule_id"])


def test_a_closed_matter_falls_under_its_schedule(client, world):
    rm, lead, tag = as_member(world["rm"]), as_member(world["lead"]), world["tag"]
    s = _schedule(client, world, name=f"T14 Tax {tag}", years=7, action="destroy", matter_types=[f"Tax{tag}"])
    mid = _matter(client, world, matter_type=f"Tax{tag}")
    live = client.get(f"{R}/matters/{mid}", headers=lead).json()
    assert live["retention_due"] is None and live["schedule_id"] is None and not live["is_due"] and not live["can_manage"]
    assert client.post(f"/api/matters/{mid}/close", json={"outcome": "Done", "closed_date": clock.today().isoformat()}, headers=lead).status_code == 200
    kept = client.get(f"{R}/matters/{mid}", headers=lead).json()
    today = clock.today()
    assert kept["schedule_id"] == s["schedule_id"] and kept["schedule_name"] == f"T14 Tax {tag}" and kept["action"] == "destroy"
    assert kept["retention_due"] == today.replace(year=today.year + 7).isoformat() if (today.month, today.day) != (2, 29) else True
    assert client.get(f"/api/matters/{mid}", headers=lead).json()["matter"]["record"]["schedule_name"] == f"T14 Tax {tag}"

    # Changing the schedule moves the date of matters kept under it; a date set by hand stays put.
    assert client.patch(f"{R}/schedules/{s['schedule_id']}", json={"years": 3}, headers=rm).status_code == 200
    assert client.get(f"{R}/matters/{mid}", headers=lead).json()["retention_due"].startswith(str(today.year + 3))
    assert client.put(f"{R}/matters/{mid}/retention", json={"due": "2040-01-01", "reason": "client asked"}, headers=lead).status_code == 403
    assert client.put(f"{R}/matters/{mid}/retention", json={"due": "2040-01-01", "reason": ""}, headers=rm).status_code == 422
    assert client.put(f"{R}/matters/{mid}/retention", json={"due": "soon", "reason": "client asked"}, headers=rm).status_code == 422
    fixed = client.put(f"{R}/matters/{mid}/retention", json={"due": "2040-01-01", "reason": "client asked"}, headers=rm).json()
    assert fixed["retention_due"] == "2040-01-01" and fixed["retention_fixed"] is True
    assert client.patch(f"{R}/schedules/{s['schedule_id']}", json={"years": 5}, headers=rm).status_code == 200
    assert client.get(f"{R}/matters/{mid}", headers=lead).json()["retention_due"] == "2040-01-01"
    back = client.put(f"{R}/matters/{mid}/retention", json={"due": None, "reason": "back to the schedule"}, headers=rm).json()
    assert back["retention_fixed"] is False and back["retention_due"].startswith(str(today.year + 5))

    # Reopened: live again, nothing due. A matter of another type takes the default schedule.
    assert client.post(f"/api/matters/{mid}/reopen", json={"reason": "appeal"}, headers=lead).status_code == 200
    assert client.get(f"{R}/matters/{mid}", headers=lead).json()["retention_due"] is None
    other = _matter(client, world, close=True)
    assert client.get(f"{R}/matters/{other}", headers=lead).json()["schedule_id"] != s["schedule_id"]
    assert client.get(f"{R}/matters/{other}", headers=as_member(world["outsider"])).status_code == 404


# ── legal holds ──────────────────────────────────────────────────────────────

def test_nothing_under_a_legal_hold_can_be_deleted(client, world):
    rm, lead, member = as_member(world["rm"]), as_member(world["lead"]), as_member(world["member"])
    mid = _matter(client, world)
    did = _doc(client, world, mid)
    assert client.post(f"/api/editor/documents/{did}/versions", data={"note": "v2"}, headers=member,
                       files={"file": ("p.txt", io.BytesIO(b"second version"), "text/plain")}).status_code == 201
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    v1 = client.get(f"/api/editor/documents/{did}/commits", headers=lead).json()
    v1 = (v1["items"] if isinstance(v1, dict) else v1)[1]["version_id"]
    empty = _matter(client, world)

    assert client.post(f"{R}/holds", json={"name": "x", "reason": "litigation", "matter_ids": [mid]}, headers=rm).status_code == 422
    assert client.post(f"{R}/holds", json={"name": f"T14 hold {world['tag']}", "reason": "litigation", "matter_ids": [mid]}, headers=lead).status_code == 403
    assert client.post(f"{R}/holds", json={"name": f"T14 hold {world['tag']}", "reason": "litigation", "matter_ids": ["MTR-NOPE"]}, headers=rm).status_code == 404
    hold = client.post(f"{R}/holds", json={"name": f"T14 hold {world['tag']}", "reason": "Regulator's inquiry", "matter_ids": [mid, empty]}, headers=rm)
    assert hold.status_code == 201, hold.text
    hid = hold.json()["hold_id"]
    world["holds"].append(hid)
    assert sorted(i["matter_id"] for i in hold.json()["items"]) == sorted([mid, empty])
    seen = client.get(f"{R}/matters/{mid}", headers=lead).json()
    assert seen["on_hold"] and [h["name"] for h in seen["holds"]] == [f"T14 hold {world['tag']}"]
    assert client.get(f"/api/documents/{did}", headers=member).json().get("record", {}).get("on_hold") is True

    refused = (
        client.post(f"/api/documents/{did}/archive", json={"reason": "wrong matter"}, headers=lead),
        client.post(f"/api/editor/documents/{did}/versions/{v1}/purge", json={"reason": "client asked"}, headers=lead),
        client.request("DELETE", f"/api/matters/{empty}", json={"reason": "opened by mistake"}, headers=as_member(world["boss"])),
    )
    for r in refused:
        assert r.status_code == 409 and "legal hold" in r.text, r.text
    # Work goes on: a held matter still takes documents and new versions.
    assert _doc(client, world, mid)
    assert client.get(f"{R}/holds", headers=rm).json()["items"][0]["matters"] >= 1

    assert client.post(f"{R}/holds/{hid}/matters/{empty}/remove", json={"reason": ""}, headers=rm).status_code == 422
    assert client.post(f"{R}/holds/{hid}/matters/{empty}/remove", json={"reason": "not in scope after all"}, headers=rm).status_code == 200
    assert client.request("DELETE", f"/api/matters/{empty}", json={"reason": "opened by mistake"}, headers=as_member(world["boss"])).status_code == 200
    assert client.post(f"{R}/holds/{hid}/release", json={"reason": "x"}, headers=rm).status_code == 422
    assert client.post(f"{R}/holds/{hid}/release", json={"reason": "inquiry closed"}, headers=rm).status_code == 200
    assert client.post(f"{R}/holds/{hid}/release", json={"reason": "inquiry closed"}, headers=rm).status_code == 409
    assert client.post(f"{R}/holds/{hid}/matters", json={"matter_ids": [mid]}, headers=rm).status_code == 409
    assert client.get(f"{R}/matters/{mid}", headers=lead).json()["on_hold"] is False
    assert client.post(f"/api/editor/documents/{did}/versions/{v1}/purge", json={"reason": "client asked"}, headers=lead).status_code == 200
    assert hid not in [h["hold_id"] for h in client.get(f"{R}/holds", headers=rm).json()["items"]]
    assert hid in [h["hold_id"] for h in client.get(f"{R}/holds?released=true", headers=rm).json()["items"]]


# ── declared records ─────────────────────────────────────────────────────────

def test_a_declared_record_is_kept_exactly_as_it_is(client, world):
    rm, lead, member = as_member(world["rm"]), as_member(world["lead"]), as_member(world["member"])
    mid = _matter(client, world, mode="open")
    did = _doc(client, world, mid)
    before = client.get(f"{R}/documents/{did}", headers=member).json()
    assert before == {**before, "is_record": False, "can_declare": True, "can_undeclare": False}
    assert client.post(f"{R}/documents/{did}/declare", json={}, headers=as_member(world["outsider"])).status_code == 403     # reads it, cannot edit
    done = client.post(f"{R}/documents/{did}/declare", json={"reason": "as executed"}, headers=member)
    assert done.status_code == 200 and done.json()["is_record"] and done.json()["record_reason"] == "as executed" and done.json()["record_by_name"]
    assert client.post(f"{R}/documents/{did}/declare", json={}, headers=member).status_code == 409

    upload = client.post(f"/api/editor/documents/{did}/versions", data={"note": "tidy"}, headers=member,
                         files={"file": ("p.txt", io.BytesIO(b"changed"), "text/plain")})
    assert upload.status_code == 409 and upload.json()["detail"]["reason"] == "record"
    assert client.post(f"/api/editor/documents/{did}/checkout", json={}, headers=member).status_code == 409
    assert client.post(f"/api/documents/{did}/archive", json={"reason": "not needed"}, headers=lead).status_code == 409
    assert client.get(f"/api/documents/{did}", headers=member).status_code == 200                                           # still read
    detail = client.get(f"/api/documents/{did}", headers=member).json()
    assert (detail.get("document") or detail)["record"]["is_record"] is True

    assert client.post(f"{R}/documents/{did}/undeclare", json={"reason": "declared by mistake"}, headers=lead).status_code == 403
    assert client.post(f"{R}/documents/{did}/undeclare", json={"reason": ""}, headers=rm).status_code == 422
    assert client.post(f"{R}/documents/{did}/undeclare", json={"reason": "declared by mistake"}, headers=rm).json()["is_record"] is False
    assert client.post(f"/api/editor/documents/{did}/versions", data={"note": "tidy"}, headers=member,
                       files={"file": ("p.txt", io.BytesIO(b"changed"), "text/plain")}).status_code == 201
    history = [e["action"] for e in client.get(f"/api/editor/documents/{did}/history", headers=lead).json()["items"]]
    assert "record.declare" in history and "record.undeclare" in history


# ── disposal ─────────────────────────────────────────────────────────────────

def test_disposal_takes_two_people_and_leaves_a_certificate(client, world):
    rm, rm2, lead = as_member(world["rm"]), as_member(world["rm2"]), as_member(world["lead"])
    mid = _matter(client, world, docs=2, close=True)
    assert client.post(f"{R}/matters/{mid}/disposition", json={"action": "destroy"}, headers=rm).status_code == 409        # its period has not ended
    _past_due(client, world, mid)
    assert mid in [m["matter_id"] for m in client.get(f"{R}/due", headers=rm).json()["items"]]
    assert client.get(f"{R}/due", headers=lead).status_code == 403
    assert client.post(f"{R}/matters/{mid}/disposition", json={"action": "destroy"}, headers=lead).status_code == 403
    assert client.post(f"{R}/matters/{mid}/disposition", json={"action": "shred"}, headers=rm).status_code == 422

    proposed = client.post(f"{R}/matters/{mid}/disposition", json={"action": "destroy", "note": "period ended"}, headers=rm)
    assert proposed.status_code == 201 and proposed.json()["status"] == "proposed" and proposed.json()["can_decide"] is False, proposed.text
    pid = proposed.json()["disposition_id"]
    assert client.post(f"{R}/matters/{mid}/disposition", json={"action": "destroy"}, headers=rm2).status_code == 409        # one at a time
    assert client.get(f"{R}/matters/{mid}", headers=lead).json()["pending_disposition"]["disposition_id"] == pid
    assert client.post(f"{R}/dispositions/{pid}/decision", json={"approve": True}, headers=rm).status_code == 403           # not the proposer
    assert client.post(f"{R}/dispositions/{pid}/decision", json={"approve": True}, headers=lead).status_code == 403
    waiting = next(d for d in client.get(f"{R}/dispositions", headers=rm2).json()["items"] if d["disposition_id"] == pid)
    assert waiting["can_decide"] is True
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM documents WHERE matter_id = %s", (mid,)).fetchone()["n"] == 2

    done = client.post(f"{R}/dispositions/{pid}/decision", json={"approve": True, "note": "checked: no hold, no open requests"}, headers=rm2)
    assert done.status_code == 200 and done.json()["status"] == "approved", done.text
    cert = done.json()["certificate"]
    assert cert["documents"] == 2 and len(cert["items"]) == 2 and len(cert["sha256"]) == 64
    assert cert["proposed_by"] == world["rm"] and cert["approved_by"] == world["rm2"] and cert["destroyed_on"] == clock.today().isoformat()
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM documents WHERE matter_id = %s", (mid,)).fetchone()["n"] == 0
        logged = [r["action"] for r in conn.execute("SELECT action FROM audit_events WHERE matter_id = %s AND action LIKE 'records.disposition%%' ORDER BY seq", (mid,)).fetchall()]
    assert logged == ["records.disposition.propose", "records.disposition.approve"]
    # The matter's shell stays, marked; nothing further can be proposed.
    shell = client.get(f"/api/matters/{mid}", headers=lead)
    assert shell.status_code == 200 and shell.json()["matter"]["record"]["disposition_status"] == "destroyed"
    assert client.post(f"{R}/matters/{mid}/disposition", json={"action": "destroy"}, headers=rm).status_code == 409
    assert mid not in [m["matter_id"] for m in client.get(f"{R}/due", headers=rm).json()["items"]]
    assert client.post(f"{R}/dispositions/{pid}/decision", json={"approve": True}, headers=rm2).status_code == 409


def test_a_disposal_can_be_refused_and_a_hold_stops_one(client, world):
    rm, rm2 = as_member(world["rm"]), as_member(world["rm2"])
    mid = _matter(client, world, docs=1, close=True)
    _past_due(client, world, mid)
    pid = client.post(f"{R}/matters/{mid}/disposition", json={"action": "destroy"}, headers=rm).json()["disposition_id"]
    no = client.post(f"{R}/dispositions/{pid}/decision", json={"approve": False, "note": "client may return", "extend_years": 2}, headers=rm2)
    assert no.status_code == 200 and no.json()["status"] == "refused" and no.json()["certificate"] is None
    kept = client.get(f"{R}/matters/{mid}", headers=rm).json()
    assert kept["retention_due"].startswith(str(clock.today().year + 2)) and kept["disposition_status"] == "none" and not kept["is_due"]
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM documents WHERE matter_id = %s", (mid,)).fetchone()["n"] == 1

    # Due again, proposed, then put under a hold before anyone approves: the proposal is withdrawn.
    _past_due(client, world, mid)
    pid2 = client.post(f"{R}/matters/{mid}/disposition", json={"action": "destroy"}, headers=rm).json()["disposition_id"]
    hold = client.post(f"{R}/holds", json={"name": f"T14 late hold {world['tag']}", "reason": "claim notified", "matter_ids": [mid]}, headers=rm2)
    assert hold.status_code == 201, hold.text
    world["holds"].append(hold.json()["hold_id"])
    assert client.get(f"{R}/dispositions/{pid2}", headers=rm).json()["status"] == "withdrawn"
    assert client.post(f"{R}/dispositions/{pid2}/decision", json={"approve": True}, headers=rm2).status_code == 409
    again = client.post(f"{R}/matters/{mid}/disposition", json={"action": "destroy"}, headers=rm)
    assert again.status_code == 409 and "legal hold" in again.text
    assert mid not in [m["matter_id"] for m in client.get(f"{R}/due", headers=rm).json()["items"]]


# ── client-file export ───────────────────────────────────────────────────────

def test_the_whole_file_exports_as_one_zip_with_an_index(client, world):
    mid = _matter(client, world, docs=2)
    lead = as_member(world["lead"])
    assert client.get(f"{R}/matters/{mid}/export.zip", headers=as_member(world["member"])).status_code == 403     # on the team, does not manage it
    assert client.get(f"{R}/matters/{mid}/export.zip", headers=as_member(world["outsider"])).status_code == 404
    out = client.get(f"{R}/matters/{mid}/export.zip", headers=lead)
    assert out.status_code == 200 and out.headers["content-type"] == "application/zip" and "client-file-" in out.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(out.content))
    names = z.namelist()
    files = [n for n in names if n.startswith("documents/")]
    assert len(files) == 2 and "index.csv" in names and "README.txt" in names
    index = z.read("index.csv").decode().splitlines()
    assert index[0].startswith("Number,Version,Name,Class") and len(index) == 3
    assert all(any(f in line for line in index[1:]) for f in files)
    assert z.read(files[0]).startswith(b"A paper.")
    # Records management exports any client file as its custodian.
    assert client.get(f"{R}/matters/{mid}/export.zip", headers=as_member(world["rm"])).status_code == 200
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM audit_events WHERE action = 'records.export' AND matter_id = %s", (mid,)).fetchone()["n"] == 2
