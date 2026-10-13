"""Plan 21 S6: matter templates (folder tree and starting values), through the API against the real database."""
from __future__ import annotations

import json
import uuid

import pytest

from app import access
from app.db.connection import connect
from tests.conftest import as_member

CLIENT = "CLI-00901"
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")


@pytest.fixture(scope="module")
def cast(seeded):
    with connect() as conn:
        def holders(role):
            return [r["member_id"] for r in conn.execute(
                "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = %s AND m.active ORDER BY 1", (role,))]
        partners = [m for m in holders("partner") if access.has_permission(conn, m, "matters.create")
                    and not access.has_permission(conn, m, "walls.manage")]
        earners = [m for m in holders("fee_earner") if not access.has_permission(conn, m, "settings.manage")
                   and not access.has_permission(conn, m, "walls.manage")]
        admins = [m for m in holders("firm_admin") if access.has_permission(conn, m, "settings.manage")]
    if not partners or len(earners) < 1 or not admins:
        pytest.skip("needs a partner, a fee earner and an admin")
    return {"partner": partners[0], "associate": earners[0], "admin": admins[0]}


@pytest.fixture
def made():
    with connect() as conn:
        settings_before = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM firm_settings").fetchall()}
    box = {"matters": [], "templates": []}
    yield box
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    with connect() as conn:
        for mid in box["matters"]:
            conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
            for t in _MATTER_TABLES:
                conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        for tid in box["templates"]:
            conn.execute("DELETE FROM matter_templates WHERE template_id = %s", (tid,))
        conn.execute("DELETE FROM firm_settings")
        for key, value in settings_before.items():
            conn.execute("INSERT INTO firm_settings (key, value) VALUES (%s, %s::jsonb)", (key, json.dumps(value)))
        conn.commit()


def _template(client, cast, made, expect=201, **body):
    body.setdefault("name", f"Test template {uuid.uuid4().hex[:6]}")
    r = client.post("/api/matter-templates", json=body, headers=as_member(cast["admin"]))
    assert r.status_code == expect, r.text
    if r.status_code == 201:
        made["templates"].append(r.json()["template_id"])
    return r.json()


def _matter(client, cast, made, expect=201, **extra):
    body = {"title": f"Template test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Disputes", **extra}
    r = client.post("/api/matters", json=body, headers=as_member(cast["partner"]))
    assert r.status_code == expect, r.text
    if r.status_code == 201:
        made["matters"].append(r.json()["matter_id"])
        from app.documents.editing import wait_for_indexing

        wait_for_indexing()
    return r.json()


def _folders(matter_id) -> dict[str, dict]:
    with connect() as conn:
        return {r["path"]: r for r in conn.execute(
            "SELECT path, from_template, fixed, purpose FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (matter_id,)
        ).fetchall()}


# ── the templates themselves ─────────────────────────────────────────────────

def test_the_product_ships_templates_and_suggests_one_by_matter_type(client, cast):
    h = as_member(cast["associate"])
    body = client.get("/api/matter-templates?matter_type=Arbitration", headers=h).json()
    by_id = {t["template_id"]: t for t in body["items"]}
    assert {"TPL-LITIGATION", "TPL-ARBITRATION", "TPL-TRANSACTION", "TPL-ADVISORY", "TPL-GENERAL"} <= set(by_id)
    assert body["suggested"] == "TPL-ARBITRATION"
    assert client.get("/api/matter-templates?matter_type=litigation", headers=h).json()["suggested"] == "TPL-LITIGATION"
    assert client.get("/api/matter-templates?matter_type=Something else", headers=h).json()["suggested"] == "TPL-GENERAL"
    lit = {f["path"]: f for f in by_id["TPL-LITIGATION"]["folders"]}
    assert lit["Pleadings"]["fixed"] and lit["Correspondence"]["purpose"] == "email" and lit["Appeal"]["creation"] == "optional"
    # Every child folder's parent is in the template.
    for t in by_id.values():
        paths = {f["path"] for f in t["folders"]}
        assert all("/".join(p.split("/")[:-1]) in paths for p in paths if "/" in p), t["name"]


def test_only_settings_managers_define_templates(client, cast):
    h = as_member(cast["associate"])
    assert client.post("/api/matter-templates", json={"name": "Nope"}, headers=h).status_code == 403
    assert client.patch("/api/matter-templates/TPL-GENERAL", json={"description": "x"}, headers=h).status_code == 403
    assert client.delete("/api/matter-templates/TPL-GENERAL", headers=h).status_code == 403


def test_define_and_change_a_template(client, cast, made):
    t = _template(client, cast, made, name="  Employment   dispute ", matter_types=["Employment"], access_mode="restricted",
                  default_profile={"stage": "pre_action"},
                  folders=[{"path": "Notices/Sent"}, {"path": "Inquiry", "fixed": True}, {"path": "Settlement", "creation": "optional"},
                           {"path": "Letters", "purpose": "email"}])
    assert t["name"] == "Employment dispute" and t["access_mode"] == "restricted" and t["default_profile"] == {"stage": "pre_action"}
    paths = [f["path"] for f in t["folders"]]
    assert paths == ["Notices", "Notices/Sent", "Inquiry", "Settlement", "Letters"]  # the missing parent is added in front
    h = as_member(cast["admin"])
    assert client.post("/api/matter-templates", json={"name": "employment DISPUTE"}, headers=h).status_code == 409

    tid = t["template_id"]
    r = client.patch(f"/api/matter-templates/{tid}", headers=h, json={"description": "Workplace disputes", "folders": [
        {"path": "Inquiry", "fixed": True}, {"path": "Inquiry/Committee"}, {"path": "Orders"}]})
    assert r.status_code == 200 and [f["path"] for f in r.json()["folders"]] == ["Inquiry", "Inquiry/Committee", "Orders"]
    assert client.patch(f"/api/matter-templates/{tid}", headers=h, json={"template_id": "TPL-X"}).status_code == 422
    assert client.get(f"/api/matter-templates/{tid}", headers=h).json()["description"] == "Workplace disputes"
    assert client.delete(f"/api/matter-templates/{tid}", headers=h).status_code == 204
    made["templates"].remove(tid)
    assert client.get(f"/api/matter-templates/{tid}", headers=h).status_code == 404
    assert client.delete("/api/matter-templates/TPL-GENERAL", headers=h).status_code == 409  # part of the product


@pytest.mark.parametrize(
    "body",
    [
        {"name": ""},
        {"name": "x", "access_mode": "everyone"},
        {"name": "x", "matter_types": ["Not a type"]},
        {"name": "x", "default_profile": {"no_such_field": 1}},
        {"name": "x", "folders": [{"path": "A"}, {"path": "a"}]},                      # same folder twice
        {"name": "x", "folders": [{"path": "../escape"}]},
        {"name": "x", "folders": [{"path": "A", "creation": "sometimes"}]},
        {"name": "x", "folders": [{"path": "A", "purpose": "photos"}]},
        {"name": "x", "folders": [{"path": "a/b/c/d/e/f/g"}]},                         # too deep
        {"name": "x", "folders": [{"path": "Later", "creation": "optional"}, {"path": "Later/Now"}]},  # under an optional folder
    ],
)
def test_bad_templates_are_refused(client, cast, made, body):
    r = client.post("/api/matter-templates", json=body, headers=as_member(cast["admin"]))
    if r.status_code == 201:
        made["templates"].append(r.json()["template_id"])
    assert r.status_code == 422, r.text


# ── making a matter from a template ──────────────────────────────────────────

def test_a_matter_made_from_a_template_gets_its_folders_and_starting_values(client, cast, made):
    t = _template(client, cast, made, access_mode="open", default_profile={"stage": "pleadings", "bench": "To be assigned"},
                  folders=[{"path": "Pleadings", "fixed": True}, {"path": "Pleadings/Ours"}, {"path": "Letters", "purpose": "email"},
                           {"path": "Appeal", "creation": "optional"}, {"path": "Appeal/Record", "creation": "optional"}])
    m = _matter(client, cast, made, template_id=t["template_id"], profile={"bench": "Court 4"})
    assert m["access_mode"] == "open" and m["template_id"] == t["template_id"]
    folders = _folders(m["matter_id"])
    assert set(folders) == {"Pleadings", "Pleadings/Ours", "Letters"}            # optional folders wait to be asked for
    assert folders["Pleadings"]["fixed"] and folders["Letters"]["purpose"] == "email"
    assert all(f["from_template"] == t["template_id"] for f in folders.values())
    profile = client.get(f"/api/matters/{m['matter_id']}", headers=as_member(cast["partner"])).json()["matter"]["profile"]
    assert profile == {"stage": "pleadings", "bench": "Court 4"}                 # what was typed wins over the template

    # Asked for explicitly, access and optional folders override the template.
    m2 = _matter(client, cast, made, template_id=t["template_id"], access_mode="team", optional_folders=["Appeal/Record"])
    assert m2["access_mode"] == "team"
    assert {"Appeal", "Appeal/Record"} <= set(_folders(m2["matter_id"]))         # the parent comes with it
    r = client.post("/api/matters", headers=as_member(cast["partner"]), json={
        "title": "x", "client_id": CLIENT, "practice_area": "Disputes", "template_id": t["template_id"], "optional_folders": ["Nope"]})
    assert r.status_code == 422


def test_without_a_template_nothing_is_added_and_the_firm_default_decides_access(client, cast, made):
    m = _matter(client, cast, made)
    assert m["access_mode"] == "team" and m["template_id"] is None and _folders(m["matter_id"]) == {}
    r = client.put("/api/settings/matters.default_access", json={"value": "open"}, headers=as_member(cast["admin"]))
    assert r.status_code == 200
    assert _matter(client, cast, made)["access_mode"] == "open"
    assert client.post("/api/matters", headers=as_member(cast["partner"]), json={
        "title": "x", "client_id": CLIENT, "practice_area": "Disputes", "template_id": "TPL-NOPE"}).status_code == 404


def test_reapplying_adds_only_what_is_missing(client, cast, made):
    t = _template(client, cast, made, folders=[{"path": "Advice"}, {"path": "Regulator", "creation": "optional"}])
    m = _matter(client, cast, made, template_id=t["template_id"])
    p, a = as_member(cast["partner"]), as_member(cast["admin"])
    mid = m["matter_id"]
    state = client.get(f"/api/matters/{mid}/template", headers=p).json()
    assert state["template"]["template_id"] == t["template_id"] and state["missing"] == [] and state["optional"] == ["Regulator"]

    # The template gains a folder later; the matter team also made one of their own.
    assert client.post(f"/api/workspaces/matter/{mid}/folders", json={"path": "Team notes"}, headers=p).status_code == 201
    client.patch(f"/api/matter-templates/{t['template_id']}", headers=a, json={"folders": [
        {"path": "Advice"}, {"path": "Research"}, {"path": "Regulator", "creation": "optional"}]})
    assert client.get(f"/api/matters/{mid}/template", headers=p).json()["missing"] == ["Research"]

    r = client.post(f"/api/matters/{mid}/template", json={"optional_folders": ["Regulator"]}, headers=p)
    assert r.status_code == 200 and sorted(r.json()["added"]) == ["Regulator", "Research"]
    assert set(_folders(mid)) == {"Advice", "Research", "Regulator", "Team notes"}   # nothing removed
    again = client.post(f"/api/matters/{mid}/template", json={}, headers=p)
    assert again.status_code == 200 and again.json()["added"] == [] and again.json()["missing"] == []
    with connect() as conn:
        row = conn.execute("SELECT detail FROM audit_events WHERE matter_id = %s AND action = 'matter.template_applied' ORDER BY seq LIMIT 1",
                           (mid,)).fetchone()
    assert sorted(row["detail"]["added"]) == ["Regulator", "Research"]


def test_a_matter_without_a_template_can_be_given_one(client, cast, made):
    m = _matter(client, cast, made)
    p = as_member(cast["partner"])
    assert client.post(f"/api/matters/{m['matter_id']}/template", json={}, headers=p).status_code == 422   # none to re-apply
    r = client.post(f"/api/matters/{m['matter_id']}/template", json={"template_id": "TPL-GENERAL"}, headers=p)
    assert r.status_code == 200 and "Engagement" in r.json()["added"]
    assert client.get(f"/api/matters/{m['matter_id']}/template", headers=p).json()["template"]["template_id"] == "TPL-GENERAL"


def test_only_someone_who_manages_the_matter_applies_a_template(client, cast, made):
    m = _matter(client, cast, made, team=[{"member_id": cast["associate"], "role": "Associate"}])
    r = client.post(f"/api/matters/{m['matter_id']}/template", json={"template_id": "TPL-GENERAL"}, headers=as_member(cast["associate"]))
    assert r.status_code == 403
    assert client.get(f"/api/matters/{m['matter_id']}/template", headers=as_member(cast["associate"])).status_code == 200


def test_a_retired_template_is_not_offered_for_new_matters(client, cast, made):
    t = _template(client, cast, made, folders=[{"path": "A"}])
    m = _matter(client, cast, made, template_id=t["template_id"])
    a, p = as_member(cast["admin"]), as_member(cast["partner"])
    r = client.delete(f"/api/matter-templates/{t['template_id']}", headers=a)
    assert r.status_code == 409 and r.json()["detail"]["in_use"] == 1            # a matter was made from it
    assert client.patch(f"/api/matter-templates/{t['template_id']}", json={"active": False}, headers=a).status_code == 200
    assert t["template_id"] not in {x["template_id"] for x in client.get("/api/matter-templates", headers=p).json()["items"]}
    assert client.post("/api/matters", headers=p, json={"title": "x", "client_id": CLIENT, "practice_area": "Disputes",
                                                         "template_id": t["template_id"]}).status_code == 422
    # The matter already made from it can still re-apply its own template.
    assert client.post(f"/api/matters/{m['matter_id']}/template", json={}, headers=p).status_code == 200


# ── folder rules that templates bring ────────────────────────────────────────

def test_fixed_folders_are_changed_only_by_whoever_manages_the_matter(client, cast, made):
    t = _template(client, cast, made, folders=[{"path": "Pleadings", "fixed": True}, {"path": "Pleadings/Ours"}, {"path": "Drafts"}])
    m = _matter(client, cast, made, template_id=t["template_id"], team=[{"member_id": cast["associate"], "role": "Associate"}])
    base = f"/api/workspaces/matter/{m['matter_id']}/folders"
    assoc, lead = as_member(cast["associate"]), as_member(cast["partner"])

    r = client.patch(base, json={"path": "Pleadings", "new_path": "Filings"}, headers=assoc)
    assert r.status_code == 403 and "template" in r.json()["detail"]["message"]
    assert client.delete(base, params={"path": "Pleadings"}, headers=assoc).status_code == 403
    # Ordinary folders stay the team's to organise.
    assert client.patch(base, json={"path": "Drafts", "new_path": "Working drafts"}, headers=assoc).status_code == 200
    assert client.patch(base, json={"path": "Pleadings/Ours", "new_path": "Pleadings/Claimant"}, headers=assoc).status_code == 200

    assert client.patch(base, json={"path": "Pleadings", "new_path": "Filings"}, headers=lead).status_code == 200
    folders = _folders(m["matter_id"])
    assert folders["Filings"]["fixed"] and folders["Filings"]["from_template"] == t["template_id"]   # it is still the template's folder
    assert "Filings/Claimant" in folders and "Pleadings" not in folders


def test_a_firm_can_keep_matters_to_their_template_folders(client, cast, made):
    m = _matter(client, cast, made, template_id="TPL-GENERAL", team=[{"member_id": cast["associate"], "role": "Associate"}])
    base = f"/api/workspaces/matter/{m['matter_id']}/folders"
    assert client.post(base, json={"path": "My folder"}, headers=as_member(cast["associate"])).status_code == 201
    assert client.put("/api/settings/documents.allow_adhoc_folders", json={"value": False}, headers=as_member(cast["admin"])).status_code == 200
    r = client.post(base, json={"path": "Another"}, headers=as_member(cast["associate"]))
    assert r.status_code == 403 and "template" in r.json()["detail"]["message"]
    assert client.post(base, json={"path": "Lead's folder"}, headers=as_member(cast["partner"])).status_code == 201


def test_a_closed_matters_folders_are_left_alone(client, cast, made):
    m = _matter(client, cast, made)
    p = as_member(cast["partner"])
    assert client.post(f"/api/matters/{m['matter_id']}/close", json={"outcome": "Done"}, headers=p).status_code == 200
    assert client.post(f"/api/matters/{m['matter_id']}/template", json={"template_id": "TPL-GENERAL"}, headers=p).status_code == 409
