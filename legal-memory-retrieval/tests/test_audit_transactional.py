"""Changes to a document or to who may see something commit with their audit row, or not at all (plan 38, phase 1).

Reads, searches and chat turns still record best-effort (``audit.record``); these use ``audit.record_in``.
"""
from __future__ import annotations

import pytest

from app import records
from app.audit import events
from app.db.connection import connect
from app.documents import create_version, editing
from tests.test_document_editor import _model, _save, doc, people  # noqa: F401  (fixtures)
from tests.test_version_purge import OPS, lead  # noqa: F401  (fixture)


@pytest.fixture
def audit_down(monkeypatch):
    """The audit table refuses every write (a full disk, a broken chain trigger)."""
    def refuse(*_a, **_k):
        raise RuntimeError("audit store unavailable")

    monkeypatch.setattr(events, "_insert", refuse)


def _version_count(doc_id: str) -> int:
    with connect() as conn:
        return conn.execute("SELECT count(*) AS n FROM document_versions WHERE document_id = %s", (doc_id,)).fetchone()["n"]


def test_no_version_is_made_when_its_audit_row_cannot_be_written(doc, people, audit_down):
    before = _version_count(doc)
    with pytest.raises(RuntimeError, match="audit store unavailable"):
        create_version(document_id=doc, body="A version nobody could audit.", author_name="Test")
    with pytest.raises(RuntimeError):
        with connect() as conn:
            editing.upload_version(conn, doc, people["editor"], "Memo.txt", b"An unaudited upload.", None, note="x")
    assert _version_count(doc) == before
    with connect() as conn:
        current = conn.execute("SELECT d.current_version_id, v.version_number FROM documents d "
                               "JOIN document_versions v ON v.version_id = d.current_version_id "
                               "WHERE d.document_id = %s", (doc,)).fetchone()
    assert current["version_number"] == before  # the document still points at its last audited version


def test_each_new_version_has_exactly_one_audit_row_naming_it(client, doc, people):
    base = _model(client, doc, people["editor"])["base_version_id"]
    saved = _save(client, doc, people["editor"], base, OPS, note="tighten delivery").json()
    with connect() as conn:
        rows = conn.execute("SELECT action, member_id, detail FROM audit_events WHERE object_id = %s "
                            "AND detail->>'version_id' = %s", (doc, saved["version_id"])).fetchall()
    assert len(rows) == 1
    assert rows[0]["action"] == "document.edit" and rows[0]["member_id"] == people["editor"]
    assert rows[0]["detail"]["version_number"] == saved["version_number"] and rows[0]["detail"]["origin"] == "editor"


def test_a_purge_that_cannot_be_audited_does_not_happen(client, doc, people, lead, monkeypatch):
    base = _model(client, doc, people["editor"])["base_version_id"]
    _save(client, doc, people["editor"], base, OPS, note="tighten delivery")
    monkeypatch.setattr(events, "_insert", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("audit store unavailable")))
    with pytest.raises(RuntimeError):
        with connect() as conn:
            editing.purge_version(conn, doc, lead, base, "client asked for removal")
    with connect() as conn:
        v = conn.execute("SELECT body, storage_uri, deleted_at FROM document_versions WHERE version_id = %s",
                         (base,)).fetchone()
    assert v["deleted_at"] is None and v["body"] and v["storage_uri"]


def test_a_legal_hold_that_cannot_be_audited_is_not_created(monkeypatch, audit_down):
    monkeypatch.setattr(records, "_manager", lambda conn, actor: None)
    name = "Hold that must not exist"
    with pytest.raises(RuntimeError):
        with connect() as conn:
            records.create_hold(conn, "MEM-00011", name, "a dispute is expected", [])
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM legal_holds WHERE name = %s", (name,)).fetchone()["n"] == 0
