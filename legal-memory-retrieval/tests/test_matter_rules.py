"""Plan 21 S8b: who can do what to a matter.

Create, read, change, staff, add documents, close, reopen, archive and delete, tried by each kind of
person (the lead, a team member, a colleague off the team, Risk, an administrator, a screened person),
through the HTTP API against the real database. Everything created here is removed.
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


@pytest.fixture(scope="module")
def cast(seeded, client):
    """The lead, a team member, colleagues off the team, and a pure administrator and a pure Risk officer
    made for this module (the seeded firm has one person holding both roles) and removed afterwards."""
    with connect() as conn:
        def holders(role):
            return [r["member_id"] for r in conn.execute(
                "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = %s AND m.active ORDER BY 1", (role,))]

        def only(m, role):
            return access.member_roles(conn, m) == [role]
        partners = [m for m in holders("partner") if only(m, "partner")]
        earners = [m for m in holders("fee_earner") if only(m, "fee_earner")]
        boss = [m for m in holders("firm_admin") if access.has_permission(conn, m, "users.manage")]
        ok = conn.execute("SELECT 1 FROM clients WHERE client_id = %s AND status = 'active'", (CLIENT,)).fetchone()
    if len(partners) < 2 or len(earners) < 3 or not boss or not ok:
        pytest.skip("needs two partners, three fee earners, an administrator and the seeded Acme client")
    hired = {}
    for key, role in (("admin", "firm_admin"), ("risk", "risk_compliance")):
        r = client.post("/api/people", headers=as_member(boss[0]),
                        json={"name": f"Rules Test {key.title()} {uuid.uuid4().hex[:6]}", "role": "Staff", "roles": [role]})
        assert r.status_code == 201, r.text
        hired[key] = r.json()["member_id"]
    yield {"lead": partners[0], "other_partner": partners[1], "member": earners[0], "outsider": earners[1],
           "screened": earners[2], **hired}
    with connect() as conn:
        for pid in hired.values():
            for t in ("matter_members", "member_roles", "team_members", "api_keys"):
                conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (pid,))
            conn.execute("DELETE FROM members WHERE member_id = %s", (pid,))
        conn.commit()


@pytest.fixture
def made():
    with connect() as conn:
        settings_before = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM firm_settings").fetchall()}
    box = {"matters": [], "batches": []}
    yield box
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    with connect() as conn:
        for mid in box["matters"]:
            docs = [r["document_id"] for r in conn.execute("SELECT document_id FROM documents WHERE matter_id = %s", (mid,))]
            if docs:
                from app.ingest.purge import purge_documents

                purge_documents(conn, docs)
            conn.execute("DELETE FROM source_file_permissions WHERE source_file_id IN (SELECT source_file_id FROM source_files WHERE matter_id = %s)", (mid,))
            conn.execute("DELETE FROM source_files WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
            conn.execute("DELETE FROM upload_batches WHERE matter_id = %s", (mid,))
            for t in _MATTER_TABLES:
                conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM matter_links WHERE related_matter_id = %s", (mid,))
            conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM matter_tombstones WHERE matter_id = ANY(%s)", (box["matters"],))
        conn.execute("DELETE FROM firm_settings")
        for key, value in settings_before.items():
            conn.execute("INSERT INTO firm_settings (key, value) VALUES (%s, %s::jsonb)", (key, json.dumps(value)))
        conn.commit()


def _new(client, cast, made, *, by="lead", mode="team", expect=201, **extra):
    body = {"title": f"Rules test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate",
            "access_mode": mode, "lead_member_id": cast["lead"], **extra}
    r = client.post("/api/matters", json=body, headers=as_member(cast[by]))
    assert r.status_code == expect, r.text
    if r.status_code != 201:
        return r.json()
    made["matters"].append(r.json()["matter_id"])
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    return r.json()


def _staffed(client, cast, made, **kw) -> str:
    """An open matter led by the lead, with one more person on its team."""
    mid = _new(client, cast, made, **kw)["matter_id"]
    r = client.put(f"/api/matters/{mid}/team/{cast['member']}", json={"role": "Associate"}, headers=as_member(cast["lead"]))
    assert r.status_code == 200, r.text
    return mid


def _upload(client, member, mid):
    name = f"note-{uuid.uuid4().hex[:8]}.txt"
    return client.post("/api/uploads/batches", data={"matter_id": mid}, headers=as_member(member),
                       files=[("files", (name, io.BytesIO(f"A note for the file. {uuid.uuid4().hex}".encode()), "text/plain"))])


def _file_one(client, cast, mid) -> None:
    up = _upload(client, cast["lead"], mid)
    assert up.status_code == 200, up.text
    run = client.post(f"/api/uploads/batches/{up.json()['batch_id']}/run", headers=as_member(cast["lead"]))
    assert run.status_code == 200, run.text
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()


def _able(client, member, mid) -> dict:
    r = client.get(f"/api/matters/{mid}", headers=as_member(member))
    assert r.status_code == 200, r.text
    return r.json()["abilities"]


def _read_only_rule(client, cast, on: bool) -> None:
    """The older suite runs with this rule pinned off (see conftest); these tests say what they need."""
    r = client.put("/api/settings/matters.closed_read_only", json={"value": on}, headers=as_member(cast["admin"]))
    assert r.status_code == 200, r.text


# ── create ───────────────────────────────────────────────────────────────────

def test_who_can_open_a_matter(client, cast, made):
    for who in ("lead", "risk", "admin"):
        _new(client, cast, made, by=who)
    refused = _new(client, cast, made, by="member", expect=403)
    assert "matters.create" in json.dumps(refused)


def test_an_administrator_who_opens_a_matter_does_not_get_to_read_a_walled_one(client, cast, made):
    """Opening a matter for the firm is clerical: it gives the administrator no place on a restricted matter."""
    mid = _new(client, cast, made, by="admin", mode="restricted")["matter_id"]
    assert client.get(f"/api/matters/{mid}", headers=as_member(cast["admin"])).status_code == 404
    assert _able(client, cast["lead"], mid)["manage"] is True


# ── read ─────────────────────────────────────────────────────────────────────

def test_who_can_see_a_matter_follows_its_access_mode(client, cast, made):
    team = _staffed(client, cast, made, mode="team")
    assert client.get(f"/api/matters/{team}", headers=as_member(cast["member"])).status_code == 200
    assert client.get(f"/api/matters/{team}", headers=as_member(cast["outsider"])).status_code == 404
    # Risk manages walls but reads a matter only when granted, like anyone else.
    assert client.get(f"/api/matters/{team}", headers=as_member(cast["risk"])).status_code == 404

    everyone = _staffed(client, cast, made, mode="open")
    seen = _able(client, cast["outsider"], everyone)
    assert seen == {"level": "read", "edit": False, "manage": False, "lifecycle": False, "read_only": False, "access": False, "delete": False}

    listed = client.get("/api/matters?limit=200", headers=as_member(cast["outsider"])).json()
    ids = {m["matter_id"] for m in listed.get("matters", listed.get("items", []))}
    assert everyone in ids and team not in ids


def test_abilities_say_what_each_person_may_do(client, cast, made):
    mid = _staffed(client, cast, made, mode="open")
    lead, member, risk = (_able(client, cast[w], mid) for w in ("lead", "member", "risk"))
    assert lead["manage"] and lead["edit"] and lead["lifecycle"] and not lead["delete"]
    assert member["edit"] and not member["manage"] and not member["lifecycle"] and not member["delete"]
    # Risk administers the matter (its access list, deleting it while empty) without a hand in its contents.
    assert risk["access"] and risk["delete"] and not risk["manage"] and not risk["edit"] and risk["level"] == "read"
    assert lead["access"] and not member["access"]
    assert _able(client, cast["admin"], mid)["delete"] is True and _able(client, cast["admin"], mid)["edit"] is False


# ── change ───────────────────────────────────────────────────────────────────

def test_details_and_team_are_for_those_who_manage_the_matter(client, cast, made):
    mid = _staffed(client, cast, made, mode="open")
    patch = {"changes": {"court": "Delhi High Court"}}
    assert client.patch(f"/api/matters/{mid}", json=patch, headers=as_member(cast["lead"])).status_code == 200
    for who in ("member", "outsider", "admin", "other_partner"):
        assert client.patch(f"/api/matters/{mid}", json=patch, headers=as_member(cast[who])).status_code == 403, who
        r = client.put(f"/api/matters/{mid}/team/{cast['outsider']}", json={"role": "Associate"}, headers=as_member(cast[who]))
        assert r.status_code == 403, who
    assert client.patch(f"/api/matters/{mid}", json=patch, headers=as_member(cast["risk"])).status_code == 403


def test_contents_are_for_the_team_not_for_everyone_who_can_read(client, cast, made):
    mid = _staffed(client, cast, made, mode="open")
    entry = {"title": "Notice served", "occurred_on": "2026-10-01"}
    assert client.post(f"/api/matters/{mid}/events", json=entry, headers=as_member(cast["member"])).status_code == 201
    assert client.post(f"/api/matters/{mid}/events", json=entry, headers=as_member(cast["outsider"])).status_code == 403
    assert _upload(client, cast["member"], mid).status_code == 200
    refused = _upload(client, cast["outsider"], mid)
    assert refused.status_code == 403 and "read this matter" in refused.text


def test_a_grant_raises_one_person_and_a_screen_shuts_one_out(client, cast, made):
    mid = _staffed(client, cast, made, mode="team")
    lead = as_member(cast["lead"])
    g = client.post(f"/api/access/matters/{mid}/grants", headers=lead,
                    json={"principal_type": "member", "principal_id": cast["outsider"], "level": "edit", "reason": "covering leave"})
    assert g.status_code == 201, g.text
    assert _able(client, cast["outsider"], mid)["edit"] is True
    assert _upload(client, cast["outsider"], mid).status_code == 200

    s = client.post(f"/api/access/matters/{mid}/screens", headers=as_member(cast["risk"]),
                    json={"member_id": cast["member"], "reason": "acted for the other side"})
    assert s.status_code == 201, s.text
    assert client.get(f"/api/matters/{mid}", headers=as_member(cast["member"])).status_code == 404
    assert _upload(client, cast["member"], mid).status_code == 404


# ── closed and archived: read-only ───────────────────────────────────────────

def test_a_closed_matter_is_read_only_until_it_is_reopened(client, cast, made):
    _read_only_rule(client, cast, True)
    mid = _staffed(client, cast, made, mode="open")
    lead = as_member(cast["lead"])
    assert client.post(f"/api/matters/{mid}/close", json={"outcome": "Settled"}, headers=as_member(cast["member"])).status_code == 403
    assert client.post(f"/api/matters/{mid}/close", json={"outcome": "Settled"}, headers=lead).status_code == 200

    able = _able(client, cast["lead"], mid)
    assert able["read_only"] and able["lifecycle"] and not able["edit"] and not able["manage"] and able["level"] == "read"
    for refused in (
        client.patch(f"/api/matters/{mid}", json={"changes": {"court": "Bombay High Court"}}, headers=lead),
        client.post(f"/api/matters/{mid}/events", json={"title": "Late entry", "occurred_on": "2026-10-02"}, headers=lead),
        _upload(client, cast["lead"], mid),
    ):
        assert refused.status_code == 409 and "read-only" in refused.text, refused.text
    assert client.get(f"/api/matters/{mid}", headers=as_member(cast["member"])).status_code == 200

    # People still leave and walls still go up on a closed matter.
    assert client.delete(f"/api/matters/{mid}/team/{cast['member']}", headers=lead).status_code in (200, 204)
    assert client.put(f"/api/access/matters/{mid}", json={"mode": "restricted"}, headers=lead).status_code == 200

    assert client.post(f"/api/matters/{mid}/reopen", json={"reason": "appeal filed"}, headers=lead).status_code == 200
    assert _able(client, cast["lead"], mid)["edit"] is True
    assert client.post(f"/api/matters/{mid}/events", json={"title": "Appeal filed", "occurred_on": "2026-10-03"}, headers=lead).status_code == 201


def test_an_archived_matter_is_read_only_and_a_firm_can_switch_the_rule_off(client, cast, made):
    _read_only_rule(client, cast, True)
    mid = _staffed(client, cast, made, mode="open")
    lead = as_member(cast["lead"])
    assert client.post(f"/api/matters/{mid}/close", json={"outcome": "Completed"}, headers=lead).status_code == 200
    assert client.post(f"/api/matters/{mid}/archive", headers=lead).status_code == 200
    late = {"title": "After the archive", "occurred_on": "2026-10-04"}
    r = client.post(f"/api/matters/{mid}/events", json=late, headers=lead)
    assert r.status_code == 409 and "archive" in r.text

    _read_only_rule(client, cast, False)
    assert client.post(f"/api/matters/{mid}/events", json=late, headers=lead).status_code == 201
    assert _able(client, cast["lead"], mid)["read_only"] is False


# ── delete ───────────────────────────────────────────────────────────────────

def test_only_an_administrator_or_risk_deletes_an_open_matter_and_a_reason_is_needed(client, cast, made):
    mid = _staffed(client, cast, made, mode="open")
    why = {"reason": "Opened twice by mistake"}
    for who in ("lead", "member", "outsider", "other_partner"):
        assert client.request("DELETE", f"/api/matters/{mid}", json=why, headers=as_member(cast[who])).status_code == 403, who
    assert client.request("DELETE", f"/api/matters/{mid}", json={"reason": "  "}, headers=as_member(cast["admin"])).status_code == 422
    assert client.request("DELETE", f"/api/matters/{mid}", json={}, headers=as_member(cast["admin"])).status_code == 422

    check = client.get(f"/api/matters/{mid}/delete-check", headers=as_member(cast["admin"])).json()
    assert check == {"allowed": True, "holds": {}}
    gone = client.request("DELETE", f"/api/matters/{mid}", json=why, headers=as_member(cast["admin"]))
    assert gone.status_code == 200 and gone.json()["deleted"] is True, gone.text
    assert client.get(f"/api/matters/{mid}", headers=as_member(cast["lead"])).status_code == 404
    with connect() as conn:
        for table in ("matter_members", "matter_grants", "matter_events", "permissions", "matter_access"):
            assert conn.execute(f"SELECT count(*) AS n FROM {table} WHERE matter_id = %s", (mid,)).fetchone()["n"] == 0, table
        logged = conn.execute("SELECT detail FROM audit_events WHERE action = 'matter.delete' AND object_id = %s", (mid,)).fetchone()
    assert logged and logged["detail"]["reason"] == why["reason"]


def test_a_matter_that_holds_documents_is_never_deleted(client, cast, made):
    mid = _staffed(client, cast, made, mode="open")
    _file_one(client, cast, mid)
    check = client.get(f"/api/matters/{mid}/delete-check", headers=as_member(cast["risk"])).json()
    assert check["allowed"] is True and check["holds"] == {"documents": 1}
    r = client.request("DELETE", f"/api/matters/{mid}", json={"reason": "no longer needed"}, headers=as_member(cast["risk"]))
    assert r.status_code == 409 and "Close and archive it instead" in r.text
    assert client.get(f"/api/matters/{mid}", headers=as_member(cast["lead"])).status_code == 200


def test_the_lead_may_delete_a_matter_that_never_opened(client, cast, made):
    on = client.put("/api/settings/matters.require_conflict_check", json={"value": True}, headers=as_member(cast["admin"]))
    assert on.status_code == 200, on.text
    m = _new(client, cast, made, mode="open")
    assert m["status"] == "Pending"
    mid = m["matter_id"]
    assert _able(client, cast["lead"], mid)["delete"] is True
    assert client.request("DELETE", f"/api/matters/{mid}", json={"reason": "wrong client"}, headers=as_member(cast["outsider"])).status_code == 403
    assert client.request("DELETE", f"/api/matters/{mid}", json={"reason": "wrong client"}, headers=as_member(cast["lead"])).status_code == 200


def test_an_administrator_cannot_delete_a_matter_they_cannot_see(client, cast, made):
    mid = _staffed(client, cast, made, mode="restricted")
    r = client.request("DELETE", f"/api/matters/{mid}", json={"reason": "tidying"}, headers=as_member(cast["admin"]))
    assert r.status_code == 404
    assert client.get(f"/api/matters/{mid}/delete-check", headers=as_member(cast["admin"])).status_code == 404


def test_a_deleted_matters_number_is_not_given_to_the_next_matter(client, cast, made):
    first = _new(client, cast, made, mode="open")
    gone = client.request("DELETE", f"/api/matters/{first['matter_id']}", json={"reason": "duplicate"}, headers=as_member(cast["admin"]))
    assert gone.status_code == 200, gone.text
    second = _new(client, cast, made, mode="open")
    assert second["matter_number"] and second["matter_number"] != first["matter_number"]
    with connect() as conn:
        left = conn.execute("SELECT matter_number, reason, deleted_by FROM matter_tombstones WHERE matter_id = %s", (first["matter_id"],)).fetchone()
        seq = lambda mid, table: conn.execute(f"SELECT client_matter_seq AS n FROM {table} WHERE matter_id = %s", (mid,)).fetchone()["n"]  # noqa: E731
        assert seq(second["matter_id"], "matters") > seq(first["matter_id"], "matter_tombstones")
        conn.execute("DELETE FROM matter_tombstones WHERE matter_id = %s", (first["matter_id"],))  # leave the seeded client's numbering as it was
        conn.commit()
    assert left == {"matter_number": first["matter_number"], "reason": "duplicate", "deleted_by": cast["admin"]}
