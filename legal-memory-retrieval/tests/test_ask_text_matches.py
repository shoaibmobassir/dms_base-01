"""Pasted text finds the documents that carry it, and an unanswered question lists matches, not support (plan 47)."""
from __future__ import annotations

import uuid

import pytest

from app.db.connection import connect
from app.km import answer, text_matches

HEADING = "BEFORE THE ZIRCONIA STATE CONSUMER DISPUTES REDRESSAL COMMISSION, AT ZIRCONIA"


@pytest.mark.parametrize("pasted", [
    HEADING,
    "Before the Chandigarh State Consumer Disputes Redressal Commission",
    '"the contents of the above affidavit are true and correct"',
    "that the contents of the above affidavit are true and correct to my knowledge",
])
def test_pasted_text_is_a_lookup(pasted):
    assert text_matches.pasted_text(pasted)


@pytest.mark.parametrize("question", [
    "What is the Zed Example bail bond before the Chandigarh consumer commission?",
    "summarise the execution proceedings against the builder in the consumer commission",
    "which matters have we handled before the state consumer disputes commission",
    "our position on the delay in handing over possession of the flat",
    "force majeure supply agreement",
    "explain this matter",
])
def test_questions_and_short_phrases_are_not_lookups(question):
    assert text_matches.pasted_text(question) is None


def test_content_words_drop_only_the_asking():
    assert text_matches.content_words("What is the Zed Example bail bond?") == "is the Zed Example bail bond?"


@pytest.fixture
def filed(seeded):
    """One document carrying the heading, on a matter the first member can open, removed afterwards."""
    chunk_id = f"CHK-{uuid.uuid4().hex[:12]}"
    with connect() as conn:
        row = conn.execute("""
            SELECT d.document_id, d.matter_id, d.firm_id FROM documents d JOIN permissions p USING (matter_id)
            WHERE d.home_kind = 'matter' AND d.archived_at IS NULL AND d.visible_to IS NULL AND NOT p.restricted
              AND NOT 'MEM-00001' = ANY(p.denied_members)
            ORDER BY d.document_id LIMIT 1
        """).fetchone()
        conn.execute(
            """INSERT INTO chunks (chunk_id, document_id, matter_id, firm_id, chunk_index, text)
               VALUES (%s, %s, %s, %s, 9001, %s)""",
            (chunk_id, row["document_id"], row["matter_id"], row["firm_id"],
             HEADING.replace("REDRESSAL COMMISSION", "REDRESSAL\nCOMMISSION") + "\nComplaint No. 63 of 2017"),
        )
        conn.commit()  # Ask ends its read transaction before a model call, so the row must be committed
        try:
            yield conn, row
        finally:
            conn.rollback()
            conn.execute("DELETE FROM chunks WHERE chunk_id = %s", (chunk_id,))
            conn.commit()


def test_a_pasted_heading_lists_its_documents_without_a_model(filed, monkeypatch):
    conn, row = filed

    def unexpected(*args, **kwargs):
        raise AssertionError("A text lookup should not call a model")

    monkeypatch.setattr(answer, "_llm", unexpected)
    result = answer.ask_the_firm(conn, HEADING, "MEM-00001")
    assert result["reason"] == "text_lookup" and not result["abstained"]
    found = result["text_matches"]
    assert [d["document_id"] for d in found["documents"]] == [row["document_id"]]
    assert found["as_written"] == 1 and "<<" in found["documents"][0]["snippet"]
    assert result["citations"] == []


def test_a_heading_with_an_extra_word_still_finds_the_documents(filed):
    conn, row = filed
    found = text_matches.find(conn, "BEFORE THE HON'BLE ZIRCONIA CONSUMER COMMISSION", "MEM-00001")
    assert found is None  # "Hon'ble" is in no file: all words are required
    found = text_matches.find(conn, "BEFORE THE ZIRCONIA CONSUMER COMMISSION", "MEM-00001")
    assert found["as_written"] == 0 and found["documents"][0]["document_id"] == row["document_id"]


def test_matches_obey_the_matter_wall(filed):
    conn, row = filed
    conn.execute("UPDATE permissions SET denied_members = array_append(denied_members, 'MEM-00001') WHERE matter_id = %s",
                 (row["matter_id"],))
    assert text_matches.find(conn, HEADING, "MEM-00001") is None


def test_one_word_lists_nothing(filed):
    conn, _ = filed
    assert text_matches.find(conn, "zirconia", "MEM-00001") is None


def test_an_unanswered_question_lists_matches_as_matches(filed, monkeypatch):
    conn, row = filed
    monkeypatch.setattr(answer, "_llm", lambda *a: ('{"status": "not_found", "key_finding": "", "answer": ""}', "stub"))
    chosen = {"type": "matter", "value": row["matter_id"]}
    result = answer.ask_the_firm(conn, "What fee did the Zirconia consumer commission order?", "MEM-00001", chosen)
    assert result["abstained"] and result["status"] == "not_found"
    assert result["citations"] == [] and not result.get("hits") and result.get("panel") is None
    # "fee" and "order" are in no file, so nothing is listed for this wording.
    assert "text_matches" not in result
    result = answer.ask_the_firm(conn, "Which complaint is before the Zirconia consumer commission?", "MEM-00001", chosen)
    assert result["abstained"]
    assert [d["document_id"] for d in result["text_matches"]["documents"]] == [row["document_id"]]
    assert "couldn’t answer" in result["answer"]


@pytest.mark.parametrize("extra", [{"text_matches": {"documents": []}}, {"language": {"code": "hi", "translated": True}}])
def test_reopening_a_saved_reply_keeps_its_wording(extra):
    saved = {"abstained": True, "status": "not_found", "reason": "no_matching_matter", "answer": "कोई रिकॉर्ड नहीं।", **extra}
    assert answer.clean_abstention(saved)["answer"] == "कोई रिकॉर्ड नहीं।"


def test_withdrawn_access_drops_the_matches():
    result = answer.clean_abstention({"abstained": True, "reason": "source_access_changed", "status": "not_found",
                                      "text_matches": {"documents": [{"document_id": "DOC-1"}]}})
    assert "text_matches" not in result
