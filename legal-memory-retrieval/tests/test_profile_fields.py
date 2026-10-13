"""Plan 21 S5: profile fields on matters and clients (ours and the firm's own), through the API."""
from __future__ import annotations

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
        partners = [m for m in holders("partner") if access.has_permission(conn, m, "matters.create")]
        earners = [m for m in holders("fee_earner") if not access.has_permission(conn, m, "settings.manage")]
        admins = [m for m in holders("firm_admin") if access.has_permission(conn, m, "settings.manage")]
    if not partners or not earners or not admins:
        pytest.skip("needs a partner, a fee earner and an admin")
    return {"partner": partners[0], "associate": earners[0], "admin": admins[0]}


@pytest.fixture
def made():
    box = {"matters": [], "fields": [], "lists": []}
    with connect() as conn:
        client_profile = conn.execute("SELECT profile FROM clients WHERE client_id = %s", (CLIENT,)).fetchone()["profile"]
    yield box
    import json

    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    with connect() as conn:
        for mid in box["matters"]:
            for t in _MATTER_TABLES:
                conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        for scope, key in box["fields"]:
            conn.execute("DELETE FROM profile_fields WHERE scope = %s AND field_key = %s", (scope, key))
        for key in box["lists"]:
            conn.execute("DELETE FROM lookup_lists WHERE list_key = %s", (key,))
        conn.execute("UPDATE clients SET profile = %s::jsonb WHERE client_id = %s", (json.dumps(client_profile), CLIENT))
        conn.commit()


def _matter(client, cast, made, expect=201, **extra):
    body = {"title": f"Profile test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Disputes", **extra}
    r = client.post("/api/matters", json=body, headers=as_member(cast["partner"]))
    assert r.status_code == expect, r.text
    if r.status_code == 201:
        made["matters"].append(r.json()["matter_id"])
        from app.documents.editing import wait_for_indexing

        wait_for_indexing()
    return r.json()


def _field(client, cast, made, scope="matter", **body):
    body.setdefault("label", f"Test field {uuid.uuid4().hex[:6]}")
    body.setdefault("kind", "text")
    r = client.post(f"/api/profile-fields/{scope}", json=body, headers=as_member(cast["admin"]))
    assert r.status_code == 201, r.text
    made["fields"].append((scope, r.json()["field_key"]))
    return r.json()


def _detail(client, cast, matter_id):
    return client.get(f"/api/matters/{matter_id}", headers=as_member(cast["partner"])).json()


def _shown(detail, key):
    for s in detail["profile_sections"]:
        for f in s["fields"]:
            if f["field_key"] == key:
                return f
    return None


# ── definitions ──────────────────────────────────────────────────────────────

def test_the_product_ships_matter_and_client_fields(client, cast):
    matter = {f["field_key"]: f for f in client.get("/api/profile-fields?scope=matter", headers=as_member(cast["associate"])).json()["items"]}
    for key in ("case_number", "bench", "stage", "next_hearing_date", "opposing_counsel", "client_role", "originating_partner",
                "deal_value", "currency", "billing_code", "client_reference", "previous_system_ref", "tags"):
        assert matter[key]["is_system"], key
    assert matter["stage"]["kind"] == "choice" and matter["stage"]["lookup_list_key"] == "matter_stage"
    clients = {f["field_key"] for f in client.get("/api/profile-fields?scope=client", headers=as_member(cast["associate"])).json()["items"]}
    assert {"client_type", "tax_id", "contact_email", "relationship_partner"} <= clients
    assert client.get("/api/profile-fields?scope=nonsense", headers=as_member(cast["associate"])).status_code == 422


def test_only_settings_managers_define_fields(client, cast):
    r = client.post("/api/profile-fields/matter", json={"label": "Nope", "kind": "text"}, headers=as_member(cast["associate"]))
    assert r.status_code == 403
    assert client.patch("/api/profile-fields/matter/case_number", json={"label": "X"}, headers=as_member(cast["associate"])).status_code == 403
    assert client.delete("/api/profile-fields/matter/case_number", headers=as_member(cast["associate"])).status_code == 403


def test_define_a_field(client, cast, made):
    f = _field(client, cast, made, label="  Funding   arrangement ", kind="text", section="Engagement", help="How the client is paying")
    assert f["field_key"] == "funding_arrangement" and f["label"] == "Funding arrangement" and not f["is_system"]
    h = as_member(cast["admin"])
    assert client.post("/api/profile-fields/matter", json={"label": "funding ARRANGEMENT", "kind": "text"}, headers=h).status_code == 409
    assert client.post("/api/profile-fields/matter", json={"label": "Other", "kind": "text", "field_key": "funding_arrangement"}, headers=h).status_code == 409
    assert client.post("/api/profile-fields/matter", json={"label": "Bad kind", "kind": "colour"}, headers=h).status_code == 422
    assert client.post("/api/profile-fields/matter", json={"label": "Pick", "kind": "choice"}, headers=h).status_code == 422
    assert client.post("/api/profile-fields/matter", json={"label": "Pick", "kind": "choice", "lookup_list_key": "ghost"}, headers=h).status_code == 422
    assert client.post("/api/profile-fields/matter", json={"label": "Text", "kind": "text", "lookup_list_key": "court"}, headers=h).status_code == 422
    assert client.post("/api/profile-fields/matter", json={"label": "!!!", "kind": "text"}, headers=h).status_code == 422
    assert client.post("/api/profile-fields/client", json={"label": "Y", "kind": "text", "applies_to": ["Litigation"]}, headers=h).status_code == 422
    digits = _field(client, cast, made, label="3rd party funder")
    assert digits["field_key"].startswith("f_3rd")


# ── values on a matter ───────────────────────────────────────────────────────

def test_a_matter_carries_its_profile(client, cast, made):
    m = _matter(client, cast, made, matter_type="Litigation", profile={
        "case_number": " CS(COMM) 123/2024 ", "bench": "Hon'ble Mr Justice A", "stage": "pleadings", "filing_date": "2024-03-01",
        "next_hearing_date": "2026-11-20", "client_role": "claimant", "opposing_counsel": "XYZ & Partners",
        "related_parties": ["  Guarantor Ltd ", "Guarantor Ltd", "Holding Co"], "deal_value": 12500000.5, "currency": "inr",
        "originating_partner": cast["partner"], "tags": ["urgent"]})
    d = _detail(client, cast, m["matter_id"])
    profile = d["matter"]["profile"]
    assert profile["case_number"] == "CS(COMM) 123/2024"
    assert profile["related_parties"] == ["Guarantor Ltd", "Holding Co"]  # trimmed, de-duplicated
    assert profile["filing_date"] == "2024-03-01" and profile["deal_value"] == 12500000.5

    assert [s["section"] for s in d["profile_sections"]][:2] == ["Parties", "Forum"]
    assert _shown(d, "stage")["display"] == "Pleadings"                     # the list's label, not its key
    assert _shown(d, "client_role")["display"] == "Claimant / plaintiff"
    with connect() as conn:
        name = conn.execute("SELECT name FROM members WHERE member_id = %s", (cast["partner"],)).fetchone()["name"]
    assert _shown(d, "originating_partner")["display"] == name               # the person's name, not their id
    assert _shown(d, "bench")["value"] == "Hon'ble Mr Justice A"
    assert _shown(d, "billing_code")["value"] is None                        # an empty field is still on the form


@pytest.mark.parametrize(
    "profile",
    [
        {"no_such_field": "x"},
        {"case_number": 5},
        {"case_number": "x" * 501},
        {"filing_date": "20 March 2024"},
        {"filing_date": "2024-02-31"},
        {"deal_value": "a lot"},
        {"deal_value": -1},
        {"deal_value": True},
        {"stage": "not_a_stage"},
        {"stage": ["pleadings"]},
        {"originating_partner": "MEM-NOBODY"},
        {"related_parties": "one name"},
        {"related_parties": ["x" * 301]},
        {"tags": [str(i) for i in range(51)]},
        "not an object",
    ],
)
def test_bad_profile_values_are_refused(client, cast, made, profile):
    r = client.post("/api/matters", headers=as_member(cast["partner"]),
                    json={"title": "bad profile", "client_id": CLIENT, "practice_area": "Disputes", "profile": profile})
    if r.status_code == 201:  # keep the database clean even when the assertion below fails
        made["matters"].append(r.json()["matter_id"])
    assert r.status_code == 422, r.text


def test_editing_changes_only_the_fields_named_and_is_audited(client, cast, made):
    m = _matter(client, cast, made, profile={"case_number": "ARB 9/2025", "bench": "Sole arbitrator", "tags": ["a", "b"]})
    h = as_member(cast["partner"])
    r = client.patch(f"/api/matters/{m['matter_id']}", headers=h, json={"changes": {"profile": {"bench": "Three-member tribunal", "tags": None,
                                                                                                    "stage": "evidence"}}})
    assert r.status_code == 200, r.text
    profile = _detail(client, cast, m["matter_id"])["matter"]["profile"]
    assert profile == {"case_number": "ARB 9/2025", "bench": "Three-member tribunal", "stage": "evidence"}

    with connect() as conn:
        detail = conn.execute(
            "SELECT detail FROM audit_events WHERE matter_id = %s AND action = 'matter.update' ORDER BY seq DESC LIMIT 1", (m["matter_id"],)
        ).fetchone()["detail"]
    assert detail["profile.bench"] == {"from": "Sole arbitrator", "to": "Three-member tribunal"}
    assert "profile.tags" in detail and "profile.case_number" not in detail

    # No change, no new version of the matter row.
    before = client.get(f"/api/matters/{m['matter_id']}", headers=h).json()["matter"]["row_version"]
    assert client.patch(f"/api/matters/{m['matter_id']}", headers=h, json={"changes": {"profile": {"stage": "evidence"}}}).status_code == 200
    assert client.get(f"/api/matters/{m['matter_id']}", headers=h).json()["matter"]["row_version"] == before
    # Other edits still work alongside profile edits.
    r = client.patch(f"/api/matters/{m['matter_id']}", headers=h, json={"changes": {"court": "DIAC", "profile": {"case_number": "ARB 10/2025"}}})
    assert r.status_code == 200
    after = _detail(client, cast, m["matter_id"])["matter"]
    assert after["court"] == "DIAC" and after["profile"]["case_number"] == "ARB 10/2025"


def test_a_matter_is_found_by_its_case_number(client, cast, made):
    token = f"WP(C) {uuid.uuid4().hex[:8].upper()}/2026"
    m = _matter(client, cast, made, profile={"case_number": token})
    found = client.get("/api/matters", params={"q": token, "status": "all"}, headers=as_member(cast["partner"])).json()["items"]
    assert [x["matter_id"] for x in found] == [m["matter_id"]]


def test_a_required_field_must_be_filled_when_the_matter_is_created(client, cast, made):
    f = _field(client, cast, made, label=f"Mandatory {uuid.uuid4().hex[:5]}", required=True)
    r = client.post("/api/matters", headers=as_member(cast["partner"]), json={"title": "needs it", "client_id": CLIENT, "practice_area": "Disputes"})
    assert r.status_code == 422 and f["label"] in r.json()["detail"]["message"] and r.json()["detail"]["missing"] == [f["label"]]
    ok = _matter(client, cast, made, profile={f["field_key"]: "filled"})
    assert _detail(client, cast, ok["matter_id"])["matter"]["profile"][f["field_key"]] == "filled"


def test_a_field_limited_to_some_matter_types(client, cast, made):
    f = _field(client, cast, made, label=f"Arb seat {uuid.uuid4().hex[:5]}", required=True, applies_to=["Arbitration"])
    plain = _matter(client, cast, made, matter_type="Litigation")              # not required here…
    assert _shown(_detail(client, cast, plain["matter_id"]), f["field_key"]) is None  # …and not on its form
    r = client.post("/api/matters", headers=as_member(cast["partner"]),
                    json={"title": "arb", "client_id": CLIENT, "practice_area": "Disputes", "matter_type": "Arbitration"})
    assert r.status_code == 422
    arb = _matter(client, cast, made, matter_type="Arbitration", profile={f["field_key"]: "Singapore"})
    assert _shown(_detail(client, cast, arb["matter_id"]), f["field_key"])["value"] == "Singapore"
    assert client.patch(f"/api/profile-fields/matter/{f['field_key']}", json={"applies_to": ["Nonsense type"]},
                        headers=as_member(cast["admin"])).status_code == 422


def test_a_choice_field_uses_the_firms_own_list(client, cast, made):
    list_key = f"t_{uuid.uuid4().hex[:8]}"
    h = as_member(cast["admin"])
    assert client.post("/api/lookups", json={"list_key": list_key, "name": "Funding types"}, headers=h).status_code == 201
    made["lists"].append(list_key)
    for label in ("Hourly", "Fixed fee"):
        client.post(f"/api/lookups/{list_key}/values", json={"label": label}, headers=h)
    f = _field(client, cast, made, label=f"Funding {uuid.uuid4().hex[:5]}", kind="choice", lookup_list_key=list_key)
    m = _matter(client, cast, made, profile={f["field_key"]: "fixed_fee"})
    assert _shown(_detail(client, cast, m["matter_id"]), f["field_key"])["display"] == "Fixed fee"

    # A value retired from the list stays on records that have it, and cannot be newly picked.
    client.patch(f"/api/lookups/{list_key}/values/fixed_fee", json={"active": False}, headers=h)
    p = as_member(cast["partner"])
    assert client.patch(f"/api/matters/{m['matter_id']}", headers=p, json={"changes": {"profile": {f["field_key"]: "fixed_fee", "bench": "x"}}}).status_code == 200
    r = client.post("/api/matters", headers=p, json={"title": "new", "client_id": CLIENT, "practice_area": "Disputes", "profile": {f["field_key"]: "fixed_fee"}})
    assert r.status_code == 422
    # The list cannot be deleted while a field uses it.
    assert client.delete(f"/api/lookups/{list_key}", headers=h).status_code == 409


def test_retiring_and_deleting_fields(client, cast, made):
    h = as_member(cast["admin"])
    used = _field(client, cast, made, label=f"Used {uuid.uuid4().hex[:5]}")
    unused = _field(client, cast, made, label=f"Unused {uuid.uuid4().hex[:5]}")
    m = _matter(client, cast, made, profile={used["field_key"]: "kept"})
    empty = _matter(client, cast, made)

    assert client.delete("/api/profile-fields/matter/case_number", headers=h).status_code == 409          # part of the product
    r = client.delete(f"/api/profile-fields/matter/{used['field_key']}", headers=h)
    assert r.status_code == 409 and r.json()["detail"]["in_use"] == 1                                     # a record holds a value
    assert client.delete(f"/api/profile-fields/matter/{unused['field_key']}", headers=h).status_code == 204
    made["fields"].remove(("matter", unused["field_key"]))
    assert client.patch(f"/api/profile-fields/matter/{unused['field_key']}", json={"label": "x"}, headers=h).status_code == 404

    assert client.patch(f"/api/profile-fields/matter/{used['field_key']}", json={"active": False}, headers=h).status_code == 200
    keys = {f["field_key"] for f in client.get("/api/profile-fields?scope=matter", headers=h).json()["items"]}
    assert used["field_key"] not in keys
    assert used["field_key"] in {f["field_key"] for f in client.get("/api/profile-fields?scope=matter&include_inactive=true", headers=h).json()["items"]}
    # The record that has a value still shows it; a record without one no longer shows the field.
    assert _shown(_detail(client, cast, m["matter_id"]), used["field_key"])["value"] == "kept"
    assert _shown(_detail(client, cast, empty["matter_id"]), used["field_key"]) is None
    # A retired field cannot be given a new value, but can be cleared.
    p = as_member(cast["partner"])
    assert client.patch(f"/api/matters/{m['matter_id']}", headers=p, json={"changes": {"profile": {used["field_key"]: "new"}}}).status_code == 422
    assert client.patch(f"/api/matters/{m['matter_id']}", headers=p, json={"changes": {"profile": {used["field_key"]: None}}}).status_code == 200


def test_rename_and_reorder(client, cast, made):
    h = as_member(cast["admin"])
    a = _field(client, cast, made, label=f"Alpha {uuid.uuid4().hex[:5]}")
    b = _field(client, cast, made, label=f"Beta {uuid.uuid4().hex[:5]}")
    r = client.patch(f"/api/profile-fields/matter/{a['field_key']}", json={"label": "Renamed alpha " + a["field_key"][-5:], "section": "Engagement",
                                                                            "required": False, "show_in_list": True}, headers=h)
    assert r.status_code == 200 and r.json()["section"] == "Engagement" and r.json()["show_in_list"] is True
    assert r.json()["field_key"] == a["field_key"]  # the key never changes: stored values depend on it
    assert client.patch(f"/api/profile-fields/matter/{a['field_key']}", json={"label": b["label"].upper()}, headers=h).status_code == 409
    assert client.patch(f"/api/profile-fields/matter/{a['field_key']}", json={"kind": "date"}, headers=h).status_code == 422

    order = client.put("/api/profile-fields/matter/order", json={"field_keys": [b["field_key"], a["field_key"]]}, headers=h)
    assert order.status_code == 200
    keys = [f["field_key"] for f in order.json()["items"]]
    assert keys.index(b["field_key"]) < keys.index(a["field_key"])
    assert client.put("/api/profile-fields/matter/order", json={"field_keys": ["ghost"]}, headers=h).status_code == 422


# ── clients ──────────────────────────────────────────────────────────────────

def test_a_client_carries_its_profile(client, cast, made):
    h = as_member(cast["partner"])
    r = client.patch(f"/api/clients/{CLIENT}", headers=h, json={"profile": {
        "client_type": "company", "tax_id": "AAACA1234F", "contact_name": "R. Mehta", "contact_email": "r.mehta@example.com",
        "relationship_partner": cast["partner"]}})
    assert r.status_code == 200, r.text
    detail = client.get(f"/api/clients/{CLIENT}", headers=h).json()
    client_row = detail.get("client", detail)
    shown = {f["field_key"]: f for s in client_row["profile_sections"] for f in s["fields"]}
    assert shown["client_type"]["display"] == "Company" and shown["tax_id"]["value"] == "AAACA1234F"
    assert client.patch(f"/api/clients/{CLIENT}", headers=h, json={"profile": {"tax_id": None}}).status_code == 200
    assert client.patch(f"/api/clients/{CLIENT}", headers=h, json={"profile": {"case_number": "x"}}).status_code == 422  # a matter field
