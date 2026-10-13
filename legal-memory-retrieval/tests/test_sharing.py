"""Plan 21 S15: links that let someone outside the firm read chosen documents, and links that let them send
files into a matter.

Through the HTTP API against the real database; the outside person is a client with no identity at all.
Everything created here is removed.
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
S = "/api/sharing"


@pytest.fixture(scope="module")
def space(seeded, client):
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
            if access.has_permission(conn, r["member_id"], "settings.manage")]
        settings_before = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM firm_settings WHERE key LIKE 'sharing.%%'").fetchall()}
    if not partners or len(earners) < 3 or not boss:
        pytest.skip("needs a partner, three fee earners and an administrator")
    made = []

    def matter(mode="open") -> str:
        r = client.post("/api/matters", headers=as_member(partners[0]), json={
            "title": f"Sharing test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": mode,
            "lead_member_id": partners[0], "team": [{"member_id": earners[0], "role": "Associate"}, {"member_id": earners[1], "role": "Associate"}]})
        assert r.status_code == 201, r.text
        made.append(r.json()["matter_id"])
        wait_for_indexing()
        return r.json()["matter_id"]

    def doc(mid, who, text=None) -> str:
        up = client.post("/api/uploads/batches", data={"matter_id": mid}, headers=as_member(who),
                         files=[("files", (f"paper-{uuid.uuid4().hex[:8]}.txt", io.BytesIO((text or f"Shared paper {uuid.uuid4().hex}").encode()), "text/plain"))])
        assert up.status_code == 200, up.text
        assert client.post(f"/api/uploads/batches/{up.json()['batch_id']}/run", headers=as_member(who)).status_code == 200
        wait_for_indexing()
        with connect() as conn:
            return conn.execute("SELECT document_id FROM upload_batch_files WHERE batch_id = %s", (up.json()["batch_id"],)).fetchone()["document_id"]
    mid = matter()
    yield {"lead": partners[0], "member": earners[0], "colleague": earners[1], "reader": earners[2], "boss": boss[0], "matter": mid,
           "a": doc(mid, earners[0], "The first paper, for the client."), "b": doc(mid, earners[0]), "new_matter": matter, "new_doc": doc}
    wait_for_indexing()
    with connect() as conn:
        conn.execute("DELETE FROM firm_settings WHERE key LIKE 'sharing.%%'")
        import json

        for key, value in settings_before.items():
            conn.execute("INSERT INTO firm_settings (key, value) VALUES (%s, %s::jsonb)", (key, json.dumps(value)))
        for m in made:
            docs = [r["document_id"] for r in conn.execute("SELECT document_id FROM documents WHERE matter_id = %s", (m,)).fetchall()]
            if docs:
                with conn.transaction():
                    purge_documents(conn, docs)
            conn.execute("DELETE FROM source_file_permissions WHERE source_file_id IN (SELECT source_file_id FROM source_files WHERE matter_id = %s)", (m,))
            conn.execute("DELETE FROM source_files WHERE matter_id = %s", (m,))
            conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (m,))
            conn.execute("DELETE FROM upload_batches WHERE matter_id = %s", (m,))
            for t in _MATTER_TABLES:
                conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (m,))
            conn.execute("DELETE FROM matters WHERE matter_id = %s", (m,))
        conn.commit()


def _link(client, space, who="member", expect=201, **body):
    body.setdefault("document_ids", [space["a"]])
    r = client.post(f"{S}/links", json=body, headers=as_member(space[who]))
    assert r.status_code == expect, r.text
    return r.json()


def _token(link: dict) -> str:
    return link["url_path"].rsplit("/", 1)[1]


# ── making a link ────────────────────────────────────────────────────────────

def test_a_link_is_made_by_someone_who_can_edit_and_its_address_is_shown_once(client, space):
    link = _link(client, space, recipient="priya@acme.example", note="For your review", days=3, allow_download=True)
    assert link["kind"] == "share" and link["state"] == "active" and link["allow_download"] is True and link["recipient"] == "priya@acme.example"
    assert [d["document_id"] for d in link["documents"]] == [space["a"]] and not link["has_passcode"]
    token = _token(link)
    assert len(token) >= 40 and link["url_path"] == f"/s/{token}"
    listed = client.get(f"{S}/matters/{space['matter']}/links", headers=as_member(space["member"])).json()["items"]
    mine = next(x for x in listed if x["link_id"] == link["link_id"])
    assert "url_path" not in mine and mine["can_withdraw"] is True and mine["created_by_name"]
    with connect() as conn:
        stored = conn.execute("SELECT token_hash FROM share_links WHERE link_id = %s", (link["link_id"],)).fetchone()["token_hash"]
    assert token not in stored and len(stored) == 64                                    # only a fingerprint is kept

    assert client.post(f"{S}/links", json={"document_ids": [space["a"]]}, headers=as_member(space["reader"])).status_code == 403    # reads, cannot edit
    assert client.post(f"{S}/links", json={"document_ids": ["DOC-NOPE"]}, headers=as_member(space["member"])).status_code == 404
    assert client.post(f"{S}/links", json={"document_ids": [space["a"]], "days": 400}, headers=as_member(space["member"])).status_code == 422
    assert client.post(f"{S}/links", json={"document_ids": [space["a"]], "days": 91}, headers=as_member(space["member"])).status_code == 422   # past the firm's longest
    assert client.post(f"{S}/links", json={"document_ids": [space["a"]], "passcode": "123"}, headers=as_member(space["member"])).status_code == 422
    other = space["new_doc"](space["new_matter"](), space["member"])
    assert client.post(f"{S}/links", json={"document_ids": [space["a"], other]}, headers=as_member(space["member"])).status_code == 422       # two matters


def test_a_restricted_document_is_shared_only_by_someone_who_manages_it(client, space):
    walled = space["new_doc"](space["matter"], space["member"])
    r = client.put(f"/api/editor/documents/{walled}/privacy", headers=as_member(space["member"]),
                   json={"visibility": "restricted", "shares": [{"principal_type": "member", "principal_id": space["colleague"], "level": "edit"}]})
    assert r.status_code == 200, r.text
    refused = client.post(f"{S}/links", json={"document_ids": [walled]}, headers=as_member(space["colleague"]))
    assert refused.status_code == 403 and "restricted access" in refused.text
    assert client.post(f"{S}/links", json={"document_ids": [walled]}, headers=as_member(space["lead"])).status_code == 201


# ── using a link, with no identity ───────────────────────────────────────────

def test_the_holder_reads_what_was_chosen_and_nothing_else(client, space):
    link = _link(client, space, document_ids=[space["a"]], allow_download=False, note="Please read")
    token = _token(link)
    seen = client.get(f"/api/share/{token}")
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["kind"] == "share" and body["note"] == "Please read" and body["allow_download"] is False and body["from"] and body["firm"]
    assert [d["document_id"] for d in body["documents"]] == [space["a"]] and "matter_id" not in body and "created_by" not in body

    page = client.get(f"/api/share/{token}/documents/{space['a']}/view")
    assert page.status_code == 200 and b"The first paper, for the client." in page.content and page.headers["cache-control"] == "no-store"
    assert page.headers.get_list("content-security-policy") == ["frame-ancestors 'none'"]
    posted = client.post(f"/api/share/{token}/documents/{space['a']}/view", data={"passcode": ""})
    assert posted.status_code == 200 and b"The first paper" in posted.content
    assert client.get(f"/api/share/{token}/documents/{space['a']}/download").status_code == 403           # a read-only link
    assert client.get(f"/api/share/{token}/documents/{space['b']}/view").status_code == 404               # not on this link
    assert client.post(f"/api/share/{token}/files", files=[("files", ("x.txt", io.BytesIO(b"x"), "text/plain"))]).status_code == 404   # not an upload request
    assert client.get("/api/share/" + "x" * 43).status_code == 404

    open_link = _token(_link(client, space, document_ids=[space["a"], space["b"]], allow_download=True))
    got = client.get(f"/api/share/{open_link}/documents/{space['a']}/download")
    assert got.status_code == 200 and got.content == b"The first paper, for the client." and "attachment" in got.headers["content-disposition"]

    activity = client.get(f"{S}/links/{link['link_id']}/activity", headers=as_member(space["member"])).json()["items"]
    assert [e["action"] for e in reversed(activity)][:3] == ["open", "view", "view"] and activity[0]["ip"]
    assert client.get(f"{S}/links/{link['link_id']}/activity", headers=as_member(space["reader"])).status_code == 404


def test_the_page_a_link_opens_carries_nothing_about_it(client, space):
    token = _token(_link(client, space))
    page = client.get(f"/s/{token}")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert space["a"] not in page.text and "The first paper" not in page.text and token not in page.text
    assert len(page.headers.get_list("content-security-policy")) == 1          # one policy: two would apply together and block the page
    csp = page.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "'unsafe-inline'" not in csp and "frame-ancestors 'none'" in csp and "script-src 'nonce-" in csp
    assert page.headers["x-frame-options"] == "DENY" and page.headers["cache-control"] == "no-store"
    assert client.get("/s/anything-at-all").status_code == 200       # the page says nothing about whether a link exists


def test_a_passcode_is_needed_and_wrong_guesses_lock_the_link(client, space):
    token = _token(_link(client, space, passcode="open sesame 42"))
    first = client.get(f"/api/share/{token}")
    assert first.status_code == 401 and first.json()["detail"]["passcode"] is True
    assert client.get(f"/api/share/{token}", headers={"X-Passcode": "open sesame 42"}).status_code == 200
    assert client.post(f"/api/share/{token}/documents/{space['a']}/view", data={"passcode": "open sesame 42"}).status_code == 200
    assert client.get(f"/api/share/{token}/documents/{space['a']}/view").status_code == 401
    for _ in range(5):
        assert client.get(f"/api/share/{token}", headers={"X-Passcode": "guess again"}).status_code == 401
    locked = client.get(f"/api/share/{token}", headers={"X-Passcode": "open sesame 42"})
    assert locked.status_code == 429 and "Too many wrong passcodes" in locked.text       # even the right one, for the rest of the window

    on = client.put("/api/settings/sharing.passcode_required", json={"value": True}, headers=as_member(space["boss"]))
    assert on.status_code == 200, on.text
    assert client.post(f"{S}/links", json={"document_ids": [space["a"]]}, headers=as_member(space["member"])).status_code == 422
    assert client.put("/api/settings/sharing.passcode_required", json={"value": False}, headers=as_member(space["boss"])).status_code == 200


def test_a_link_stops_working_when_withdrawn_expired_or_the_document_is_archived(client, space):
    link = _link(client, space, document_ids=[space["b"]])
    token = _token(link)
    assert client.get(f"/api/share/{token}").status_code == 200
    assert client.delete(f"{S}/links/{link['link_id']}", headers=as_member(space["colleague"])).status_code == 403     # not theirs, not a manager
    gone = client.delete(f"{S}/links/{link['link_id']}", headers=as_member(space["lead"]))                            # the matter's manager may
    assert gone.status_code == 200 and gone.json()["state"] == "withdrawn"
    assert client.get(f"/api/share/{token}").status_code == 404 and client.get(f"/api/share/{token}/documents/{space['b']}/view").status_code == 404
    assert client.delete(f"{S}/links/{link['link_id']}", headers=as_member(space["lead"])).status_code == 409

    aged = _link(client, space, document_ids=[space["b"]])
    with connect() as conn:
        conn.execute("UPDATE share_links SET expires_at = now() - interval '1 minute' WHERE link_id = %s", (aged["link_id"],))
        conn.commit()
    assert client.get(f"/api/share/{_token(aged)}").status_code == 404
    listed = {x["link_id"]: x["state"] for x in client.get(f"{S}/matters/{space['matter']}/links", headers=as_member(space["lead"])).json()["items"]}
    assert listed[link["link_id"]] == "withdrawn" and listed[aged["link_id"]] == "expired"

    spare = space["new_doc"](space["matter"], space["member"])
    live = _token(_link(client, space, document_ids=[spare]))
    assert client.post(f"/api/documents/{spare}/archive", json={"reason": "sent in error"}, headers=as_member(space["lead"])).status_code == 200
    assert client.get(f"/api/share/{live}").json()["documents"] == []
    assert client.get(f"/api/share/{live}/documents/{spare}/view").status_code == 404


def test_sharing_can_be_switched_off_for_the_firm(client, space):
    boss = as_member(space["boss"])
    assert client.put("/api/settings/sharing.enabled", json={"value": False}, headers=boss).status_code == 200
    try:
        assert client.post(f"{S}/links", json={"document_ids": [space["a"]]}, headers=as_member(space["member"])).status_code == 403
        assert client.post(f"{S}/upload-requests", json={"matter_id": space["matter"]}, headers=as_member(space["member"])).status_code == 403
    finally:
        assert client.put("/api/settings/sharing.enabled", json={"value": True}, headers=boss).status_code == 200


# ── asking for files ─────────────────────────────────────────────────────────

def test_files_sent_through_an_upload_request_land_in_the_matter(client, space):
    from app.documents.editing import wait_for_indexing

    mid = space["new_matter"]()
    assert client.post(f"{S}/upload-requests", json={"matter_id": mid}, headers=as_member(space["reader"])).status_code == 403
    assert client.post(f"{S}/upload-requests", json={"matter_id": mid, "max_files": 500}, headers=as_member(space["member"])).status_code == 422
    made = client.post(f"{S}/upload-requests", headers=as_member(space["member"]),
                       json={"matter_id": mid, "folder_path": "From client/../KYC", "max_files": 3, "recipient": "Priya Rao", "note": "Passport and address proof"})
    assert made.status_code == 201, made.text
    link = made.json()
    assert link["kind"] == "upload" and link["folder_path"] == "From client/KYC" and link["max_files"] == 3
    token = _token(link)
    seen = client.get(f"/api/share/{token}").json()
    assert seen["kind"] == "upload" and seen["files_left"] == 3 and seen["note"] == "Passport and address proof" and "documents" not in seen
    assert client.get(f"/api/share/{token}/documents/{space['a']}/view").status_code == 404        # an upload link shows no documents

    sent = client.post(f"/api/share/{token}/files", data={"sender": "Priya Rao"}, files=[
        ("files", ("passport.txt", io.BytesIO(f"passport {uuid.uuid4().hex}".encode()), "text/plain")),
        ("files", ("tool.exe", io.BytesIO(b"MZ\x90\x00binary"), "application/octet-stream")),
    ])
    wait_for_indexing()
    assert sent.status_code == 200, sent.text
    out = sent.json()
    assert out["received"] == ["passport.txt"] and [r["name"] for r in out["refused"]] == ["tool.exe"] and out["files_left"] == 2
    docs = client.get("/api/documents", params={"matter_id": mid}, headers=as_member(space["member"])).json()["items"]
    assert [(d["title"], d["author_name"], d["folder_path"]) for d in docs] == [("passport.txt", "Priya Rao", "From client/KYC")]

    too_many = client.post(f"/api/share/{token}/files", files=[("files", (f"f{i}.txt", io.BytesIO(f"file {i} {uuid.uuid4().hex}".encode()), "text/plain")) for i in range(3)])
    assert too_many.status_code == 409 and "2 more files" in too_many.text
    rest = client.post(f"/api/share/{token}/files", files=[("files", (f"g{i}.txt", io.BytesIO(f"file {i} {uuid.uuid4().hex}".encode()), "text/plain")) for i in range(2)])
    wait_for_indexing()
    assert rest.status_code == 200 and rest.json()["files_left"] == 0
    assert client.post(f"/api/share/{token}/files", files=[("files", ("late.txt", io.BytesIO(b"late"), "text/plain"))]).status_code == 409
    events = [e["action"] for e in client.get(f"{S}/links/{link['link_id']}/activity", headers=as_member(space["member"])).json()["items"]]
    assert events.count("upload") == 3
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM audit_events WHERE action = 'share.upload' AND matter_id = %s", (mid,)).fetchone()["n"] == 2
