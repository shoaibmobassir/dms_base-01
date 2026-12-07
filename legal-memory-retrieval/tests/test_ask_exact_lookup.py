"""Exact file navigation and citation checks against authorized source records."""
from app.api.routers.search import search
from app.db.connection import connect
from app.documents.exact_search import find_exact_documents, split_named_file
from app.grounding.compose import split
from app.km import answer
from app.km.ask_answers import _documents_still_visible
from tests.conftest import as_member


def test_exact_title_returns_record_without_writer_and_agrees_with_palette(seeded, monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError("Exact navigation should not call the writer")

    monkeypatch.setattr(answer, "_llm", unexpected)
    member = "MEM-00001"
    with connect() as conn:
        doc = conn.execute("""
            SELECT d.document_id, d.title, d.doc_number, d.matter_id
            FROM documents d JOIN permissions p USING (matter_id)
            WHERE d.home_kind = 'matter' AND d.archived_at IS NULL
              AND NOT p.restricted AND NOT %(member)s = ANY(p.denied_members) AND d.visible_to IS NULL
              AND d.title IS NOT NULL
            ORDER BY d.document_id LIMIT 1
        """, {"member": member}).fetchone()
        assert doc
        wanted = doc["document_id"]
        result = answer.ask_the_firm(conn, f'Find the document called "{doc["title"]}"', member)
        assert result["reason"] == "exact_document"
        assert wanted in {d["document_id"] for d in result["panel"]["documents"]}
        assert result["citations"] == []
        assert wanted in {d["document_id"] for d in find_exact_documents(conn, doc["title"].swapcase(), member)}
        assert not find_exact_documents(conn, f'What does "{doc["title"]}" say?', member)
        assert [d["document_id"] for d in find_exact_documents(conn, f'Doc #{doc["doc_number"]}', member)] == [wanted]
        assert not find_exact_documents(conn, f'Doc #{doc["doc_number"]}.2', member)
        assert not find_exact_documents(conn, doc["title"], member, matter_ids=["unrelated"])
    assert wanted in {r["id"] for r in search(doc["title"], kind="document", member_id=member, limit=20)["results"]}


def test_filename_plus_question_reads_that_file(seeded, monkeypatch):
    """Pasting a filename and then asking about it is that file, not a matter search."""
    def unexpected(*args, **kwargs):
        raise AssertionError("A named file is read from its text, not written by the model")

    monkeypatch.setattr(answer, "_llm", unexpected)
    member = "MEM-00001"
    with connect() as conn:
        doc = conn.execute("""
            SELECT title FROM (
                SELECT d.title
                FROM documents d JOIN permissions p USING (matter_id)
                WHERE d.home_kind = 'matter' AND d.archived_at IS NULL
                  AND d.title ~* '\\.(docx|xlsx|pdf)$'
                  AND NOT p.restricted AND NOT %(member)s = ANY(p.denied_members) AND d.visible_to IS NULL
                GROUP BY d.title
                HAVING count(*) = 1
            ) unique_titles
            ORDER BY title LIMIT 1
        """, {"member": member}).fetchone()
        assert doc
        question = f"{doc['title']}\n\nexplain the details of this sheet"
        assert split_named_file(question)[0] == doc["title"]
        result = answer.ask_the_firm(conn, question, member)
        assert result["reason"] == "named_file"
        assert result["abstained"] is False
        assert doc["title"] in result["answer"]
        assert result["reason"] != "no_matching_matter"


def test_lookup_and_saved_document_reference_respect_matter_wall(walls):
    wall = walls[0]
    with connect() as conn:
        row = conn.execute("SELECT doc_number FROM documents WHERE document_id = %s", (wall.document_id,)).fetchone()
        payload = {"panel": {"documents": [{"document_id": wall.document_id}]}}
        assert not find_exact_documents(conn, f'#{row["doc_number"]}', wall.outsider)
        assert not _documents_still_visible(conn, wall.outsider, payload)


def test_saved_document_reference_respects_document_specific_revocation(seeded):
    member = "MEM-00001"
    with connect() as conn, conn.transaction(force_rollback=True):
        doc = conn.execute("""
            SELECT d.document_id FROM documents d JOIN permissions p USING (matter_id)
            WHERE d.home_kind = 'matter' AND d.archived_at IS NULL AND d.visible_to IS NULL
              AND NOT p.restricted AND NOT %(member)s = ANY (p.denied_members)
            ORDER BY d.document_id LIMIT 1
        """, {"member": member}).fetchone()
        assert doc
        payload = {"panel": {"documents": [doc]}}
        assert _documents_still_visible(conn, member, payload)
        conn.execute("UPDATE documents SET visible_to = '{}' WHERE document_id = %s", (doc["document_id"],))
        assert not _documents_still_visible(conn, member, payload)


def test_saved_exact_result_disappears_when_document_access_is_revoked(client, seeded):
    member = "MEM-00001"
    headers = as_member(member)
    with connect() as conn:
        doc = conn.execute("""
            SELECT d.document_id, d.doc_number, d.matter_id
            FROM documents d JOIN permissions p USING (matter_id)
            WHERE d.home_kind = 'matter' AND d.archived_at IS NULL AND d.visible_to IS NULL
              AND d.doc_number IS NOT NULL AND NOT p.restricted AND NOT %(member)s = ANY(p.denied_members)
            ORDER BY d.document_id LIMIT 1
        """, {"member": member}).fetchone()
    assert doc
    res = client.post("/api/answers", json={"query": f"Open the document #{doc['doc_number']}", "refresh": True},
                      headers=headers)
    assert res.status_code == 200
    assert res.json()["reason"] == "exact_document"
    path = f"/api/answers/saved/{res.json()['saved_id']}"
    assert client.get(path, headers=headers).status_code == 200
    try:
        with connect() as conn:
            conn.execute("UPDATE documents SET visible_to = '{}' WHERE document_id = %s", (doc["document_id"],))
            conn.commit()
        assert client.get(f"/api/matters/{doc['matter_id']}", headers=headers).status_code == 200
        assert client.get(f"/api/documents/{doc['document_id']}", headers=headers).status_code == 404
        assert client.get(path, headers=headers).status_code == 404
    finally:
        with connect() as conn:
            conn.execute("UPDATE documents SET visible_to = NULL WHERE document_id = %s", (doc["document_id"],))
            conn.commit()


def test_imported_evidence_id_survives_grounding_without_authorizing_other_ids():
    doc = "DOC-ASTER-00183-INDEMNITY_CAP_PCT-FINAL"
    unknown = "DOC-ABC-999"
    text = f"The cap is 4% ({doc}; {unknown})."
    validation = answer._validate({"answer": text}, {doc, "DOC-ABC"})
    assert validation["citations"] == [doc]
    assert validation["invented"] == [unknown]
    assert split(text, "evidence")[0].refs == [doc, unknown]
    assert answer.shown_citations({"answer": f"See {doc}."}) == [doc]
    assert answer.shown_citations({"answer": "See DOC-843EA0F585."}) == ["DOC-843EA0F585"]
