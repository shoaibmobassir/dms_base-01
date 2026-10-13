"""Plan 23: a large file is uploaded in parts and an interrupted upload carries on from where it stopped.

Through the HTTP API against the real database and object store. Everything created is removed.
"""
from __future__ import annotations

import hashlib
import uuid

import pytest

from app import access
from app.db.connection import connect
from app.ingest import upload_sessions
from tests.conftest import as_member

CLIENT = "CLI-00901"  # Acme Technologies (active)
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")
PART = 1024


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
    if not partners or len(earners) < 2:
        pytest.skip("needs a partner and two fee earners")
    r = client.post("/api/matters", headers=as_member(partners[0]), json={
        "title": f"Upload parts test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": "team",
        "lead_member_id": partners[0], "team": [{"member_id": earners[0], "role": "Associate"}]})
    assert r.status_code == 201, r.text
    mid = r.json()["matter_id"]
    wait_for_indexing()
    yield {"lead": partners[0], "member": earners[0], "outsider": earners[1], "matter": mid}
    wait_for_indexing()
    with connect() as conn:
        for row in conn.execute("SELECT session_id FROM upload_sessions WHERE container_id = %s", (mid,)).fetchall():
            upload_sessions._drop_parts(conn, upload_sessions.get_object_store(), row["session_id"])
        conn.execute("DELETE FROM upload_sessions WHERE container_id = %s", (mid,))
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
        conn.commit()


@pytest.fixture(autouse=True)
def small_parts(monkeypatch):
    monkeypatch.setattr(upload_sessions, "PART_SIZE", PART)


def _text(n: int = 2500) -> bytes:
    line = f"Witness statement {uuid.uuid4().hex}. The vessel berthed at dawn and the cargo was discharged by noon.\n".encode()
    return (line * (n // len(line) + 1))[:n]


def _start(client, who, space, name, data, **extra):
    return client.post("/api/uploads/sessions", headers=as_member(who), json={
        "matter_id": space["matter"], "relative_path": name, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), **extra})


def _part(client, who, sid, n, data, **headers):
    return client.put(f"/api/uploads/sessions/{sid}/parts/{n}", content=data[n * PART:(n + 1) * PART],
                      headers={**as_member(who), "Content-Type": "application/octet-stream", **headers})


def test_a_file_sent_in_parts_carries_on_after_an_interruption_and_is_filed(client, space):
    from app.documents.editing import wait_for_indexing

    me, data = space["member"], _text()
    started = _start(client, me, space, "Statements/witness statement.txt", data, folder_prefix="Evidence")
    assert started.status_code == 201, started.text
    s = started.json()
    assert (s["parts"], s["part_size"], s["missing"], s["resumed"]) == (3, PART, [0, 1, 2], False)
    sid = s["session_id"]
    assert _part(client, me, sid, 0, data).json()["missing"] == [1, 2]
    assert _part(client, me, sid, 2, data).json()["missing"] == [1]
    # A part of the wrong length, a part that does not match its hash and a part that does not exist are refused.
    assert client.put(f"/api/uploads/sessions/{sid}/parts/1", content=data[PART:PART + 10], headers=as_member(me)).status_code == 422
    assert _part(client, me, sid, 1, data, **{"X-Part-Sha256": "0" * 64}).status_code == 422
    assert client.put(f"/api/uploads/sessions/{sid}/parts/3", content=b"x", headers=as_member(me)).status_code == 422
    # Not finished yet.
    early = client.post(f"/api/uploads/sessions/{sid}/complete", headers=as_member(me))
    assert early.status_code == 409 and "1 of 3 parts" in early.text
    # Nobody else can see or add to it.
    assert client.get(f"/api/uploads/sessions/{sid}", headers=as_member(space["lead"])).status_code == 404
    assert _part(client, space["lead"], sid, 1, data).status_code == 404

    # The connection drops. Starting the same file again finds the upload and says what is still missing.
    again = _start(client, me, space, "Statements/witness statement.txt", data, folder_prefix="Evidence")
    assert again.status_code == 201 and again.json()["session_id"] == sid and again.json()["resumed"] and again.json()["missing"] == [1]
    assert client.get(f"/api/uploads/sessions/{sid}", headers=as_member(me)).json()["received"] == [0, 2]
    assert _part(client, me, sid, 1, data, **{"X-Part-Sha256": hashlib.sha256(data[PART:2 * PART]).hexdigest()}).json()["missing"] == []
    assert _part(client, me, sid, 1, data).status_code == 200            # sent twice: harmless

    done = client.post(f"/api/uploads/sessions/{sid}/complete", headers=as_member(me))
    assert done.status_code == 200, done.text
    batch = done.json()
    assert [f["relative_path"] for f in batch["files"]] == ["Statements/witness statement.txt"]
    assert client.post(f"/api/uploads/batches/{batch['batch_id']}/run", headers=as_member(me)).status_code == 200
    wait_for_indexing()
    with connect() as conn:
        row = conn.execute("SELECT status, document_id FROM upload_batch_files WHERE batch_id = %s", (batch["batch_id"],)).fetchone()
        doc = conn.execute("SELECT body, folder_path, content_sha256 FROM documents WHERE document_id = %s", (row["document_id"],)).fetchone()
        parts_left = conn.execute("SELECT count(*) AS n FROM upload_session_parts WHERE session_id = %s", (sid,)).fetchone()["n"]
    assert row["status"] == "indexed" and doc["folder_path"] == "Evidence/Statements"
    assert doc["content_sha256"] == hashlib.sha256(data).hexdigest() and data.decode().splitlines()[0] in doc["body"]
    assert parts_left == 0 and not upload_sessions.get_object_store().exists(upload_sessions._key(sid, 0))
    # Finished is finished.
    assert client.get(f"/api/uploads/sessions/{sid}", headers=as_member(me)).json()["status"] == "completed"
    assert client.post(f"/api/uploads/sessions/{sid}/complete", headers=as_member(me)).status_code == 409
    assert _part(client, me, sid, 0, data).status_code == 409


def test_what_cannot_be_uploaded_is_refused_before_or_when_it_is_put_together(client, space):
    me = space["member"]
    data = _text(1500)
    # Refused before a byte is sent: a type that is not accepted, an empty file, a file past the limit, no access.
    assert _start(client, me, space, "setup.exe", data).status_code == 400
    assert client.post("/api/uploads/sessions", headers=as_member(me), json={"matter_id": space["matter"], "relative_path": "a.txt", "size_bytes": 0}).status_code == 422
    huge = client.post("/api/uploads/sessions", headers=as_member(me), json={"matter_id": space["matter"], "relative_path": "scan.pdf", "size_bytes": 10 ** 12})
    assert huge.status_code == 413 and "MB limit" in huge.text
    assert _start(client, me, space, "../escape.txt", data).status_code == 422
    assert _start(client, space["outsider"], space, "a.txt", data).status_code in (403, 404)

    # The whole file is not what the sender said it was: refused, and the upload can be put right.
    wrong = client.post("/api/uploads/sessions", headers=as_member(me), json={
        "matter_id": space["matter"], "relative_path": "note.txt", "size_bytes": len(data), "sha256": hashlib.sha256(b"something else").hexdigest()})
    sid = wrong.json()["session_id"]
    for n in range(2):
        assert _part(client, me, sid, n, data).status_code == 200
    bad = client.post(f"/api/uploads/sessions/{sid}/complete", headers=as_member(me))
    assert bad.status_code == 409 and "hash differs" in bad.text
    assert client.get(f"/api/uploads/sessions/{sid}", headers=as_member(me)).json()["status"] == "open"
    assert client.delete(f"/api/uploads/sessions/{sid}", headers=as_member(me)).status_code == 204
    assert client.get(f"/api/uploads/sessions/{sid}", headers=as_member(me)).json()["status"] == "aborted"
    assert not upload_sessions.get_object_store().exists(upload_sessions._key(sid, 0))

    # Text dressed up as a PDF passes the name check and fails the content check when put together; the upload is closed.
    fake = _start(client, me, space, "order.pdf", data)
    sid = fake.json()["session_id"]
    for n in range(2):
        assert _part(client, me, sid, n, data).status_code == 200
    refused = client.post(f"/api/uploads/sessions/{sid}/complete", headers=as_member(me))
    assert refused.status_code == 400 and "does not match" in refused.text
    assert client.get(f"/api/uploads/sessions/{sid}", headers=as_member(me)).json()["status"] == "aborted"


def test_an_upload_left_too_long_is_cleared(client, space):
    me, data = space["member"], _text(1500)
    sid = _start(client, me, space, "left.txt", data).json()["session_id"]
    assert _part(client, me, sid, 0, data).status_code == 200
    with connect() as conn:
        conn.execute("UPDATE upload_sessions SET expires_at = now() - interval '1 minute' WHERE session_id = %s", (sid,))
        conn.commit()
    assert _part(client, me, sid, 1, data).status_code == 410
    # The next upload anyone starts clears it away, parts and all.
    other = _start(client, me, space, "next.txt", _text(1200))
    assert other.status_code == 201 and other.json()["session_id"] != sid
    assert client.get(f"/api/uploads/sessions/{sid}", headers=as_member(me)).json()["status"] == "aborted"
    assert not upload_sessions.get_object_store().exists(upload_sessions._key(sid, 0))
    assert client.delete(f"/api/uploads/sessions/{other.json()['session_id']}", headers=as_member(me)).status_code == 204
