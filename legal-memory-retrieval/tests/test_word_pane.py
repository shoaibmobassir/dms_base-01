"""The Word pane signs in with a one-time ticket, holds a session that reaches only its own routes and the Assistant,
and knows which DMS document an open file is (plan 38, phase 6.1)."""
from __future__ import annotations

import io

import pytest
from docx import Document
from fastapi.testclient import TestClient

from app.api.main import app
from app.config import settings
from app.db.connection import connect
from app.documents import docx_identity, editing
from tests.conftest import as_member
from tests.test_workspaces import _ok, _project, cast, made  # noqa: F401  (fixtures)

MEMBER = "MEM-00001"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _docx(text: str) -> bytes:
    d = Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture
def pane(seeded, client, monkeypatch):
    """A fresh client with no cookies or default identity, as the task pane would be, holding a ticket."""
    ticket = _ok(client.post("/api/word/handoff/ticket", headers=as_member(MEMBER)))["ticket"]
    monkeypatch.setattr(settings, "auth_enabled", True)
    return TestClient(app), ticket


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_the_ticket_is_for_the_caller_whatever_the_body_says(client, seeded):
    ticket = _ok(client.post("/api/word/handoff/ticket", json={"member_id": "MEM-00002"}, headers=as_member(MEMBER)))["ticket"]
    with connect() as conn:
        row = conn.execute("SELECT member_id FROM auth_handoff_tickets WHERE ticket_hash = encode(sha256(%s::bytea), 'hex')",
                           (ticket,)).fetchone()
    assert row["member_id"] == MEMBER


def test_the_pane_session_reaches_the_pane_and_the_assistant_only(pane):
    web, ticket = pane
    ex = web.post("/api/word/handoff/exchange", json={"ticket": ticket})
    assert ex.status_code == 200 and ex.json()["member_id"] == MEMBER
    token = ex.json()["token"]
    assert web.get("/api/word/me", headers=_bearer(token)).json()["member_id"] == MEMBER
    assert web.get("/api/chat/sessions", headers=_bearer(token)).status_code == 200
    for elsewhere in ("/api/matters", "/api/people/me", "/api/keys"):
        assert web.get(elsewhere, headers=_bearer(token)).status_code == 403, elsewhere
    # Nor can it ask for further tickets (it could otherwise keep itself alive).
    assert web.post("/api/word/handoff/ticket", headers=_bearer(token)).status_code == 403
    # Signing out ends it at once.
    assert web.post("/api/word/logout", headers=_bearer(token)).status_code == 204
    assert web.get("/api/word/me", headers=_bearer(token)).status_code == 401


def test_a_ticket_works_once_and_not_after_it_expires(pane, client):
    web, ticket = pane
    assert web.post("/api/word/handoff/exchange", json={"ticket": ticket}).status_code == 200
    assert web.post("/api/word/handoff/exchange", json={"ticket": ticket}).status_code == 401
    settings.auth_enabled = False
    late = _ok(client.post("/api/word/handoff/ticket", headers=as_member(MEMBER)))["ticket"]
    settings.auth_enabled = True
    with connect() as conn:
        conn.execute("UPDATE auth_handoff_tickets SET expires_at = now() - interval '1 second' "
                     "WHERE ticket_hash = encode(sha256(%s::bytea), 'hex')", (late,))
        conn.commit()
    assert web.post("/api/word/handoff/exchange", json={"ticket": late}).status_code == 401


def test_an_invented_token_or_a_member_header_is_not_an_identity(pane):
    web, _ = pane
    assert web.get("/api/word/me", headers=_bearer("pane-made-up-token")).status_code == 401
    assert web.get("/api/word/me", headers={"X-Member-Id": MEMBER}).status_code == 401


def test_identity_properties_round_trip_and_leave_the_body_alone():
    data = _docx("E2E-TMP The term is two years.")
    stamped = docx_identity.stamp(data, "DOC-123", "VER-9")
    assert docx_identity.identity(stamped) == ("DOC-123", "VER-9")
    again = docx_identity.stamp(stamped, "DOC-123", "VER-10")  # ours replaced, not duplicated
    assert docx_identity.identity(again) == ("DOC-123", "VER-10") and len(docx_identity.read(again)) == 2
    assert Document(io.BytesIO(again)).paragraphs[0].text == "E2E-TMP The term is two years."
    assert docx_identity.identity(b"not a zip") == (None, None)


def test_a_copy_for_word_says_which_document_it_is_and_the_pane_learns_a_newer_version(client, cast, made):
    who = cast["outsider"]
    pid = _project(client, who, made)["project_id"]
    b = _ok(client.post("/api/uploads/batches", data={"container_kind": "project", "container_id": pid},
                        files=[("files", ("E2E-TMP nda.docx", _docx("E2E-TMP Mutual NDA."), DOCX))], headers=as_member(who)))
    made["batches"].append(b["batch_id"])
    doc = _ok(client.post(f"/api/uploads/batches/{b['batch_id']}/run", headers=as_member(who)))["batch"]["files"][0]["document_id"]
    plain = client.get(f"/api/documents/{doc}/download", headers=as_member(who)).content
    assert docx_identity.identity(plain) == (None, None)  # an ordinary download is unchanged
    copy = client.get(f"/api/documents/{doc}/download?for_word=true", headers=as_member(who)).content
    doc_id, ver = docx_identity.identity(copy)
    assert doc_id == doc and ver
    seen = _ok(client.post("/api/word/identify", json={"document_id": doc_id, "version_id": ver}, headers=as_member(who)))
    assert seen["newer_saved"] is False and seen["can_save"] is True and seen["file_version"]["version_id"] == ver
    with connect() as conn:
        editing.upload_version(conn, doc, who, "E2E-TMP nda.docx", _docx("E2E-TMP Mutual NDA, revised."), None, note="revised")
    editing.wait_for_indexing()
    later = _ok(client.post("/api/word/identify", json={"document_id": doc_id, "version_id": ver}, headers=as_member(who)))
    assert later["newer_saved"] is True and later["current_version"]["version_number"] == 2
    assert client.post("/api/word/identify", json={"document_id": doc_id}, headers=as_member(cast["stranger"])).status_code == 404
