"""Plan 21 S11: what each role allows, read-only people, and Risk managing access without touching content.

Through the HTTP API against the real database. People, roles and matters made here are removed.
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
    """The seeded administrator and a partner, plus people made for this module with exactly one role each."""
    with connect() as conn:
        boss = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'firm_admin' AND m.active ORDER BY 1")
            if access.has_permission(conn, r["member_id"], "roles.manage") and access.has_permission(conn, r["member_id"], "users.manage")]
        partners = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'partner' AND m.active ORDER BY 1")
            if access.member_roles(conn, r["member_id"]) == ["partner"]]
        before = {r["role_key"]: sorted(r["perms"]) for r in conn.execute(
            "SELECT role_key, array_agg(permission) AS perms FROM role_permissions GROUP BY 1").fetchall()}
    if not boss or not partners:
        pytest.skip("needs an administrator who manages roles and a partner")
    made = {}
    for key, role in (("reader", "read_only"), ("risk", "risk_compliance"), ("clerk", "staff")):
        r = client.post("/api/people", headers=as_member(boss[0]),
                        json={"name": f"Roles Test {key.title()} {uuid.uuid4().hex[:6]}", "role": "Staff", "roles": [role]})
        assert r.status_code == 201, r.text
        made[key] = r.json()["member_id"]
    box = {"boss": boss[0], "lead": partners[0], **made, "matters": [], "roles": []}
    yield box
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    with connect() as conn:
        for mid in box["matters"]:
            conn.execute("DELETE FROM source_file_permissions WHERE source_file_id IN (SELECT source_file_id FROM source_files WHERE matter_id = %s)", (mid,))
            conn.execute("DELETE FROM source_files WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
            conn.execute("DELETE FROM upload_batches WHERE matter_id = %s", (mid,))
            for t in _MATTER_TABLES:
                conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM matter_tombstones WHERE matter_id = %s", (mid,))
        for pid in made.values():
            for t in ("matter_members", "member_roles", "team_members", "api_keys"):
                conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (pid,))
            conn.execute("DELETE FROM members WHERE member_id = %s", (pid,))
        for key in box["roles"]:
            conn.execute("DELETE FROM member_roles WHERE role_key = %s", (key,))
            conn.execute("DELETE FROM role_permissions WHERE role_key = %s", (key,))
            conn.execute("DELETE FROM firm_roles WHERE role_key = %s", (key,))
        # Whatever a failed test left changed on a seeded role goes back.
        for role, perms in before.items():
            conn.execute("DELETE FROM role_permissions WHERE role_key = %s AND NOT (permission = ANY(%s))", (role, perms))
            for perm in perms:
                conn.execute("INSERT INTO role_permissions (role_key, permission) VALUES (%s, %s) ON CONFLICT DO NOTHING", (role, perm))
        conn.commit()


def _matter(client, world, mode="open", team=()) -> str:
    r = client.post("/api/matters", headers=as_member(world["lead"]), json={
        "title": f"Roles test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": mode,
        "lead_member_id": world["lead"], "team": [{"member_id": m, "role": "Associate"} for m in team]})
    assert r.status_code == 201, r.text
    world["matters"].append(r.json()["matter_id"])
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    return r.json()["matter_id"]


def _upload(client, member, mid):
    return client.post("/api/uploads/batches", data={"matter_id": mid}, headers=as_member(member),
                       files=[("files", (f"n-{uuid.uuid4().hex[:6]}.txt", io.BytesIO(uuid.uuid4().hex.encode()), "text/plain"))])


def _able(client, member, mid) -> dict:
    r = client.get(f"/api/matters/{mid}", headers=as_member(member))
    assert r.status_code == 200, r.text
    return r.json()["abilities"]


# ── what each role allows ────────────────────────────────────────────────────

def test_the_roles_screen_lists_every_role_and_permission(client, world):
    roles = {r["role_key"]: r for r in client.get("/api/admin/roles", headers=as_member(world["boss"])).json()["items"]}
    for key in ("firm_admin", "risk_compliance", "records_manager", "partner", "fee_earner", "paralegal", "staff", "read_only"):
        assert key in roles and roles[key]["is_system"] is True, key
    assert "content.edit" in roles["paralegal"]["permissions"] and "content.edit" not in roles["read_only"]["permissions"]
    assert {"matters.delete", "audit.read"} <= set(roles["records_manager"]["permissions"])
    catalog = client.get("/api/admin/permissions", headers=as_member(world["boss"])).json()["items"]
    keys = {p["permission"] for p in catalog}
    assert {"content.edit", "matters.create", "matters.delete", "walls.manage", "roles.manage", "documents.release_checkout"} <= keys
    assert all(p["label"] and p["area"] for p in catalog)
    # Every permission any role holds can be explained on the screen.
    assert {p for r in roles.values() for p in r["permissions"]} <= keys


def test_a_firms_own_role_can_be_made_changed_and_deleted(client, world):
    boss = as_member(world["boss"])
    name = f"T11 Docketing {uuid.uuid4().hex[:5]}"
    assert client.post("/api/admin/roles", json={"name": name}, headers=as_member(world["lead"])).status_code == 403
    made = client.post("/api/admin/roles", json={"name": name, "description": "Court diary"}, headers=boss)
    assert made.status_code == 201, made.text
    key = made.json()["role_key"]
    world["roles"].append(key)
    assert made.json()["permissions"] == ["content.edit"] and made.json()["is_system"] is False
    assert client.post("/api/admin/roles", json={"name": name.upper()}, headers=boss).status_code == 409

    clerk = world["clerk"]
    assert client.post("/api/matters", json={"title": "x", "client_id": CLIENT, "practice_area": "Corporate"}, headers=as_member(clerk)).status_code == 403
    assert client.put(f"/api/admin/roles/{key}/permissions", json={"permissions": ["content.edit", "matters.create"]}, headers=as_member(world["lead"])).status_code == 403
    assert client.put(f"/api/admin/roles/{key}/permissions", json={"permissions": ["content.edit", "fly"]}, headers=boss).status_code == 422
    assert client.put("/api/admin/roles/no_such_role/permissions", json={"permissions": []}, headers=boss).status_code == 404
    ok = client.put(f"/api/admin/roles/{key}/permissions", json={"permissions": ["content.edit", "matters.create"]}, headers=boss)
    assert ok.status_code == 200 and ok.json()["permissions"] == ["content.edit", "matters.create"]
    assert client.put(f"/api/admin/users/{clerk}/roles", json={"roles": ["staff", key]}, headers=boss).status_code == 200
    opened = client.post("/api/matters", headers=as_member(clerk),
                         json={"title": f"Roles test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "lead_member_id": world["lead"]})
    assert opened.status_code == 201, opened.text
    world["matters"].append(opened.json()["matter_id"])
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()

    assert client.delete(f"/api/admin/roles/{key}", headers=boss).status_code == 409           # someone holds it
    assert client.delete("/api/admin/roles/partner", headers=boss).status_code == 409           # comes with the product
    assert client.put(f"/api/admin/users/{clerk}/roles", json={"roles": ["staff"]}, headers=boss).status_code == 200
    assert client.delete(f"/api/admin/roles/{key}", headers=boss).status_code == 204
    world["roles"].remove(key)
    with connect() as conn:
        logged = {r["action"] for r in conn.execute("SELECT action FROM audit_events WHERE object_type = 'role' AND object_id = %s", (key,)).fetchall()}
    assert {"admin.role.create", "admin.role.permissions", "admin.role.delete"} <= logged


def test_nobody_can_be_locked_out_of_managing_roles(client, world):
    boss = as_member(world["boss"])
    with connect() as conn:
        holding = [r["role_key"] for r in conn.execute("SELECT role_key FROM role_permissions WHERE permission = 'roles.manage'").fetchall()]
        before = sorted(r["permission"] for r in conn.execute("SELECT permission FROM role_permissions WHERE role_key = 'firm_admin'").fetchall())
    if holding != ["firm_admin"]:
        pytest.skip("another role also manages roles here")
    from app.access import catalog

    r = client.put("/api/admin/roles/firm_admin/permissions", headers=boss,
                   json={"permissions": [p for p in before if p != "roles.manage" and p in catalog.KEYS]})
    assert r.status_code == 409 and "Nobody could manage roles" in r.text
    with connect() as conn:
        after = sorted(r["permission"] for r in conn.execute("SELECT permission FROM role_permissions WHERE role_key = 'firm_admin'").fetchall())
    assert after == before


# ── read-only people ─────────────────────────────────────────────────────────

def test_a_read_only_person_on_a_team_can_open_and_change_nothing(client, world):
    reader = world["reader"]
    mid = _matter(client, world, mode="team", team=[reader])
    able = _able(client, reader, mid)
    assert able["level"] == "read" and not able["edit"] and not able["manage"]
    assert _upload(client, reader, mid).status_code == 403
    assert client.post(f"/api/matters/{mid}/events", json={"title": "x", "occurred_on": "2026-10-01"}, headers=as_member(reader)).status_code == 403
    assert _upload(client, world["lead"], mid).status_code == 200

    # A working role as well lifts it: the person now has what the team has.
    boss = as_member(world["boss"])
    assert client.put(f"/api/admin/users/{reader}/roles", json={"roles": ["read_only", "paralegal"]}, headers=boss).status_code == 200
    assert _able(client, reader, mid)["edit"] is True
    assert client.put(f"/api/admin/users/{reader}/roles", json={"roles": ["read_only"]}, headers=boss).status_code == 200
    assert _able(client, reader, mid)["edit"] is False


def test_a_read_only_person_starts_no_project_and_adds_nothing_to_a_library(client, world):
    """Read-only means read-only everywhere (plan 27 Q1): no new project, nothing uploaded to their own library."""
    reader = as_member(world["reader"])
    made = client.post("/api/projects", json={"title": f"RO {uuid.uuid4().hex[:6]}"}, headers=reader)
    assert made.status_code == 403, made.text
    assert "cannot start a project" in made.json()["detail"]["message"]
    assert client.get("/api/workspaces/library/me/items", headers=reader).json()["my_level"] == "read"
    upload = client.post("/api/uploads/batches", data={"container_kind": "library"}, headers=reader,
                         files=[("files", (f"n-{uuid.uuid4().hex[:6]}.txt", io.BytesIO(uuid.uuid4().hex.encode()), "text/plain"))])
    assert upload.status_code == 403, upload.text
    event = client.post("/api/calendar/events", headers=reader, json={"title": "RO meeting", "kind": "meeting",
                                                                      "start": "2030-01-10T10:00:00Z", "end": "2030-01-10T11:00:00Z"})
    assert event.status_code == 403, event.text                                       # nor a calendar event
    # A working role puts both back.
    boss = as_member(world["boss"])
    assert client.put(f"/api/admin/users/{world['reader']}/roles", json={"roles": ["read_only", "paralegal"]}, headers=boss).status_code == 200
    try:
        assert client.get("/api/workspaces/library/me/items", headers=reader).json()["my_level"] == "manage"
    finally:
        assert client.put(f"/api/admin/users/{world['reader']}/roles", json={"roles": ["read_only"]}, headers=boss).status_code == 200


# ── Risk: access, not content ────────────────────────────────────────────────

def test_risk_changes_who_can_see_a_matter_it_cannot_read(client, world):
    risk, mid = as_member(world["risk"]), _matter(client, world, mode="team")
    assert client.get(f"/api/matters/{mid}", headers=risk).status_code == 404            # no place on it: cannot read it
    assert client.patch(f"/api/matters/{mid}", json={"changes": {"court": "x"}}, headers=risk).status_code in (403, 404)
    assert _upload(client, world["risk"], mid).status_code == 404

    summary = client.get(f"/api/access/matters/{mid}", headers=risk)
    assert summary.status_code == 200 and summary.json()["can_manage_screens"] is True
    assert client.put(f"/api/access/matters/{mid}", json={"mode": "restricted"}, headers=risk).status_code == 200
    g = client.post(f"/api/access/matters/{mid}/grants", headers=risk,
                    json={"principal_type": "member", "principal_id": world["clerk"], "level": "read", "reason": "audit support"})
    assert g.status_code == 201, g.text
    assert client.get(f"/api/matters/{mid}", headers=as_member(world["clerk"])).status_code == 200
    assert client.delete(f"/api/access/matters/{mid}/grants/{g.json()['grant_id']}", headers=risk).status_code == 204
    assert client.post(f"/api/access/matters/{mid}/screens", headers=risk, json={"member_id": world["clerk"], "reason": "former client"}).status_code == 201

    # Granting itself read access is possible, visible on the access list, and audited like any grant.
    own = client.post(f"/api/access/matters/{mid}/grants", headers=risk,
                      json={"principal_type": "member", "principal_id": world["risk"], "level": "read", "reason": "wall review"})
    assert own.status_code == 201
    seen = _able(client, world["risk"], mid)
    assert seen["level"] == "read" and seen["access"] and not seen["edit"] and not seen["manage"]

    # An empty matter Risk has no place on can still be deleted by Risk.
    spare = _matter(client, world, mode="team")
    gone = client.request("DELETE", f"/api/matters/{spare}", json={"reason": "opened in error"}, headers=risk)
    assert gone.status_code == 200, gone.text


def test_a_colleague_without_standing_cannot_touch_the_access_list(client, world):
    mid = _matter(client, world, mode="open", team=[world["clerk"]])
    clerk = as_member(world["clerk"])
    assert client.get(f"/api/access/matters/{mid}", headers=clerk).status_code == 403
    assert client.put(f"/api/access/matters/{mid}", json={"mode": "restricted"}, headers=clerk).status_code == 403
    status = client.get(f"/api/access/matters/{mid}/status", headers=clerk).json()
    assert status["level"] == "edit" and status["can_manage_access"] is False
    assert client.get(f"/api/access/matters/{mid}/status", headers=as_member(world["lead"])).json()["can_manage_access"] is True


def test_the_access_list_stays_manageable_after_a_matter_closes(client, world):
    mid, lead = _matter(client, world, mode="open"), as_member(world["lead"])
    on = client.put("/api/settings/matters.closed_read_only", json={"value": True}, headers=as_member(world["boss"]))
    assert on.status_code == 200, on.text
    try:
        assert client.post(f"/api/matters/{mid}/close", json={"outcome": "Done"}, headers=lead).status_code == 200
        status = client.get(f"/api/access/matters/{mid}/status", headers=lead).json()
        assert status["level"] == "read" and status["can_manage_access"] is True
        assert client.put(f"/api/access/matters/{mid}", json={"mode": "team"}, headers=lead).status_code == 200
    finally:
        assert client.delete("/api/settings/matters.closed_read_only", headers=as_member(world["boss"])).status_code in (200, 204)
        client.put("/api/settings/matters.closed_read_only", json={"value": False}, headers=as_member(world["boss"]))
