"""Plan 21 S10: recently opened, favourites, "added by me", saved searches and related documents.

Through the HTTP API against the real database. None of these lists grants access, which is what most
of the tests here are about. Everything created is removed.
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
def cast(seeded):
    with connect() as conn:
        def only(role):
            return [r["member_id"] for r in conn.execute(
                "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = %s AND m.active ORDER BY 1", (role,))
                if access.member_roles(conn, r["member_id"]) == [role]]
        partners, earners = only("partner"), only("fee_earner")
    if not partners or len(earners) < 2:
        pytest.skip("needs a partner and two fee earners")
    return {"lead": partners[0], "member": earners[0], "outsider": earners[1]}


@pytest.fixture
def space(client, cast):
    """A team-only matter (lead + one member) holding two documents; everything personal is cleaned up after."""
    from app.documents.editing import wait_for_indexing
    from app.ingest.purge import purge_documents

    r = client.post("/api/matters", headers=as_member(cast["lead"]), json={
        "title": f"Personal lists test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": "team",
        "lead_member_id": cast["lead"], "team": [{"member_id": cast["member"], "role": "Associate"}]})
    assert r.status_code == 201, r.text
    mid = r.json()["matter_id"]
    wait_for_indexing()
    docs = []
    for who, label in ((cast["lead"], "lease"), (cast["member"], "notice")):
        name = f"{label}-{uuid.uuid4().hex[:8]}.txt"
        up = client.post("/api/uploads/batches", data={"matter_id": mid}, headers=as_member(who),
                         files=[("files", (name, io.BytesIO(f"The {label}. {uuid.uuid4().hex}".encode()), "text/plain"))])
        assert up.status_code == 200, up.text
        bid = up.json()["batch_id"]
        assert client.post(f"/api/uploads/batches/{bid}/run", headers=as_member(who)).status_code == 200
        wait_for_indexing()
        with connect() as conn:
            docs.append(conn.execute("SELECT document_id FROM upload_batch_files WHERE batch_id = %s", (bid,)).fetchone()["document_id"])
    yield {"matter": mid, "lease": docs[0], "notice": docs[1]}
    wait_for_indexing()
    people = list(cast.values())
    with connect() as conn:
        conn.execute("DELETE FROM member_recents WHERE member_id = ANY(%s) AND object_id = ANY(%s)", (people, docs + [mid]))
        conn.execute("DELETE FROM member_favourites WHERE member_id = ANY(%s) AND object_id = ANY(%s)", (people, docs))
        conn.execute("DELETE FROM saved_searches WHERE member_id = ANY(%s) AND name LIKE 'T10 %%'", (people,))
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
        conn.commit()


def _ids(client, member, url) -> list[str]:
    r = client.get(url, headers=as_member(member))
    assert r.status_code == 200, r.text
    return [i.get("document_id") or i.get("matter_id") for i in r.json()["items"]]


# ── recently opened ──────────────────────────────────────────────────────────

def test_opening_a_document_or_matter_puts_it_on_top_of_the_recent_list(client, cast, space):
    me = cast["member"]
    for doc in (space["lease"], space["notice"], space["lease"]):
        assert client.get(f"/api/documents/{doc}", headers=as_member(me)).status_code == 200
    assert _ids(client, me, "/api/me/recents?type=document&limit=2") == [space["lease"], space["notice"]]
    with connect() as conn:
        hits = conn.execute("SELECT hits FROM member_recents WHERE member_id = %s AND object_id = %s", (me, space["lease"])).fetchone()["hits"]
    assert hits == 2
    assert client.get(f"/api/matters/{space['matter']}", headers=as_member(me)).status_code == 200
    assert _ids(client, me, "/api/me/recents?type=matter&limit=1") == [space["matter"]]
    # Someone else's opening is theirs alone; a lookup made by a program (track=false) does not count.
    assert space["lease"] not in _ids(client, cast["lead"], "/api/me/recents?type=document")
    assert client.get(f"/api/documents/{space['notice']}?lean=true&track=false", headers=as_member(cast["lead"])).status_code == 200
    assert space["notice"] not in _ids(client, cast["lead"], "/api/me/recents?type=document")
    listed = client.get(f"/api/documents?matter_id={space['matter']}&recent=true&sort=opened&dir=desc", headers=as_member(me)).json()["items"]
    assert [d["document_id"] for d in listed] == [space["lease"], space["notice"]] and listed[0]["opened_at"]


def test_a_recent_entry_disappears_with_the_access(client, cast, space):
    me = cast["member"]
    assert client.get(f"/api/documents/{space['lease']}", headers=as_member(me)).status_code == 200
    assert client.get(f"/api/matters/{space['matter']}", headers=as_member(me)).status_code == 200
    assert space["lease"] in _ids(client, me, "/api/me/recents?type=document")
    assert client.delete(f"/api/matters/{space['matter']}/team/{me}", headers=as_member(cast["lead"])).status_code in (200, 204)
    assert space["lease"] not in _ids(client, me, "/api/me/recents?type=document")
    assert space["matter"] not in _ids(client, me, "/api/me/recents?type=matter")
    # A document that could not be opened leaves no trace on the list.
    assert client.get(f"/api/documents/{space['notice']}", headers=as_member(cast["outsider"])).status_code == 404
    assert _ids(client, cast["outsider"], "/api/me/recents?type=document").count(space["notice"]) == 0


# ── favourites ───────────────────────────────────────────────────────────────

def test_favourites_are_personal_and_only_for_what_you_can_open(client, cast, space):
    me, lease = cast["member"], space["lease"]
    assert client.put(f"/api/me/favourites/document/{lease}", headers=as_member(me)).json() == {"object_type": "document", "object_id": lease, "is_favourite": True}
    assert client.put(f"/api/me/favourites/document/{lease}", headers=as_member(me)).status_code == 200  # twice is fine
    assert _ids(client, me, "/api/me/favourites") == [lease]
    assert _ids(client, cast["lead"], "/api/me/favourites").count(lease) == 0
    assert client.put(f"/api/me/favourites/document/{lease}", headers=as_member(cast["outsider"])).status_code == 404
    assert client.put(f"/api/me/favourites/matter/{space['matter']}", headers=as_member(me)).status_code == 422

    listed = client.get(f"/api/documents?matter_id={space['matter']}", headers=as_member(me)).json()["items"]
    assert {d["document_id"]: d["is_favourite"] for d in listed} == {lease: True, space["notice"]: False}
    only = client.get(f"/api/documents?matter_id={space['matter']}&favourite=true", headers=as_member(me)).json()
    assert only["total"] == 1 and only["items"][0]["document_id"] == lease
    detail = client.get(f"/api/documents/{lease}", headers=as_member(me)).json()
    assert (detail.get("document") or detail)["is_favourite"] is True

    assert client.delete(f"/api/me/favourites/document/{lease}", headers=as_member(me)).json()["is_favourite"] is False
    assert _ids(client, me, "/api/me/favourites") == []


def test_added_by_me_lists_what_a_person_uploaded_or_versioned(client, cast, space):
    mine = lambda who: [d["document_id"] for d in client.get(  # noqa: E731
        f"/api/documents?matter_id={space['matter']}&mine=true", headers=as_member(who)).json()["items"]]
    assert mine(cast["lead"]) == [space["lease"]] and mine(cast["member"]) == [space["notice"]]
    r = client.post(f"/api/editor/documents/{space['lease']}/versions", data={"note": "clause 9"}, headers=as_member(cast["member"]),
                    files={"file": ("lease.txt", io.BytesIO(b"The lease, revised."), "text/plain")})
    assert r.status_code == 201, r.text
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    assert sorted(mine(cast["member"])) == sorted([space["lease"], space["notice"]])


# ── saved searches ───────────────────────────────────────────────────────────

def test_saved_searches_keep_filters_and_can_be_shared_with_the_firm(client, cast, space):
    me, other = as_member(cast["member"]), as_member(cast["lead"])
    body = {"name": "  T10   Leases in  dispute ", "kind": "documents", "params": {"q": "lease", "type": "Agreement", "empty": "", "view": "mine"}}
    made = client.post("/api/me/saved-searches", json=body, headers=me)
    assert made.status_code == 201, made.text
    s = made.json()
    assert s["name"] == "T10 Leases in dispute" and s["params"] == {"q": "lease", "type": "Agreement", "view": "mine"} and s["mine"] and not s["shared"]
    assert client.post("/api/me/saved-searches", json={**body, "name": "t10 leases IN dispute"}, headers=me).status_code == 409
    assert client.post("/api/me/saved-searches", json={**body, "name": "T10 x", "kind": "people"}, headers=me).status_code == 422
    assert client.post("/api/me/saved-searches", json={**body, "name": "T10 big", "params": {"q": "x" * 5000}}, headers=me).status_code == 422
    assert client.post("/api/me/saved-searches", json={**body, "name": "T10 y", "surprise": 1}, headers=me).status_code == 422

    names = lambda h, kind="documents": [x["name"] for x in client.get(f"/api/me/saved-searches?kind={kind}", headers=h).json()["items"]]  # noqa: E731
    assert "T10 Leases in dispute" in names(me) and "T10 Leases in dispute" not in names(other)
    assert names(me, "matters").count("T10 Leases in dispute") == 0

    shared = client.patch(f"/api/me/saved-searches/{s['search_id']}", json={"shared": True, "name": "T10 Lease disputes"}, headers=me)
    assert shared.status_code == 200 and shared.json()["shared"] is True
    seen = next(x for x in client.get("/api/me/saved-searches?kind=documents", headers=other).json()["items"] if x["search_id"] == s["search_id"])
    assert seen["mine"] is False and seen["owner_name"] and seen["name"] == "T10 Lease disputes"
    assert client.patch(f"/api/me/saved-searches/{s['search_id']}", json={"name": "T10 hijack"}, headers=other).status_code == 403
    assert client.delete(f"/api/me/saved-searches/{s['search_id']}", headers=other).status_code == 403
    assert client.delete(f"/api/me/saved-searches/{s['search_id']}", headers=me).status_code == 204
    assert client.delete(f"/api/me/saved-searches/{s['search_id']}", headers=me).status_code == 404


# ── related documents ────────────────────────────────────────────────────────

def test_related_documents_read_from_both_sides(client, cast, space):
    lease, notice, me = space["lease"], space["notice"], as_member(cast["member"])
    made = client.post(f"/api/documents/{notice}/related", json={"document_id": lease, "relation": "reply_to"}, headers=me)
    assert made.status_code == 201, made.text
    assert [(d["document_id"], d["relation"], d["relation_label"]) for d in made.json()["items"]] == [(lease, "reply_to", "Reply to")]
    back = client.get(f"/api/documents/{lease}/related", headers=me).json()
    assert [(d["document_id"], d["relation"], d["relation_label"]) for d in back["items"]] == [(notice, "replied_by", "Replied to by")]
    assert {"value": "related", "label": "Related to"} in back["relations"]

    assert client.post(f"/api/documents/{lease}/related", json={"document_id": notice}, headers=me).status_code == 409   # already linked
    assert client.post(f"/api/documents/{lease}/related", json={"document_id": lease}, headers=me).status_code == 422
    assert client.post(f"/api/documents/{lease}/related", json={"document_id": notice, "relation": "cousin"}, headers=me).status_code == 422
    assert client.delete(f"/api/documents/{lease}/related/{notice}", headers=me).json()["items"] == []
    assert client.delete(f"/api/documents/{lease}/related/{notice}", headers=me).status_code == 404


def test_a_document_can_be_linked_by_its_number_and_links_never_leak(client, cast, space):
    lease, notice, me = space["lease"], space["notice"], as_member(cast["member"])
    with connect() as conn:
        number = conn.execute("SELECT doc_number FROM documents WHERE document_id = %s", (lease,)).fetchone()["doc_number"]
    made = client.post(f"/api/documents/{notice}/related", json={"document_id": str(number), "relation": "attachment_of"}, headers=me)
    assert made.status_code == 201 and made.json()["items"][0]["document_id"] == lease
    out = as_member(cast["outsider"])
    assert client.get(f"/api/documents/{notice}/related", headers=out).status_code == 404
    assert client.post(f"/api/documents/{notice}/related", json={"document_id": lease}, headers=out).status_code == 404

    # Make the lease private to the lead: the member still reads the notice but no longer sees the link.
    r = client.put(f"/api/editor/documents/{lease}/privacy", json={"visibility": "private", "shares": []}, headers=as_member(cast["lead"]))
    assert r.status_code == 200, r.text
    assert client.get(f"/api/documents/{notice}/related", headers=me).json()["items"] == []
    assert [d["document_id"] for d in client.get(f"/api/documents/{lease}/related", headers=as_member(cast["lead"])).json()["items"]] == [notice]
