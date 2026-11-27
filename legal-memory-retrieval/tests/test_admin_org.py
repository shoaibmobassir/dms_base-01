"""Admin → Organization, a person's sign-in state, team roles, and each person's own access (plan 26)."""
from __future__ import annotations

from app.db.connection import connect

ADMIN, PARTNER = "MEM-00011", "MEM-00001"


def test_the_organization_page_is_for_administrators(client, seeded):
    assert client.get("/api/admin/organization", headers={"X-Member-Id": PARTNER}).status_code == 403
    o = client.get("/api/admin/organization", headers={"X-Member-Id": ADMIN}).json()
    assert o["firm"]["firm_id"] == "FIRM-00001"
    assert o["counts"]["people"] >= 1 and "password" in o["sign_in"]


def test_the_firm_profile_can_be_edited_and_is_audited(client, seeded):
    before = client.get("/api/admin/organization", headers={"X-Member-Id": ADMIN}).json()["profile"]
    try:
        r = client.put("/api/admin/organization", json={"name": "Harbour International Chambers (edited)", "descriptor": "Test",
                                                        "office": "The Hague"}, headers={"X-Member-Id": ADMIN})
        assert r.status_code == 200
        assert client.get("/api/system/firm", headers={"X-Member-Id": ADMIN}).json()["name"].endswith("(edited)")
        assert client.put("/api/admin/organization", json={"name": "x"}, headers={"X-Member-Id": ADMIN}).status_code == 422
        assert client.put("/api/admin/organization", json={"name": "Nope LLP"}, headers={"X-Member-Id": PARTNER}).status_code == 403
    finally:
        client.put("/api/admin/organization", json={"name": before["name"], "descriptor": before.get("descriptor"),
                                                     "office": before.get("office")}, headers={"X-Member-Id": ADMIN})


def test_an_administrator_sees_how_a_person_signs_in_but_no_secret(client, seeded):
    assert client.get(f"/api/admin/users/{PARTNER}/sign-in", headers={"X-Member-Id": "MEM-00002"}).status_code == 403
    p = client.get(f"/api/admin/users/{PARTNER}/sign-in", headers={"X-Member-Id": ADMIN}).json()
    assert {"password", "authenticator", "sso", "sessions", "keys"} <= p.keys()
    text = str(p)
    assert "hash" not in text and "secret" not in text


def test_my_access_lists_my_matters_with_level_and_reason(client, seeded):
    r = client.get("/api/access/me/matters", headers={"X-Member-Id": PARTNER}).json()
    assert r["items"], "the partner is on matters in the seeded firm"
    first = r["items"][0]
    assert first["level"] in ("read", "edit", "manage") and first["reason"]
    assert isinstance(r["screened_from"], int) and isinstance(r["teams"], list)
    catalog = client.get("/api/access/catalog", headers={"X-Member-Id": "MEM-00002"}).json()
    assert any(p["permission"] == "content.edit" for p in catalog["permissions"]) and catalog["roles"]


def test_screened_matters_are_counted_never_named(client, walls):
    w = walls[0]
    with connect() as conn:
        # Adding a screen recompiles the matter's access from matter_access. In fixture databases whose walls were
        # written straight into permissions, that recompile opens the wall, so put the row back afterwards.
        before = conn.execute("SELECT restricted, allowed_members, denied_members FROM permissions WHERE matter_id = %s",
                              (w.matter_id,)).fetchone()
        conn.execute("INSERT INTO matter_screens (matter_id, member_id, reason) VALUES (%s, %s, 'test') ON CONFLICT DO NOTHING",
                     (w.matter_id, w.outsider))
        conn.commit()
    try:
        r = client.get("/api/access/me/matters", headers={"X-Member-Id": w.outsider}).json()
        assert r["screened_from"] >= 1
        assert w.matter_id not in {m["matter_id"] for m in r["items"]}
        assert w.title not in str(r)
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM matter_screens WHERE matter_id = %s AND member_id = %s AND reason = 'test'", (w.matter_id, w.outsider))
            conn.execute("UPDATE permissions SET restricted = %s, allowed_members = %s, denied_members = %s WHERE matter_id = %s",
                         (before["restricted"], before["allowed_members"], before["denied_members"], w.matter_id))
            conn.commit()


def test_roles_given_by_a_team_follow_membership_added_by_hand(client, seeded):
    team = client.post("/api/admin/teams", json={"name": "Role test team", "kind": "custom"}, headers={"X-Member-Id": ADMIN}).json()
    tid = team["team_id"]
    try:
        assert client.put(f"/api/admin/teams/{tid}/roles", json={"roles": ["knowledge_manager"]}, headers={"X-Member-Id": ADMIN}).status_code == 200
        assert client.put(f"/api/admin/teams/{tid}/members/MEM-00002", json={"team_role": "member"}, headers={"X-Member-Id": ADMIN}).status_code in (200, 204)

        def roles():
            with connect() as conn:
                return {r["role_key"] for r in conn.execute("SELECT role_key FROM member_roles WHERE member_id = 'MEM-00002'")}

        assert "knowledge_manager" in roles()
        listed = next(t for t in client.get("/api/admin/teams", headers={"X-Member-Id": ADMIN}).json()["items"] if t["team_id"] == tid)
        assert listed["granted_roles"] == ["knowledge_manager"]
        client.delete(f"/api/admin/teams/{tid}/members/MEM-00002", headers={"X-Member-Id": ADMIN})
        assert "knowledge_manager" not in roles()
    finally:
        client.delete(f"/api/admin/teams/{tid}", headers={"X-Member-Id": ADMIN})
