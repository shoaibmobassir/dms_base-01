"""Plan 23: an opposing-team wall keeps the people of two sides apart, now and for whoever and whatever comes later.

Through the HTTP API against the real database. Everything created is removed.
"""
from __future__ import annotations

import uuid

import pytest

from app import access
from app.db.connection import connect
from tests.conftest import as_member

_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")
PEOPLE = (("risk", "risk_compliance"), ("risk2", "risk_compliance"), ("pa", "partner"), ("pb", "partner"),
          ("ann", "fee_earner"), ("ben", "fee_earner"), ("cara", "fee_earner"), ("dan", "fee_earner"), ("eve", "fee_earner"))


@pytest.fixture
def world(seeded, client):
    from app.documents.editing import wait_for_indexing

    with connect() as conn:
        boss = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'firm_admin' AND m.active ORDER BY 1")
            if access.has_permission(conn, r["member_id"], "users.manage") and access.has_permission(conn, r["member_id"], "settings.manage")]
    if not boss:
        pytest.skip("needs an administrator")
    tag = uuid.uuid4().hex[:8]
    box = {"boss": boss[0], "tag": tag, "matters": [], "clients": [], "checks": [], "walls": []}
    for key, role in PEOPLE:
        r = client.post("/api/people", headers=as_member(boss[0]), json={"name": f"Wall {key.title()} {tag}", "role": "Associate", "roles": [role]})
        assert r.status_code == 201, r.text
        box[key] = r.json()["member_id"]

    def new_client(name):
        check = client.post("/api/conflicts/check", json={"names": [name], "purpose": "new client"}, headers=as_member(box["pa"]))
        assert check.status_code == 201, check.text
        box["checks"].append(check.json()["check_id"])
        r = client.post("/api/clients", json={"name": name, "check_id": check.json()["check_id"]}, headers=as_member(box["pa"]))
        assert r.status_code == 201, r.text
        box["clients"].append(r.json()["client_id"])
        if r.json()["status"] == "prospective":
            ok = client.post(f"/api/conflicts/{check.json()['check_id']}/decision", json={"decision": "clear", "notes": "test"}, headers=as_member(box["risk"]))
            assert ok.status_code == 200, ok.text
        return r.json()["client_id"]

    def new_matter(client_id, lead, team=(), expect=201):
        r = client.post("/api/matters", headers=as_member(box[lead]), json={
            "title": f"Wall test {uuid.uuid4().hex[:6]}", "client_id": client_id, "practice_area": "Corporate", "access_mode": "open",
            "lead_member_id": box[lead], "team": [{"member_id": box[m], "role": "Associate"} for m in team]})
        assert r.status_code == expect, r.text
        if r.status_code != 201:
            return r
        box["matters"].append(r.json()["matter_id"])
        wait_for_indexing()
        return r.json()["matter_id"]

    box["new_matter"] = new_matter
    box["new_client"] = new_client
    box["a"], box["b"] = new_client(f"Kestrel Shipping {tag}"), new_client(f"Orrin Harbour Works {tag}")
    yield box
    wait_for_indexing()
    made = [box[key] for key, _ in PEOPLE]
    with connect() as conn:
        walls = [r["wall_id"] for r in conn.execute(
            "SELECT DISTINCT wall_id FROM opposing_wall_sides WHERE scope_id = ANY(%s)", (box["clients"] + box["matters"],)).fetchall()]
        conn.execute("DELETE FROM matter_screens WHERE via_wall = ANY(%s)", (walls,))
        conn.execute("DELETE FROM opposing_walls WHERE wall_id = ANY(%s)", (walls,))
        for mid in box["matters"]:
            conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
            for t in _MATTER_TABLES:
                conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM matter_tombstones WHERE client_id = ANY(%s)", (box["clients"],))
        conn.execute("DELETE FROM clients WHERE client_id = ANY(%s)", (box["clients"],))
        conn.execute("DELETE FROM conflict_checks WHERE check_id = ANY(%s)", (box["checks"],))
        for pid in made:
            for t in ("client_screens", "matter_screens", "matter_members", "member_roles", "team_members", "api_keys", "member_recents"):
                conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (pid,))
            conn.execute("DELETE FROM members WHERE member_id = %s", (pid,))
        conn.commit()


@pytest.fixture
def two_people(client, world):
    boss = as_member(world["boss"])
    assert client.put("/api/settings/walls.two_person_removal", json={"value": True}, headers=boss).status_code == 200
    yield
    assert client.put("/api/settings/walls.two_person_removal", json={"value": False}, headers=boss).status_code == 200


def _sees(client, world, who, mid) -> bool:
    return client.get(f"/api/matters/{mid}", headers=as_member(world[who])).status_code == 200


def _wall(world, **extra) -> dict:
    return {"name": f"Kestrel v Orrin {world['tag']}", "reason": "Adverse parties in the harbour arbitration",
            "label_a": "Kestrel team", "label_b": "Orrin team",
            "side_a": [{"scope": "client", "id": world["a"]}], "side_b": [{"scope": "client", "id": world["b"]}], **extra}


def test_a_wall_keeps_each_sides_people_out_of_the_other_now_and_later(client, world):
    risk = as_member(world["risk"])
    ma = world["new_matter"](world["a"], "pa", team=("ann",))
    mb = world["new_matter"](world["b"], "pb", team=("ben",))
    assert _sees(client, world, "ann", mb) and _sees(client, world, "ben", ma)     # both matters are open to the firm
    # Only Risk puts walls up or reads them.
    assert client.get("/api/access/opposing-walls", headers=as_member(world["ann"])).status_code == 403
    assert client.post("/api/access/opposing-walls", json=_wall(world), headers=as_member(world["pa"])).status_code == 403

    look = client.post("/api/access/opposing-walls/preview", json=_wall(world), headers=risk)
    assert look.status_code == 200, look.text
    assert sorted(p["member_id"] for p in look.json()["sides"]["a"]["people"]) == sorted([world["pa"], world["ann"]])
    assert look.json()["sides"]["b"]["matters"] == 1 and look.json()["on_both"] == []
    assert client.get("/api/access/opposing-walls", headers=risk).json()["items"] == [] or all(
        w["name"] != _wall(world)["name"] for w in client.get("/api/access/opposing-walls", headers=risk).json()["items"])   # a preview writes nothing

    made = client.post("/api/access/opposing-walls", json=_wall(world), headers=risk)
    assert made.status_code == 201, made.text
    wall = made.json()
    assert wall["status"] == "active" and wall["screens"] == 4 and wall["sides"]["a"]["label"] == "Kestrel team"
    assert [s["label"] for s in wall["sides"]["b"]["scopes"]] == [f"Orrin Harbour Works {world['tag']}"]
    assert not _sees(client, world, "ann", mb) and not _sees(client, world, "pa", mb)
    assert not _sees(client, world, "ben", ma) and not _sees(client, world, "pb", ma)
    assert _sees(client, world, "ann", ma) and _sees(client, world, "ben", mb) and _sees(client, world, "cara", ma) and _sees(client, world, "cara", mb)

    # A matter opened later for either client stands behind the wall from the start.
    later = world["new_matter"](world["b"], "pb")
    assert not _sees(client, world, "ann", later) and _sees(client, world, "ben", later)
    refused = world["new_matter"](world["b"], "pb", team=("ann",), expect=409)
    assert "other side of the wall" in refused.json()["detail"]["message"] if isinstance(refused.json()["detail"], dict) else "other side" in str(refused.json())

    # Someone who joins one side later is walled off from the other at once.
    joined = client.put(f"/api/matters/{ma}/team/{world['cara']}", json={"role": "Associate"}, headers=as_member(world["pa"]))
    assert joined.status_code == 200, joined.text
    assert not _sees(client, world, "cara", mb) and not _sees(client, world, "cara", later) and _sees(client, world, "cara", ma)
    # Nobody crosses: not by being staffed, not by a grant, and the screen cannot be lifted on its own.
    assert client.put(f"/api/matters/{ma}/team/{world['ben']}", json={"role": "Associate"}, headers=as_member(world["pa"])).status_code == 409
    grant = client.post(f"/api/access/matters/{ma}/grants", json={"principal_type": "member", "principal_id": world["ben"], "level": "read", "reason": "help"},
                        headers=as_member(world["pa"]))
    assert grant.status_code == 409, grant.text
    lone = client.delete(f"/api/access/matters/{mb}/screens/{world['ann']}", params={"reason": "one-off"}, headers=risk)
    assert lone.status_code == 409 and "opposing-team wall" in lone.text
    # Two clients on opposite sides cannot be made one record.
    merge = client.get(f"/api/clients/{world['a']}/merge-plan", params={"into": world["b"]}, headers=as_member(world["pa"]))
    assert merge.status_code == 409 and "opposite sides" in merge.text

    # Ending the wall (one step when the firm has no two-person rule) takes its screens down.
    assert client.post(f"/api/access/opposing-walls/{wall['wall_id']}/end", json={"reason": ""}, headers=risk).status_code == 422
    ended = client.post(f"/api/access/opposing-walls/{wall['wall_id']}/end", json={"reason": "The arbitration settled"}, headers=risk)
    assert ended.status_code == 200 and ended.json()["ended"] and ended.json()["wall"]["status"] == "ended"
    assert _sees(client, world, "ann", mb) and _sees(client, world, "ben", ma)
    assert client.post(f"/api/access/opposing-walls/{wall['wall_id']}/end", json={"reason": "again"}, headers=risk).status_code == 409
    with connect() as conn:
        events = [r["action"] for r in conn.execute(
            "SELECT action FROM audit_events WHERE object_type = 'wall' AND object_id = %s ORDER BY seq", (wall["wall_id"],)).fetchall()]
    assert events == ["access.wall.created", "access.wall.ended"]


def test_someone_who_worked_on_both_sides_is_given_one(client, world):
    risk = as_member(world["risk"])
    ma = world["new_matter"](world["a"], "pa", team=("dan",))
    mb = world["new_matter"](world["b"], "pb", team=("dan", "ben"))
    stuck = client.post("/api/access/opposing-walls", json=_wall(world), headers=risk)
    assert stuck.status_code == 409, stuck.text
    assert [(p["member_id"], p["a"], p["b"]) for p in stuck.json()["detail"]["on_both"]] == [(world["dan"], 1, 1)]
    assert _sees(client, world, "dan", mb) and client.get("/api/access/opposing-walls", headers=risk).json()["items"] == [
        w for w in client.get("/api/access/opposing-walls", headers=risk).json()["items"] if world["tag"] not in w["name"]]   # nothing was written

    made = client.post("/api/access/opposing-walls", json=_wall(world, keep={world["dan"]: "a"}), headers=risk)
    assert made.status_code == 201, made.text
    wall = made.json()
    dan = next(p for p in wall["sides"]["a"]["people"] if p["member_id"] == world["dan"])
    assert dan["placed"] and world["dan"] not in [p["member_id"] for p in wall["sides"]["b"]["people"]]
    assert _sees(client, world, "dan", ma) and not _sees(client, world, "dan", mb)
    with connect() as conn:
        left = conn.execute("SELECT ended_at < current_date AS gone FROM matter_members WHERE matter_id = %s AND member_id = %s", (mb, world["dan"])).fetchone()
    assert left["gone"]     # no longer on the other side's team

    # A person who brings the conflict with them is placed on a side by name.
    assert _sees(client, world, "eve", ma)
    placed = client.post(f"/api/access/opposing-walls/{wall['wall_id']}/people", json={"member_id": world["eve"], "side": "b", "reason": "Acted for Orrin at her last firm"},
                         headers=risk)
    assert placed.status_code == 200, placed.text
    assert not _sees(client, world, "eve", ma) and _sees(client, world, "eve", mb)
    # ... and moved to the other side later: the screens follow.
    moved = client.post(f"/api/access/opposing-walls/{wall['wall_id']}/people", json={"member_id": world["eve"], "side": "a", "reason": "Entered in error"}, headers=risk)
    assert moved.status_code == 200 and _sees(client, world, "eve", ma) and not _sees(client, world, "eve", mb)
    # The lead of an open matter on one side cannot simply be placed on the other.
    lead = client.post(f"/api/access/opposing-walls/{wall['wall_id']}/people", json={"member_id": world["pb"], "side": "a", "reason": "Moving teams"}, headers=risk)
    assert lead.status_code == 409 and "hand the matter over" in lead.text

    # A side grows: one more matter (of some third client) joins side B, and side A's people lose sight of it.
    third = world["new_matter"](world["new_client"](f"Third Party {uuid.uuid4().hex[:6]}"), "pb")
    assert _sees(client, world, "ann", third)
    grown = client.post(f"/api/access/opposing-walls/{wall['wall_id']}/sides", json={"side": "b", "scope": "matter", "id": third}, headers=risk)
    assert grown.status_code == 200, grown.text
    assert not _sees(client, world, "dan", third) and not _sees(client, world, "pa", third)
    assert client.post(f"/api/access/opposing-walls/{wall['wall_id']}/sides", json={"side": "a", "scope": "matter", "id": third}, headers=risk).status_code == 409


def test_ending_a_wall_takes_two_people_when_the_firm_says_so(client, world, two_people):
    risk, risk2 = as_member(world["risk"]), as_member(world["risk2"])
    ma = world["new_matter"](world["a"], "pa", team=("ann",))
    mb = world["new_matter"](world["b"], "pb", team=("ben",))
    wall = client.post("/api/access/opposing-walls", json=_wall(world), headers=risk).json()
    url = f"/api/access/opposing-walls/{wall['wall_id']}/end"
    asked = client.post(url, json={"reason": "Matter concluded"}, headers=risk)
    assert asked.status_code == 202 and asked.json()["wall"]["status"] == "ending" and not asked.json()["ended"]
    assert not _sees(client, world, "ann", mb)                                              # still up
    assert client.post(url, json={"reason": "me again"}, headers=risk).status_code == 403   # the same person cannot approve
    seen = next(w for w in client.get("/api/access/opposing-walls", headers=risk2).json()["items"] if w["wall_id"] == wall["wall_id"])
    assert seen["can_approve_end"] and seen["end_requested_by_name"]
    # The second person refuses: the wall stays and can be asked about again.
    no = client.post(url, json={"approve": False, "reason": "Appeal is pending"}, headers=risk2)
    assert no.status_code == 202 and no.json()["wall"]["status"] == "active" and not _sees(client, world, "ben", ma)
    assert client.post(url, json={"reason": "Appeal dismissed"}, headers=risk).status_code == 202
    yes = client.post(url, json={}, headers=risk2)
    assert yes.status_code == 200 and yes.json()["ended"] and yes.json()["wall"]["end_reason"] == "Appeal dismissed"
    assert _sees(client, world, "ann", mb) and _sees(client, world, "ben", ma)
    listed = client.get("/api/access/opposing-walls", headers=risk).json()["items"]
    assert wall["wall_id"] not in [w["wall_id"] for w in listed]
    assert wall["wall_id"] in [w["wall_id"] for w in client.get("/api/access/opposing-walls", params={"include_ended": True}, headers=risk).json()["items"]]
