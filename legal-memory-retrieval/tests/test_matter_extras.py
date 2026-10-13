"""Plan 23, pile 1 (first batch): matter notes; records management filing onto a closed matter; a zip of a
matter's or a folder's documents; a share link that dies with its maker's access.

Through the HTTP API against the real database. Everything created here is removed.
"""
from __future__ import annotations

import io
import uuid
import zipfile

import pytest

from app import access
from app.db.connection import connect
from tests.conftest import as_member

CLIENT = "CLI-00901"  # Acme Technologies (active)
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")


@pytest.fixture(scope="module")
def world(seeded, client):
    from app.documents.editing import wait_for_indexing
    from app.ingest.purge import purge_documents

    with connect() as conn:
        def only(role):
            return [r["member_id"] for r in conn.execute(
                "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = %s AND m.active ORDER BY 1", (role,))
                if access.member_roles(conn, r["member_id"]) == [role]]
        partners, earners = only("partner"), only("fee_earner")
        boss = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'firm_admin' AND m.active ORDER BY 1")
            if access.has_permission(conn, r["member_id"], "users.manage") and access.has_permission(conn, r["member_id"], "settings.manage")]
    if not partners or len(earners) < 3 or not boss:
        pytest.skip("needs a partner, three fee earners and an administrator")
    r = client.post("/api/people", headers=as_member(boss[0]), json={"name": f"Extras Test Records {uuid.uuid4().hex[:6]}", "role": "Records", "roles": ["records_manager"]})
    assert r.status_code == 201, r.text
    rm = r.json()["member_id"]
    made: list[str] = []

    def matter(mode="team", team=("ann", "ben")) -> str:
        r = client.post("/api/matters", headers=as_member(partners[0]), json={
            "title": f"Extras test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": mode,
            "lead_member_id": partners[0], "team": [{"member_id": box[m], "role": "Associate"} for m in team]})
        assert r.status_code == 201, r.text
        made.append(r.json()["matter_id"])
        wait_for_indexing()
        return r.json()["matter_id"]

    def doc(mid, who, name=None, folder="", text=None) -> str:
        up = client.post("/api/uploads/batches", data={"matter_id": mid, "folder_prefix": folder}, headers=as_member(who),
                         files=[("files", (name or f"paper-{uuid.uuid4().hex[:8]}.txt", io.BytesIO((text or f"Paper {uuid.uuid4().hex}").encode()), "text/plain"))])
        assert up.status_code == 200, up.text
        assert client.post(f"/api/uploads/batches/{up.json()['batch_id']}/run", headers=as_member(who)).status_code == 200
        wait_for_indexing()
        with connect() as conn:
            return conn.execute("SELECT document_id FROM upload_batch_files WHERE batch_id = %s", (up.json()["batch_id"],)).fetchone()["document_id"]
    box = {"lead": partners[0], "ann": earners[0], "ben": earners[1], "out": earners[2], "boss": boss[0], "rm": rm, "matter": matter, "doc": doc}
    yield box
    wait_for_indexing()
    with connect() as conn:
        for mid in made:
            docs = [r["document_id"] for r in conn.execute("SELECT document_id FROM documents WHERE matter_id = %s", (mid,)).fetchall()]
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
        for t in ("matter_members", "member_roles", "team_members", "api_keys", "member_recents"):
            conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (rm,))
        conn.execute("DELETE FROM members WHERE member_id = %s", (rm,))
        conn.commit()


@pytest.fixture
def read_only_rule(client, world):
    boss = as_member(world["boss"])
    assert client.put("/api/settings/matters.closed_read_only", json={"value": True}, headers=boss).status_code == 200
    yield
    assert client.put("/api/settings/matters.closed_read_only", json={"value": False}, headers=boss).status_code == 200


# ── notes ────────────────────────────────────────────────────────────────────

def test_matter_notes_are_written_by_the_team_and_read_by_whoever_reads_the_matter(client, world):
    mid = world["matter"](mode="open")
    lead, ann, ben, out = (as_member(world[k]) for k in ("lead", "ann", "ben", "out"))
    assert client.post(f"/api/matters/{mid}/notes", json={"text": "Client prefers calls after 4pm."}, headers=out).status_code == 403   # reads, not on the team
    assert client.post(f"/api/matters/{mid}/notes", json={"text": "   "}, headers=ann).status_code == 422
    first = client.post(f"/api/matters/{mid}/notes", json={"text": "Client prefers calls after 4pm."}, headers=ann)
    assert first.status_code == 201 and first.json()["author_name"] and first.json()["mine"] and first.json()["can_change"], first.text
    second = client.post(f"/api/matters/{mid}/notes", json={"text": "Limitation runs out on 3 March.", "pinned": True}, headers=ben).json()
    seen = client.get(f"/api/matters/{mid}/notes", headers=out).json()["items"]
    assert [n["text"] for n in seen] == ["Limitation runs out on 3 March.", "Client prefers calls after 4pm."]          # pinned first
    assert not any(n["can_change"] for n in seen)

    nid = first.json()["note_id"]
    assert client.patch(f"/api/matters/{mid}/notes/{nid}", json={"text": "hijack"}, headers=ben).status_code == 403    # not his note
    assert client.patch(f"/api/matters/{mid}/notes/{nid}", json={"text": "Client prefers calls after 5pm."}, headers=ann).json()["text"].endswith("5pm.")
    assert client.patch(f"/api/matters/{mid}/notes/{second['note_id']}", json={"pinned": False}, headers=lead).json()["pinned"] is False   # a manager may
    assert client.delete(f"/api/matters/{mid}/notes/{nid}", headers=lead).status_code == 204
    assert client.delete(f"/api/matters/{mid}/notes/{nid}", headers=lead).status_code == 404
    assert [n["note_id"] for n in client.get(f"/api/matters/{mid}/notes", headers=ann).json()["items"]] == [second["note_id"]]
    team_only = world["matter"](mode="team")
    assert client.get(f"/api/matters/{team_only}/notes", headers=out).status_code == 404


# ── records management and a closed matter ───────────────────────────────────

def test_records_management_files_onto_a_closed_matter_without_reopening_it(client, world, read_only_rule):
    from app.documents.editing import wait_for_indexing

    mid = world["matter"]()
    lead = as_member(world["lead"])
    assert client.post(f"/api/matters/{mid}/close", json={"outcome": "Completed"}, headers=lead).status_code == 200
    files = [("files", ("signed copy.txt", io.BytesIO(f"The signed copy. {uuid.uuid4().hex}".encode()), "text/plain"))]
    refused = client.post("/api/uploads/batches", data={"matter_id": mid}, headers=lead, files=files)
    assert refused.status_code == 409 and "read-only" in refused.text                       # the lead must reopen it
    files = [("files", ("signed copy.txt", io.BytesIO(f"The signed copy. {uuid.uuid4().hex}".encode()), "text/plain"))]
    up = client.post("/api/uploads/batches", data={"matter_id": mid, "folder_prefix": "Executed"}, headers=as_member(world["rm"]), files=files)
    assert up.status_code == 200, up.text
    assert client.post(f"/api/uploads/batches/{up.json()['batch_id']}/run", headers=as_member(world["rm"])).status_code == 200
    wait_for_indexing()
    docs = client.get("/api/documents", params={"matter_id": mid}, headers=lead).json()["items"]
    assert [(d["title"], d["folder_path"]) for d in docs] == [("signed copy.txt", "Executed")]
    assert client.get(f"/api/matters/{mid}", headers=lead).json()["matter"]["status"] == "Closed"
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM audit_events WHERE action = 'records.file_closed' AND matter_id = %s", (mid,)).fetchone()["n"] >= 1
    # On an open matter records management has no such standing.
    live = world["matter"]()
    files = [("files", ("x.txt", io.BytesIO(b"x"), "text/plain"))]
    assert client.post("/api/uploads/batches", data={"matter_id": live}, headers=as_member(world["rm"]), files=files).status_code == 404


# ── zip ──────────────────────────────────────────────────────────────────────

def test_a_matter_or_a_folder_downloads_as_one_zip_of_what_the_person_may_download(client, world):
    mid = world["matter"](mode="open")
    lead, ann, out = (as_member(world[k]) for k in ("lead", "ann", "out"))
    a = world["doc"](mid, world["ann"], "plaint.txt", "Pleadings", "The plaint.")
    world["doc"](mid, world["ann"], "reply.txt", "Pleadings/Replies", "The reply.")
    world["doc"](mid, world["ann"], "note.txt", "", "A note.")
    private = world["doc"](mid, world["ann"], "working paper.txt", "Pleadings", "Not for others.")
    assert client.put(f"/api/editor/documents/{private}/privacy", json={"visibility": "private", "shares": []}, headers=ann).status_code == 200

    everything = client.get(f"/api/records/matters/{mid}/documents.zip", headers=ann)
    assert everything.status_code == 200 and everything.headers["content-type"] == "application/zip"
    assert sorted(zipfile.ZipFile(io.BytesIO(everything.content)).namelist()) == ["Pleadings/Replies/reply.txt", "Pleadings/plaint.txt", "Pleadings/working paper.txt", "note.txt"]
    theirs = zipfile.ZipFile(io.BytesIO(client.get(f"/api/records/matters/{mid}/documents.zip", headers=out).content))
    assert sorted(theirs.namelist()) == ["Pleadings/Replies/reply.txt", "Pleadings/plaint.txt", "note.txt"]         # never another person's private paper
    folder = zipfile.ZipFile(io.BytesIO(client.get(f"/api/records/matters/{mid}/documents.zip", params={"folder": "Pleadings"}, headers=out).content))
    assert sorted(folder.namelist()) == ["Replies/reply.txt", "plaint.txt"] and folder.read("plaint.txt") == b"The plaint."
    chosen = client.get(f"/api/records/matters/{mid}/documents.zip", params={"ids": [a]}, headers=out)
    assert zipfile.ZipFile(io.BytesIO(chosen.content)).namelist() == ["Pleadings/plaint.txt"]

    # A view-only matter gives its readers nothing to take away; the team is unaffected.
    assert client.put(f"/api/access/matters/{mid}/view-only", json={"on": True}, headers=lead).status_code == 200
    assert client.get(f"/api/records/matters/{mid}/documents.zip", headers=out).status_code == 404
    assert client.get(f"/api/records/matters/{mid}/documents.zip", headers=ann).status_code == 200
    hidden = world["matter"](mode="team")
    assert client.get(f"/api/records/matters/{hidden}/documents.zip", headers=out).status_code == 404
    with connect() as conn:
        logged = conn.execute("SELECT detail FROM audit_events WHERE action = 'document.download.zip' AND matter_id = %s ORDER BY seq LIMIT 1", (mid,)).fetchone()
    assert logged["detail"]["documents"] == 4


# ── a share link dies with its maker's access ────────────────────────────────

def test_a_share_link_stops_working_when_its_maker_leaves_the_matter(client, world):
    mid = world["matter"]()
    lead, ann = as_member(world["lead"]), as_member(world["ann"])
    did = world["doc"](mid, world["ann"], text="Shared by Ann.")
    made = client.post("/api/sharing/links", json={"document_ids": [did]}, headers=ann)
    assert made.status_code == 201, made.text
    token = made.json()["url_path"].rsplit("/", 1)[1]
    by_lead = client.post("/api/sharing/links", json={"document_ids": [did]}, headers=lead).json()
    assert client.get(f"/api/share/{token}").status_code == 200

    assert client.delete(f"/api/matters/{mid}/team/{world['ann']}", headers=lead).status_code in (200, 204)
    assert client.get(f"/api/share/{token}").status_code == 404                                       # the door closed with her access
    assert client.get(f"/api/share/{token}/documents/{did}/view").status_code == 404
    assert client.get(f"/api/share/{by_lead['url_path'].rsplit('/', 1)[1]}").status_code == 200       # the lead's own link is untouched
    listed = {x["link_id"]: x for x in client.get(f"/api/sharing/matters/{mid}/links", headers=lead).json()["items"]}
    mine = listed[made.json()["link_id"]]
    assert mine["state"] == "withdrawn" and "no longer has access" in mine["withdrawn_because"]
    # Putting her back does not revive it: a withdrawn link stays withdrawn.
    assert client.put(f"/api/matters/{mid}/team/{world['ann']}", json={"role": "Associate"}, headers=lead).status_code == 200
    assert client.get(f"/api/share/{token}").status_code == 404


def test_the_links_list_withdraws_an_orphaned_link_without_waiting_for_a_visit(client, world):
    mid = world["matter"]()
    lead = as_member(world["lead"])
    did = world["doc"](mid, world["ben"])
    link = client.post("/api/sharing/upload-requests", json={"matter_id": mid}, headers=as_member(world["ben"])).json()
    assert client.post(f"/api/access/matters/{mid}/screens", headers=as_member(world["boss"]), json={"member_id": world["ben"], "reason": "conflict"}).status_code == 201
    listed = {x["link_id"]: x["state"] for x in client.get(f"/api/sharing/matters/{mid}/links", headers=lead).json()["items"]}
    assert listed[link["link_id"]] == "withdrawn" and did
