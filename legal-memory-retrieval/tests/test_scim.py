"""Directory provisioning over SCIM 2.0 (plan 25 S5)."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.config import settings
from app.db.connection import connect

ADMIN = "MEM-00011"


@pytest.fixture
def directory(seeded, client, monkeypatch):
    """A directory service account's key; the API with sign-in on, as the directory sees it."""
    r = client.post("/api/keys/service-accounts", json={"purpose": "scim", "name": f"Entra test {uuid.uuid4().hex[:6]}"},
                    headers={"X-Member-Id": ADMIN})
    assert r.status_code == 201, r.text
    sa = r.json()
    monkeypatch.setattr(settings, "auth_enabled", True)
    web = TestClient(app, headers={"Authorization": f"Bearer {sa['secret']}"})
    made: dict[str, list[str]] = {"users": [], "teams": []}
    yield web, made, sa
    with connect() as conn:
        conn.execute("DELETE FROM team_members WHERE team_id = ANY(%s)", (made["teams"],))
        conn.execute("DELETE FROM teams WHERE team_id = ANY(%s)", (made["teams"],))
        for mid in made["users"]:
            conn.execute("DELETE FROM member_roles WHERE member_id = %s", (mid,))
            conn.execute("UPDATE members SET active = false, email = NULL WHERE member_id = %s", (mid,))
        conn.execute("UPDATE api_keys SET revoked_at = now() WHERE key_id = %s", (sa["key_id"],))
        conn.execute("UPDATE members SET active = false WHERE member_id = %s", (sa["member_id"],))
        conn.commit()


def _user(web, made, **extra):
    tag = uuid.uuid4().hex[:8]
    body = {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"], "userName": f"scim.{tag}@harbourchambers.int",
            "name": {"givenName": "Sam", "familyName": f"Directory {tag}"}, "externalId": f"ext-{tag}", "active": True, **extra}
    r = web.post("/scim/v2/Users", json=body)
    assert r.status_code == 201, r.text
    made["users"].append(r.json()["id"])
    return r.json()


def test_the_directory_finds_creates_and_reads_people(directory):
    web, made, _ = directory
    u = _user(web, made)
    assert u["active"] and u["displayName"].startswith("Sam Directory") and r_ok(web.get(f"/scim/v2/Users/{u['id']}"))
    found = web.get("/scim/v2/Users", params={"filter": f'userName eq "{u["userName"]}"'}).json()
    assert found["totalResults"] == 1 and found["Resources"][0]["id"] == u["id"]
    by_ext = web.get("/scim/v2/Users", params={"filter": f'externalId eq "{u["externalId"]}"'}).json()
    assert by_ext["Resources"][0]["id"] == u["id"]
    assert web.post("/scim/v2/Users", json={"userName": u["userName"]}).status_code == 409
    assert web.get("/scim/v2/Users", params={"filter": 'name.familyName co "x"'}).status_code == 400


def r_ok(r):
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/scim+json")
    return True


def test_deactivating_in_the_directory_ends_access_at_once(directory, client, monkeypatch):
    web, made, _ = directory
    u = _user(web, made)
    key = client.post("/api/keys", json={"label": "their tool"}, headers={"X-Member-Id": u["id"]})  # auth is on: refused
    assert key.status_code == 401
    with connect() as conn:
        conn.execute("INSERT INTO api_keys (member_id, key_hash, label) VALUES (%s, %s, 'pre-existing')", (u["id"], uuid.uuid4().hex))
        conn.commit()
    r = web.patch(f"/scim/v2/Users/{u['id']}", json={"schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
                                                     "Operations": [{"op": "replace", "path": "active", "value": False}]})
    assert r.status_code == 200 and r.json()["active"] is False
    with connect() as conn:
        live = conn.execute("SELECT count(*) AS n FROM api_keys WHERE member_id = %s AND revoked_at IS NULL", (u["id"],)).fetchone()["n"]
        row = conn.execute("SELECT active FROM members WHERE member_id = %s", (u["id"],)).fetchone()
    assert live == 0 and row["active"] is False
    # Entra's other shape: a replace with no path.
    r = web.patch(f"/scim/v2/Users/{u['id']}", json={"Operations": [{"op": "Replace", "value": {"active": True}}]})
    assert r.json()["active"] is True
    # DELETE deactivates; the person is kept.
    assert web.delete(f"/scim/v2/Users/{u['id']}").status_code == 204
    with connect() as conn:
        assert conn.execute("SELECT active FROM members WHERE member_id = %s", (u["id"],)).fetchone()["active"] is False


def test_groups_become_teams_and_give_their_roles(directory, client, monkeypatch):
    web, made, _ = directory
    a, b = _user(web, made), _user(web, made)
    g = web.post("/scim/v2/Groups", json={"displayName": f"Litigation {uuid.uuid4().hex[:6]}", "externalId": f"grp-{uuid.uuid4().hex[:6]}",
                                          "members": [{"value": a["id"]}]})
    assert g.status_code == 201, g.text
    team = g.json()["id"]
    made["teams"].append(team)
    monkeypatch.setattr(settings, "auth_enabled", False)  # the administrator's own calls, in development sign-in
    assert client.put(f"/api/admin/teams/{team}/roles", json={"roles": ["fee_earner"]}, headers={"X-Member-Id": "MEM-00002"}).status_code == 403
    assert client.put(f"/api/admin/teams/{team}/roles", json={"roles": ["firm_admin"]}, headers={"X-Member-Id": ADMIN}).status_code == 422
    assert client.put(f"/api/admin/teams/{team}/roles", json={"roles": ["fee_earner"]}, headers={"X-Member-Id": ADMIN}).status_code == 200
    monkeypatch.setattr(settings, "auth_enabled", True)

    def roles(mid):
        with connect() as conn:
            return {r["role_key"] for r in conn.execute("SELECT role_key FROM member_roles WHERE member_id = %s", (mid,))}

    assert "fee_earner" in roles(a["id"]) and "fee_earner" not in roles(b["id"])
    web.patch(f"/scim/v2/Groups/{team}", json={"Operations": [{"op": "add", "path": "members", "value": [{"value": b["id"]}]},
                                                             {"op": "remove", "path": f'members[value eq "{a["id"]}"]'}]})
    assert "fee_earner" in roles(b["id"]) and "fee_earner" not in roles(a["id"])
    listed = web.get(f"/scim/v2/Groups/{team}").json()
    assert [m["value"] for m in listed["members"]] == [b["id"]]
    assert web.delete(f"/scim/v2/Groups/{team}").status_code == 204
    assert "fee_earner" not in roles(b["id"])
    made["teams"].remove(team)


def test_a_directory_key_reaches_nothing_but_provisioning(directory):
    web, _, _ = directory
    assert web.get("/api/matters").status_code == 403
    assert web.get("/api/documents").status_code == 403
    assert web.get("/scim/v2/ServiceProviderConfig").json()["patch"]["supported"] is True


def test_a_person_key_cannot_provision(client, seeded, monkeypatch):
    k = client.post("/api/keys", json={"label": "not a directory"}, headers={"X-Member-Id": ADMIN}).json()
    monkeypatch.setattr(settings, "auth_enabled", True)
    web = TestClient(app, headers={"Authorization": f"Bearer {k['secret']}"})
    try:
        r = web.get("/scim/v2/Users")
        assert r.status_code == 403  # provisioning is the directory account's alone, not an administrator's
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM api_keys WHERE key_id = %s", (k["key_id"],))
            conn.commit()
