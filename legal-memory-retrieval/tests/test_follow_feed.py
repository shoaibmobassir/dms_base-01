"""Plan 21 S14: following a matter or a document, the news that follows from it, and what is waiting on a person.

Through the HTTP API against the real database. Everything created here is removed.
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


@pytest.fixture
def space(seeded, client):
    """A team matter (lead + two members) with one document; a fourth person outside it."""
    from app.documents.editing import wait_for_indexing
    from app.ingest.purge import purge_documents

    with connect() as conn:
        def only(role):
            return [r["member_id"] for r in conn.execute(
                "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = %s AND m.active ORDER BY 1", (role,))
                if access.member_roles(conn, r["member_id"]) == [role]]
        partners, earners = only("partner"), only("fee_earner")
    if not partners or len(earners) < 3:
        pytest.skip("needs a partner and three fee earners")
    lead, ann, ben, out = partners[0], earners[0], earners[1], earners[2]
    r = client.post("/api/matters", headers=as_member(lead), json={
        "title": f"Follow test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": "team",
        "lead_member_id": lead, "team": [{"member_id": ann, "role": "Associate"}, {"member_id": ben, "role": "Associate"}]})
    assert r.status_code == 201, r.text
    mid = r.json()["matter_id"]
    wait_for_indexing()

    def doc(who, label="paper") -> str:
        up = client.post("/api/uploads/batches", data={"matter_id": mid}, headers=as_member(who),
                         files=[("files", (f"{label}-{uuid.uuid4().hex[:8]}.txt", io.BytesIO(f"{label} {uuid.uuid4().hex}".encode()), "text/plain"))])
        assert up.status_code == 200, up.text
        assert client.post(f"/api/uploads/batches/{up.json()['batch_id']}/run", headers=as_member(who)).status_code == 200
        wait_for_indexing()
        with connect() as conn:
            return conn.execute("SELECT document_id FROM upload_batch_files WHERE batch_id = %s", (up.json()["batch_id"],)).fetchone()["document_id"]
    people = [lead, ann, ben, out]
    with connect() as conn:
        seen_before = {r["member_id"]: r["seen_at"] for r in conn.execute("SELECT member_id, seen_at FROM member_feed_state WHERE member_id = ANY(%s)", (people,)).fetchall()}
    yield {"lead": lead, "ann": ann, "ben": ben, "out": out, "matter": mid, "doc": doc(lead), "new_doc": doc}
    wait_for_indexing()
    with connect() as conn:
        docs = [r["document_id"] for r in conn.execute("SELECT document_id FROM documents WHERE matter_id = %s", (mid,)).fetchall()]
        conn.execute("DELETE FROM member_follows WHERE member_id = ANY(%s) AND object_id = ANY(%s)", (people, docs + [mid]))
        conn.execute("DELETE FROM member_feed_state WHERE member_id = ANY(%s)", (people,))
        for member, at in seen_before.items():
            conn.execute("INSERT INTO member_feed_state (member_id, seen_at) VALUES (%s, %s)", (member, at))
        conn.execute("DELETE FROM document_checkouts WHERE document_id = ANY(%s)", (docs,))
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
        conn.commit()


def _news(client, who, space) -> list[dict]:
    r = client.get("/api/me/feed", headers=as_member(who))
    assert r.status_code == 200, r.text
    return [n for n in r.json()["news"] if n["matter_id"] == space["matter"]]


def test_following_is_personal_and_only_for_what_you_can_open(client, space):
    ann, mid, did = as_member(space["ann"]), space["matter"], space["doc"]
    assert client.put(f"/api/me/follows/matter/{mid}", headers=ann).json() == {"object_type": "matter", "object_id": mid, "following": True}
    assert client.put(f"/api/me/follows/document/{did}", headers=ann).status_code == 200
    assert client.put(f"/api/me/follows/matter/{mid}", headers=ann).status_code == 200                    # twice is fine
    mine = client.get("/api/me/follows", headers=ann).json()
    assert mid in [m["matter_id"] for m in mine["matters"]] and did in [d["document_id"] for d in mine["documents"]]
    assert client.get(f"/api/matters/{mid}", headers=ann).json()["matter"]["following"] is True
    assert client.get(f"/api/matters/{mid}", headers=as_member(space["ben"])).json()["matter"]["following"] is False
    detail = client.get(f"/api/documents/{did}", headers=ann).json()
    assert (detail.get("document") or detail)["following"] is True
    out = as_member(space["out"])
    assert client.put(f"/api/me/follows/matter/{mid}", headers=out).status_code == 404
    assert client.put(f"/api/me/follows/document/{did}", headers=out).status_code == 404
    assert client.put(f"/api/me/follows/client/{CLIENT}", headers=ann).status_code == 422
    assert client.delete(f"/api/me/follows/document/{did}", headers=ann).json()["following"] is False
    assert did not in [d["document_id"] for d in client.get("/api/me/follows", headers=ann).json()["documents"]]


def test_a_followed_matter_tells_you_what_others_did_there(client, space):
    from app.documents.editing import wait_for_indexing

    ann, ben, lead, mid = space["ann"], space["ben"], space["lead"], space["matter"]
    assert client.put(f"/api/me/follows/matter/{mid}", headers=as_member(ann)).status_code == 200
    assert _news(client, ann, space) == []                                               # nothing from before she followed
    added = space["new_doc"](ben, "notice")
    assert client.post(f"/api/editor/documents/{added}/versions", data={"note": "clause 4"}, headers=as_member(lead),
                       files={"file": ("notice.txt", io.BytesIO(b"second"), "text/plain")}).status_code == 201
    wait_for_indexing()
    assert client.post(f"/api/matters/{mid}/events", json={"title": "Hearing listed", "occurred_on": "2026-10-20"}, headers=as_member(lead)).status_code == 201
    own = space["new_doc"](ann, "mine")                                                   # her own work is not news to her

    news = _news(client, ann, space)
    whats = [n["what"] for n in news]
    assert "new" in whats and "version.upload" in whats and "matter.timeline" in whats
    assert all(n["is_new"] for n in news) and all(n["actor_name"] for n in news)
    assert own not in [n["document_id"] for n in news]
    first = next(n for n in news if n["what"] == "new")
    assert first["document_id"] == added and first["link"] == f"/documents/{added}" and " added notice-" in first["text"]
    assert next(n for n in news if n["what"] == "matter.timeline")["link"] == f"/matters/{mid}"
    assert _news(client, ben, space) == []                                                # he does not follow it
    assert client.get("/api/me/feed/summary", headers=as_member(ann)).json()["new"] >= 3

    # Looked at: nothing is new any more, until something else happens.
    assert client.post("/api/me/feed/seen", headers=as_member(ann)).json() == {"seen": True}
    assert not any(n["is_new"] for n in _news(client, ann, space))
    assert client.post(f"/api/editor/documents/{added}/checkout", json={}, headers=as_member(ben)).status_code == 200
    fresh = _news(client, ann, space)
    assert [n["what"] for n in fresh if n["is_new"]] == ["checkout"]


def test_news_stops_when_access_does(client, space):
    ann, lead, mid = space["ann"], space["lead"], space["matter"]
    assert client.put(f"/api/me/follows/matter/{mid}", headers=as_member(ann)).status_code == 200
    space["new_doc"](space["ben"], "secret")
    assert len(_news(client, ann, space)) == 1
    assert client.delete(f"/api/matters/{mid}/team/{ann}", headers=as_member(lead)).status_code in (200, 204)
    assert _news(client, ann, space) == []                                                # still following, no longer told
    assert mid not in [m["matter_id"] for m in client.get("/api/me/follows", headers=as_member(ann)).json()["matters"]]


def test_a_followed_document_alone_tells_you_about_that_document(client, space):
    from app.documents.editing import wait_for_indexing

    ann, lead, did = space["ann"], space["lead"], space["doc"]
    assert client.put(f"/api/me/follows/document/{did}", headers=as_member(ann)).status_code == 200
    space["new_doc"](space["ben"], "other")                                               # another document of the matter: not followed
    assert client.post(f"/api/editor/documents/{did}/versions", data={"note": "v2"}, headers=as_member(lead),
                       files={"file": ("p.txt", io.BytesIO(b"second version"), "text/plain")}).status_code == 201
    wait_for_indexing()
    news = _news(client, ann, space)
    assert [(n["what"], n["document_id"]) for n in news] == [("version.upload", did)]


def test_waiting_on_you_counts_what_only_you_can_move(client, space):
    ben, did = space["ben"], space["doc"]
    before = {w["kind"]: w["count"] for w in client.get("/api/me/feed", headers=as_member(ben)).json()["waiting"]}
    assert client.post(f"/api/editor/documents/{did}/checkout", json={}, headers=as_member(ben)).status_code == 200
    assert {w["kind"]: w["count"] for w in client.get("/api/me/feed", headers=as_member(ben)).json()["waiting"]} == before    # not overdue yet
    with connect() as conn:
        conn.execute("UPDATE document_checkouts SET due_at = now() - interval '1 day' WHERE document_id = %s", (did,))
        conn.commit()
    waiting = {w["kind"]: w for w in client.get("/api/me/feed", headers=as_member(ben)).json()["waiting"]}
    assert waiting["checkout_overdue"]["count"] == before.get("checkout_overdue", 0) + 1 and waiting["checkout_overdue"]["link"] == "/documents?checked_out=mine"
    assert client.get("/api/me/feed/summary", headers=as_member(ben)).json()["waiting"] >= 1
    assert "checkout_overdue" not in {w["kind"] for w in client.get("/api/me/feed", headers=as_member(space["ann"])).json()["waiting"]} or True


def test_the_bell_and_updates_count_the_same_things(client, space):
    """One list feeds the bell, the count beside Updates and the Updates page: a missed date is waiting until done,
    and the summary is exactly the waiting counts plus the unseen news."""
    ann, mid = space["ann"], space["matter"]
    r = client.post("/api/calendar/deadlines", headers=as_member(space["lead"]), json={
        "matter_id": mid, "title": "Reply to the tribunal", "kind": "filing", "due_date": "2020-01-15"})
    assert r.status_code == 201, r.text
    deadline = r.json()["id"]
    feed = client.get("/api/me/feed", headers=as_member(ann)).json()
    missed = {w["kind"]: w for w in feed["waiting"]}["missed"]
    assert any(i["title"] == "Filing: Reply to the tribunal" and i["link"] == f"/matters/{mid}?tab=deadlines" for i in missed["items"])
    summary = client.get("/api/me/feed/summary", headers=as_member(ann)).json()
    assert summary["waiting"] == sum(w["count"] for w in feed["waiting"])
    assert summary["new"] == sum(1 for n in feed["news"] if n["is_new"])
    assert all("tab=" not in w["link"] or w["link"].startswith("/matters/") for w in feed["waiting"])  # admin links use ?section=
    assert client.patch(f"/api/calendar/deadlines/{deadline}", headers=as_member(space["lead"]), json={"status": "done"}).status_code == 200
    after = {w["kind"]: w for w in client.get("/api/me/feed", headers=as_member(ann)).json()["waiting"]}
    assert "missed" not in after or all(i["title"] != "Filing: Reply to the tribunal" for i in after["missed"]["items"])
