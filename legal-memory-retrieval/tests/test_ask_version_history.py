"""Exercise version-aware Ask through the real database and both answer endpoints."""

import json
import uuid

import pytest

from app.db.connection import connect
from app.documents import create_version
from app.km.answer import ask_the_firm
from app.km.version_history import parse
from tests.conftest import as_member


@pytest.fixture
def versions(seeded):
    suffix = uuid.uuid4().hex[:10].upper()
    doc_id = f"DOC-{suffix}"
    title = f"Harbour Supply Agreement {suffix}"
    with connect() as conn:
        matter = conn.execute(
            """SELECT m.matter_id, m.matter_code, m.client_id FROM matters m
               JOIN permissions p USING (matter_id)
               WHERE NOT p.restricted AND cardinality(p.denied_members) = 0
               ORDER BY m.matter_id LIMIT 1"""
        ).fetchone()
        if not matter:
            pytest.skip("No unrestricted matter in the test firm")
        conn.execute(
            """INSERT INTO documents
                (document_id, matter_id, matter_code, client_id, title, document_type, status, body)
               VALUES (%s, %s, %s, %s, %s, 'Contract', 'Draft', '')""",
            (doc_id, matter["matter_id"], matter["matter_code"], matter["client_id"], title),
        )
        conn.commit()
    try:
        first = create_version(doc_id, "Notice is 30 days.\nThe administrator is Mira Sethi.", author_name="Mira Sethi")
        second = create_version(doc_id, "Notice is 45 days.\nThe administrator is Mira Sethi.", source="upload")
        third = create_version(doc_id, "Notice is 60 days.\nThe administrator is Leo Klein.")
        with connect() as conn:
            for row, stamp in ((first, "2025-12-01T09:00:00Z"), (second, "2026-01-15T23:59:59Z"),
                               (third, "2026-01-20T00:00:00Z")):
                conn.execute("UPDATE document_versions SET created_at = %s WHERE version_id = %s",
                             (stamp, row["version_id"]))
            conn.commit()
        yield doc_id, title, (first, second, third)
    finally:
        with connect() as conn:
            for table in ("ask_answers", "ask_history"):
                conn.execute(f"DELETE FROM {table} WHERE query LIKE %s OR query LIKE %s",
                             (f"%{doc_id}%", f"%{title}%"))
            conn.execute("DELETE FROM documents WHERE document_id = %s", (doc_id,))
            conn.commit()


@pytest.mark.parametrize("question", [
    "Who approved version control for the matter?",
    "Compare DOC-ABC1234567 with the filed copy",
    "Which filing was issued first?",
    "What did the current agreement say about notice?",
    "Is DOC-ABC1234567 on file?",
])
def test_ordinary_ask_questions_keep_their_original_route(question):
    assert parse(question) is None


def test_history_reads_saved_version_and_pins_each_citation(client, versions):
    doc, title, (first, second, third) = versions
    response = client.post("/api/answers", json={"query": f'What did version 1 of "{title}" say about notice?'})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["provider"] == "version_records", result
    assert "30 days" in result["answer"] and "60 days" not in result["answer"]
    assert [(c["version_id"], c["quote"]) for c in result["span_citations"]] == [
        (first["version_id"], "Notice is 30 days."),
    ]
    preview = client.get(f"/api/documents/{doc}/text", params={"version_id": first["version_id"]})
    assert preview.status_code == 200
    assert "30 days" in preview.json()["text"] and "60 days" not in preview.json()["text"]
    compare = client.post("/api/answers/stream", json={"query": f"Compare {doc} versions 1 and 2"}).text
    events = [json.loads(line[6:]) for line in compare.splitlines() if line.startswith("data: {")]
    assert [e["type"] for e in events] == ["evidence", "final"]
    result = events[-1]["result"]
    assert "30 days" in result["answer"] and "45 days" in result["answer"]
    assert "60 days" not in result["answer"] and "Mira Sethi" not in result["answer"]
    assert {c["version_id"] for c in result["span_citations"]} == {first["version_id"], second["version_id"]}
    added = client.post("/api/answers", json={"query": f"What changed in {doc} from v2 to v3?"}).json()
    assert {c["version_id"] for c in added["span_citations"]} == {second["version_id"], third["version_id"]}

    follow = client.post("/api/answers", json={
        "query": "What did v2.0 say about notice?", "follow_up_of": result["saved_id"],
    }).json()
    assert {c["version_id"] for c in follow["span_citations"]} == {second["version_id"]}
    assert "45 days" in follow["answer"] and "30 days" not in follow["answer"]


@pytest.mark.parametrize(("question", "number"), [
    ("Which version of {doc} was on file as of 2026-01-15?", 2),
    ("Which version of {doc} was on file on 15 January 2026?", 2),
    ("Which version of {doc} was on file on January 20, 2026?", 3),
    ("Which version of {doc} was on file by 2025-11-30?", None),
    ("Which version of {doc} was on file by 2026-02-30?", None),
    ("What notice term was in force in {doc} as of 2026-01-15?", None),
    ("What does {doc} version 99 say about notice?", None),
    ("What does {doc} v1 say about arbitration?", None),
])
def test_snapshot_boundary_and_missing_evidence(versions, question, number):
    doc = versions[0]
    with connect() as conn:
        result = ask_the_firm(conn, question.format(doc=doc), "MEM-00011", use_llm=False)
    assert result["provider"] == "version_records"
    assert result["abstained"] == (number is None)
    assert {c["version_number"] for c in result.get("span_citations", [])} == ({number} if number else set())


def test_new_version_refreshes_history_and_old_answer_keeps_its_own_citation(client, versions):
    doc, _, (original, _, old) = versions
    query = {"query": f"Show the version history of {doc}"}
    first = client.post("/api/answers", json=query).json()
    assert [c["version_number"] for c in first["span_citations"]] == [1, 2, 3]
    assert "Mira Sethi" in first["answer"]
    pinned = client.post("/api/answers", json={"query": f"What notice did {doc} v1 say?"}).json()
    new = create_version(doc, "Notice is 30 days.\nThe administrator is Mira Sethi.", source="restore")
    with connect() as conn:
        conn.execute(
            """UPDATE document_versions SET restored_from_version_id =
               (SELECT version_id FROM document_versions WHERE document_id = %s AND version_number = 1)
               WHERE version_id = %s""", (doc, new["version_id"]),
        )
        conn.commit()
    second = client.post("/api/answers", json=query).json()
    assert "restored from version 1" in second["answer"]
    assert second["span_citations"][-1]["version_id"] == new["version_id"]
    saved = client.get(f"/api/answers/saved/{pinned['saved_id']}").json()
    assert saved["span_citations"][0]["version_id"] == original["version_id"]
    current_change = client.post("/api/answers", json={"query": f"What changed in {doc}?"}).json()
    assert {c["version_id"] for c in current_change["span_citations"]} == {old["version_id"], new["version_id"]}


def test_saved_historical_excerpt_unavailable_after_purge(client, versions):
    doc, _, (_, old, _) = versions
    question = {"query": f"What does {doc} v2 say about notice?"}
    original = client.post("/api/answers", json=question).json()
    saved_id = original["saved_id"]
    before = client.get(f"/api/answers/saved/{saved_id}")
    assert before.status_code == 200
    assert before.json()["span_citations"][0]["version_id"] == old["version_id"]
    with connect() as conn:
        # Leave blocks in place to prove the Ask guard checks the version row before opening its text.
        conn.execute("UPDATE document_versions SET deleted_at = now(), body = '' WHERE version_id = %s",
                     (old["version_id"],))
        conn.commit()
    assert client.get(f"/api/answers/saved/{saved_id}").status_code == 404
    after = client.post("/api/answers", json={"query": f"What notice was on file in {doc} as of 2026-01-16?"}).json()
    assert after["abstained"]
    assert "30 days" not in after["answer"] and "45 days" not in after["answer"]


def test_document_privacy_is_checked_again_on_saved_answer(client, versions):
    doc = versions[0]
    query = {"query": f"What does {doc} v1 say about notice?"}
    headers = as_member("MEM-00001")
    original = client.post("/api/answers", json=query, headers=headers).json()
    assert original["span_citations"]
    with connect() as conn:
        conn.execute("UPDATE documents SET visible_to = ARRAY['MEM-00011'] WHERE document_id = %s", (doc,))
        conn.commit()
    assert client.get(f"/api/answers/saved/{original['saved_id']}", headers=headers).status_code == 404
    assert client.post("/api/answers", json=query, headers=headers).json()["abstained"]


def test_historical_read_under_request_role_and_scope_mismatch(versions):
    doc = versions[0]
    with connect() as conn:
        # The disposable test DB's owner can switch to the production request role.
        if not conn.execute("SELECT pg_has_role(current_user, 'precentis_app', 'MEMBER') AS allowed").fetchone()["allowed"]:
            pytest.skip("DB test login cannot exercise the request role")
        conn.execute("SET LOCAL ROLE precentis_app")
        result = ask_the_firm(conn, f"What does {doc} v1 say about notice?", "MEM-00011", use_llm=False)
        assert "30 days" in result["answer"]
        conn.execute("SELECT set_config('app.firm_id', 'FIRM-NO-ASK-HISTORY-ACCESS', true)")
        result = ask_the_firm(conn, f"What does {doc} v1 say about notice?", "MEM-00011", use_llm=False)
        assert result["abstained"] and "30 days" not in result["answer"]
