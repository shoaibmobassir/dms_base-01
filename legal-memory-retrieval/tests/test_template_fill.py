"""Draft from a template (plan 38, phase 3): the template never changes, fills are edit cards, missing facts are
asked for and never invented."""
from __future__ import annotations

import io
import uuid

import pytest

from app.chat.tools.document_tools import DocEntry
from app.chat.tools.template_tools import draft_from_template, fill_paragraph, find_blanks
from app.db.connection import connect
from tests.conftest import Wall
from tests.test_document_editor import people  # noqa: F401  (fixture)

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PARAS = [
    "ENGAGEMENT LETTER",
    "Dear [Client Name],",
    "This letter takes effect on {{ Effective Date }} and confirms that we act for [Client Name].",
    "Our fees are capped at ____ for the first phase [1].",
    "Signed: ____",
]


def _docx() -> bytes:
    from docx import Document

    d = Document()
    for p in PARAS:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _drop(conn, doc_id: str) -> None:
    for table in ("document_events", "document_drafts", "document_locks", "chunks", "document_blocks", "version_diffs"):
        conn.execute(f"DELETE FROM {table} WHERE document_id = %s", (doc_id,))
    conn.execute("UPDATE documents SET current_version_id = NULL WHERE document_id = %s", (doc_id,))
    conn.execute("DELETE FROM document_versions WHERE document_id = %s", (doc_id,))
    conn.execute("DELETE FROM documents WHERE document_id = %s", (doc_id,))


@pytest.fixture
def template(people):  # noqa: F811
    from app.documents import create_version
    from app.storage.blobs import store_file

    doc_id = f"DOC-{uuid.uuid4().hex[:10].upper()}"
    stored = store_file("Engagement letter template.docx", _docx(), DOCX)
    with connect() as conn:
        conn.execute("""INSERT INTO documents (document_id, matter_id, client_id, title, document_type, body, mime_type,
                                              source_uri)
                        VALUES (%s, %s, %s, 'Engagement letter template', 'Letter', '', %s, %s)""",
                     (doc_id, people["matter_id"], people["client_id"], DOCX, stored.storage_uri))
        conn.commit()
    create_version(document_id=doc_id, body="\n".join(PARAS), author_name="Test", source="upload",
                   version_status="draft", storage_uri=stored.storage_uri, file_sha256=stored.sha256)
    made: list[str] = []
    yield {"id": doc_id, "made": made, "matter": people["matter_id"], "editor": people["editor"]}
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    with connect() as conn:
        for d in [*made, doc_id]:
            _drop(conn, d)
        conn.commit()


def _run(template, facts: dict, member: str | None = None, ref: str | None = None):
    index = {"doc-0": DocEntry("doc-0", template["id"], "Engagement letter template")}
    with connect() as conn:
        result, events = draft_from_template(
            {"template": ref or "doc-0", "title": "Engagement letter - Acme", "facts": facts},
            index, conn, member or template["editor"], {"matter_id": template["matter"]})
    if result.get("document_id"):
        template["made"].append(result["document_id"])
    return result, events


def test_blanks_are_found_once_each_and_numbers_are_not_blanks():
    blanks = find_blanks(PARAS)
    assert [b["key"] for b in blanks] == ["client name", "effective date", "blank-1", "blank-2"]
    counter = [0]
    values = {"client name": "Acme", "blank-1": "INR 5,00,000", "blank-2": "Partner"}
    assert fill_paragraph(PARAS[3], values, counter) == "Our fees are capped at INR 5,00,000 for the first phase [1]."
    assert fill_paragraph(PARAS[4], values, counter) == "Signed: Partner"


def test_missing_facts_are_asked_for_and_nothing_is_copied(template):
    with connect() as conn:
        before = conn.execute("SELECT count(*) AS n FROM documents WHERE matter_id = %s", (template["matter"],)).fetchone()["n"]
    result, events = _run(template, {"Client Name": "Acme Technologies Private Limited"})
    assert result["status"] == "needs_facts" and events == []
    assert [m["key"] for m in result["missing"]] == ["effective date", "blank-1", "blank-2"]
    assert "capped at" in result["missing"][1]["context"]
    with connect() as conn:
        after = conn.execute("SELECT count(*) AS n FROM documents WHERE matter_id = %s", (template["matter"],)).fetchone()["n"]
    assert after == before


def test_every_fact_given_files_a_copy_with_each_fill_as_an_edit_card(template):
    with connect() as conn:
        tpl_before = dict(conn.execute("""SELECT d.current_version_id, v.file_sha256 FROM documents d
                                          JOIN document_versions v ON v.version_id = d.current_version_id
                                          WHERE d.document_id = %s""", (template["id"],)).fetchone())
    facts = {"Client Name": "Acme Technologies Private Limited", "effective date": "1 December 2026",
             "blank-1": "INR 5,00,000", "blank-2": "Helena Voss"}
    result, events = _run(template, facts)
    assert result["proposed"] == 4 and result["doc_id"] == "doc-1"
    created, proposals = events
    assert created["type"] == "doc_created" and created["copied_from"] == template["id"]
    assert proposals["type"] == "edit_proposals" and proposals["document_id"] == result["document_id"]
    after = {e["original"]: e["proposed"] for e in proposals["edits"]}
    assert after[PARAS[2]] == ("This letter takes effect on 1 December 2026 and confirms that we act for "
                               "Acme Technologies Private Limited.")
    assert after[PARAS[3]] == "Our fees are capped at INR 5,00,000 for the first phase [1]."
    with connect() as conn:
        copy = conn.execute("""SELECT d.matter_id, d.title, v.copied_from_document_id FROM documents d
                               JOIN document_versions v ON v.version_id = d.current_version_id
                               WHERE d.document_id = %s""", (result["document_id"],)).fetchone()
        tpl_after = dict(conn.execute("""SELECT d.current_version_id, v.file_sha256 FROM documents d
                                         JOIN document_versions v ON v.version_id = d.current_version_id
                                         WHERE d.document_id = %s""", (template["id"],)).fetchone())
    assert copy["matter_id"] == template["matter"] and copy["title"] == "Engagement letter - Acme"
    assert copy["copied_from_document_id"] == template["id"]
    assert tpl_after == tpl_before, "the template is never changed"


def test_a_template_the_member_cannot_open_is_not_copied(template, walls: list[Wall]):
    w = next(w for w in walls if w.document_id)
    result, events = _run(template, {"x": "y"}, member=w.outsider, ref=w.document_id)
    assert "error" in result and events == []
    assert w.title not in str(result)



def test_a_precedent_without_blanks_asks_for_instructions_with_its_text(template, monkeypatch):
    import app.editing.document as editable

    class Precedent:
        paragraphs = ["BOARD RESOLUTION", "Approved the transfer of 1,240,000 shares to Northbridge."]
        source = "docx"

    monkeypatch.setattr(editable, "load_editable", lambda conn, doc_id, member: Precedent())
    result, events = _run(template, {})
    assert result["status"] == "needs_instructions" and events == []
    assert "Northbridge" in result["template_text"]
