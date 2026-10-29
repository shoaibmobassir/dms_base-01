"""Plan 23, pile 1: a client's group, its contacts, the warning before the same client is entered twice, and
merging two client records into one.

Through the HTTP API against the real database. Clients, checks and matters made here are removed.
"""
from __future__ import annotations

import uuid

import pytest

from app import access
from app.db.connection import connect
from tests.conftest import as_member

_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")


@pytest.fixture
def world(seeded, client):
    from app.documents.editing import wait_for_indexing

    with connect() as conn:
        def only(role):
            return [r["member_id"] for r in conn.execute(
                "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = %s AND m.active ORDER BY 1", (role,))
                if access.member_roles(conn, r["member_id"]) == [role]]
        partners, earners = only("partner"), only("fee_earner")
        risk = [r["member_id"] for r in conn.execute("SELECT member_id FROM members WHERE active ORDER BY 1").fetchall()
                if access.has_permission(conn, r["member_id"], "walls.manage")]
        # Someone who may neither add clients nor open matters (fee earners open matters by default since plan 29).
        neither = [r["member_id"] for r in conn.execute("SELECT member_id FROM members WHERE active AND NOT coalesce(is_service, false) ORDER BY 1").fetchall()
                   if not access.has_permission(conn, r["member_id"], "clients.create") and not access.has_permission(conn, r["member_id"], "matters.create")]
    if not partners or not earners or not risk:
        pytest.skip("needs a partner, a fee earner and a Risk officer")
    tag = uuid.uuid4().hex[:8]
    box = {"partner": partners[0], "earner": earners[0], "risk": risk[0], "neither": neither[0] if neither else None, "tag": tag,
           "clients": [], "checks": [], "matters": []}

    def new_client(name, expect=201, **extra):
        check = client.post("/api/conflicts/check", json={"names": [name], "purpose": "new client"}, headers=as_member(partners[0]))
        assert check.status_code == 201, check.text
        box["checks"].append(check.json()["check_id"])
        r = client.post("/api/clients", json={"name": name, "check_id": check.json()["check_id"], **extra}, headers=as_member(partners[0]))
        assert r.status_code == expect, r.text
        if r.status_code == 201:
            box["clients"].append(r.json()["client_id"])
            if r.json()["status"] == "prospective":     # the check found look-alikes: Risk clears it, as it would in life
                ok = client.post(f"/api/conflicts/{check.json()['check_id']}/decision", json={"decision": "clear", "notes": "test"}, headers=as_member(risk[0]))
                assert ok.status_code == 200, ok.text
        return r.json()

    def new_matter(client_id, title):
        r = client.post("/api/matters", headers=as_member(partners[0]),
                        json={"title": title, "client_id": client_id, "practice_area": "Corporate", "lead_member_id": partners[0]})
        assert r.status_code == 201, r.text
        box["matters"].append(r.json()["matter_id"])
        wait_for_indexing()
        return r.json()
    box["new_client"], box["new_matter"] = new_client, new_matter
    yield box
    wait_for_indexing()
    with connect() as conn:
        for mid in box["matters"]:
            conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
            for t in _MATTER_TABLES:
                conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        conn.execute("UPDATE clients SET merged_into = NULL, parent_client_id = NULL WHERE client_id = ANY(%s)", (box["clients"],))
        conn.execute("DELETE FROM clients WHERE client_id = ANY(%s)", (box["clients"],))
        conn.execute("DELETE FROM conflict_checks WHERE check_id = ANY(%s)", (box["checks"],))
        conn.commit()


def test_a_client_that_looks_the_same_is_flagged_before_it_is_entered_twice(client, world):
    tag, partner = world["tag"], as_member(world["partner"])
    first = world["new_client"](f"Zorvane Industries {tag} Private Limited", profile={"tax_id": f"AAACZ{tag[:4].upper()}Q"})
    found = client.get("/api/clients/duplicates/check", params={"name": f"Zorvane Industries {tag} Pvt. Ltd."}, headers=partner).json()["items"]
    assert [(f["client_id"], f["why"], f["certain"]) for f in found] == [(first["client_id"], "the same name", True)]
    by_tax = client.get("/api/clients/duplicates/check", params={"name": "Something Else Entirely", "tax_id": f"aaacz{tag[:4]}q"}, headers=partner).json()["items"]
    assert by_tax and by_tax[0]["why"] == "the same tax or registration number"
    assert client.get("/api/clients/duplicates/check", params={"name": f"Unrelated Holdings {tag}"}, headers=partner).json()["items"] == []
    if world["neither"]:
        assert client.get("/api/clients/duplicates/check", params={"name": "Zorvane"}, headers=as_member(world["neither"])).status_code == 403

    refused = world["new_client"](f"Zorvane Industries {tag} Ltd", expect=409)
    assert "looks like an existing client" in refused["detail"]["message"] and refused["detail"]["similar"][0]["client_id"] == first["client_id"]
    different = world["new_client"](f"Zorvane Industries {tag} Ltd", confirm_not_duplicate=True)      # a person said it is a different client
    assert different["client_id"] != first["client_id"]


def test_a_client_belongs_to_a_group_and_groups_cannot_loop(client, world):
    tag, partner = world["tag"], as_member(world["partner"])
    parent = world["new_client"](f"Quellon Group {tag}")
    child = world["new_client"](f"Quellon Shipping {tag}")
    grandchild = world["new_client"](f"Quellon Ports {tag}")
    assert client.put(f"/api/clients/{child['client_id']}/parent", json={"parent_client_id": parent["client_id"]}, headers=as_member(world["earner"])).status_code == 403
    out = client.put(f"/api/clients/{child['client_id']}/parent", json={"parent_client_id": parent["client_id"]}, headers=partner)
    assert out.status_code == 200 and out.json()["parent"]["client_id"] == parent["client_id"]
    assert client.put(f"/api/clients/{grandchild['client_id']}/parent", json={"parent_client_id": child["client_id"]}, headers=partner).status_code == 200
    assert client.put(f"/api/clients/{parent['client_id']}/parent", json={"parent_client_id": grandchild["client_id"]}, headers=partner).status_code == 409   # a loop
    assert client.put(f"/api/clients/{parent['client_id']}/parent", json={"parent_client_id": parent["client_id"]}, headers=partner).status_code == 422
    page = client.get(f"/api/clients/{parent['client_id']}", headers=partner).json()
    assert [c["client_id"] for c in page["group"]["children"]] == [child["client_id"]] and page["group"]["parent"] is None
    assert client.get(f"/api/clients/{child['client_id']}", headers=partner).json()["group"]["parent"]["name"] == f"Quellon Group {tag}"
    assert client.put(f"/api/clients/{child['client_id']}/parent", json={"parent_client_id": None}, headers=partner).json()["parent"] is None


def test_a_client_has_contacts_and_one_of_them_is_the_main_one(client, world):
    partner = as_member(world["partner"])
    cid = world["new_client"](f"Brevik Foods {world['tag']}")["client_id"]
    base = f"/api/clients/{cid}/contacts"
    assert client.post(base, json={"name": "  "}, headers=partner).status_code == 422
    assert client.post(base, json={"name": "Asha Rao", "email": "not an email"}, headers=partner).status_code == 422
    assert client.post(base, json={"name": "Asha Rao"}, headers=as_member(world["earner"])).status_code == 403
    one_ = client.post(base, json={"name": "Asha Rao", "title": "General Counsel", "email": "Asha.Rao@Brevik.example", "phone": "+91 98 0000 0000", "is_primary": True}, headers=partner)
    assert one_.status_code == 201, one_.text
    asha = one_.json()["items"][0]
    assert asha["email"] == "asha.rao@brevik.example" and asha["is_primary"] is True
    two = client.post(base, json={"name": "Dev Shah", "title": "CFO", "is_primary": True}, headers=partner).json()["items"]
    assert [(c["name"], c["is_primary"]) for c in two] == [("Dev Shah", True), ("Asha Rao", False)]           # one main contact at a time
    edited = client.patch(f"{base}/{asha['contact_id']}", json={"phone": "+91 98 1111 1111"}, headers=partner).json()["items"]
    assert next(c for c in edited if c["contact_id"] == asha["contact_id"])["phone"] == "+91 98 1111 1111"
    assert [c["name"] for c in client.get(f"/api/clients/{cid}", headers=partner).json()["contacts"]] == ["Dev Shah", "Asha Rao"]
    assert [c["name"] for c in client.delete(f"{base}/{asha['contact_id']}", headers=partner).json()["items"]] == ["Dev Shah"]
    assert client.delete(f"{base}/{asha['contact_id']}", headers=partner).status_code == 404


def test_merging_two_records_moves_everything_and_keeps_both_numbers(client, world):
    tag, partner = world["tag"], as_member(world["partner"])
    keep = world["new_client"](f"Halvorsen Marine {tag}")
    dup = world["new_client"](f"Halvorsen Marine AS {tag}", confirm_not_duplicate=True, aliases=[f"HM {tag}"])
    child = world["new_client"](f"Halvorsen Leasing {tag}")
    assert client.put(f"/api/clients/{child['client_id']}/parent", json={"parent_client_id": dup["client_id"]}, headers=partner).status_code == 200
    assert client.post(f"/api/clients/{dup['client_id']}/contacts", json={"name": "Ingrid Moe"}, headers=partner).status_code == 201
    matter = world["new_matter"](dup["client_id"], f"Charterparty dispute {tag}")
    wall = client.post(f"/api/access/clients/{dup['client_id']}/screens", json={"member_id": world["earner"], "reason": "acted for the other side"}, headers=as_member(world["risk"]))
    assert wall.status_code == 201, wall.text
    kept_matter = world["new_matter"](keep["client_id"], f"Vessel sale {tag}")

    assert client.get(f"/api/clients/{dup['client_id']}/merge-plan", params={"into": keep["client_id"]}, headers=as_member(world["earner"])).status_code == 403
    assert client.get(f"/api/clients/{dup['client_id']}/merge-plan", params={"into": dup["client_id"]}, headers=partner).status_code == 422
    plan = client.get(f"/api/clients/{dup['client_id']}/merge-plan", params={"into": keep["client_id"]}, headers=partner).json()
    assert plan["moves"]["matters"] == 1 and plan["moves"]["client_contacts"] == 1 and plan["moves"]["client_screens"] == 1 and plan["children"] == 1
    assert client.get(f"/api/clients/{dup['client_id']}", headers=partner).json()["merged_into"] is None                  # the plan changed nothing
    assert client.post(f"/api/clients/{dup['client_id']}/merge", json={"into_client_id": keep["client_id"], "reason": ""}, headers=partner).status_code == 422

    done = client.post(f"/api/clients/{dup['client_id']}/merge", json={"into_client_id": keep["client_id"], "reason": "Same company, entered twice"}, headers=partner)
    assert done.status_code == 200 and done.json()["merged"] is True, done.text
    page = client.get(f"/api/clients/{keep['client_id']}", headers=partner).json()
    assert {m["matter_id"] for m in page["matters"]} == {matter["matter_id"], kept_matter["matter_id"]}
    assert [c["name"] for c in page["contacts"]] == ["Ingrid Moe"] and [c["client_id"] for c in page["group"]["children"]] == [child["client_id"]]
    assert f"Halvorsen Marine AS {tag}" in page["aliases"] and f"HM {tag}" in page["aliases"] and page["former_numbers"] == [dup["client_number"]]
    moved = client.get(f"/api/matters/{matter['matter_id']}", headers=partner).json()["matter"]
    assert moved["client_id"] == keep["client_id"] and moved["client_name"] == f"Halvorsen Marine {tag}" and moved["matter_number"] == matter["matter_number"]   # its number is not rewritten
    # The wall on the merged record now covers the client that stayed, including the matter it already had.
    assert client.get(f"/api/matters/{kept_matter['matter_id']}", headers=as_member(world["earner"])).status_code == 404
    walls = client.get(f"/api/access/clients/{keep['client_id']}/screens", headers=as_member(world["risk"])).json()["items"]
    assert [w["member_id"] for w in walls] == [world["earner"]]

    gone = client.get(f"/api/clients/{dup['client_id']}", headers=partner).json()
    assert gone["merged_into"]["client_id"] == keep["client_id"] and gone["status"] == "inactive"
    listed = client.get("/api/clients", params={"q": f"Halvorsen Marine"}, headers=partner).json()["items"]
    ids = [c["client_id"] for c in listed]
    assert keep["client_id"] in ids and dup["client_id"] not in ids
    by_old_number = client.get("/api/clients", params={"q": dup["client_number"]}, headers=partner).json()["items"]
    assert keep["client_id"] in [c["client_id"] for c in by_old_number]                                         # the old number still finds it
    assert client.post(f"/api/clients/{dup['client_id']}/merge", json={"into_client_id": keep["client_id"], "reason": "again"}, headers=partner).status_code == 409
    again = world["new_client"](f"Halvorsen Marine AS {tag}", expect=409)                                       # the old name is an alias now
    assert again["detail"]["similar"][0]["client_id"] == keep["client_id"]
    with connect() as conn:
        logged = conn.execute("SELECT detail FROM audit_events WHERE action = 'client.merge' AND object_id = %s", (keep["client_id"],)).fetchone()
    assert logged["detail"]["reason"] == "Same company, entered twice" and logged["detail"]["moved"]["matters"] == 1
