"""Plain language into search operators (plan 32, phase 4)."""
from __future__ import annotations

from datetime import date

import pytest

from app import search_query
from app.context import nl_filters
from app.context.nl_filters import Vocabulary, read_dates, read_vocabulary_phrases
from app.db.connection import connect

TODAY = date(2026, 10, 23)          # a Friday
VOCAB = Vocabulary(
    types=["Agreement", "Share Purchase Agreement", "Non-Disclosure Agreement", "Board Resolution", "Lease"],
    clients=["Northbridge Capital Ltd", "Acme Technologies"],
    matters=[("Acme Technologies — Series B Financing", "00901-0004", "MTR-2026-00112")],
    people=["Helena Voss", "Arjun Nair"],
)


def ops(applied) -> list[tuple[str, str]]:
    return [(a.operator, a.value) for a in applied]


# ── dates ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("contracts from 2023", [("date", "2023")]),
    ("agreements in March 2024", [("date", "2024-03")]),
    ("since March 2024", [("after", "2024-03-01")]),
    ("since 2022", [("after", "2022-01-01")]),
    ("before 2024", [("before", "2024-01-01")]),
    ("before June 2025", [("before", "2025-06-01")]),
    ("after 2023", [("after", "2024-01-01")]),
    ("after November 2025", [("after", "2025-12-01")]),
    ("between 2022 and 2023", [("after", "2022-01-01"), ("before", "2024-01-01")]),
    ("from 2021 to 2023", [("after", "2021-01-01"), ("before", "2024-01-01")]),
    ("last month", [("date", "2026-09")]),
    ("this month", [("date", "2026-10")]),
    ("last year", [("date", "2025")]),
    ("this year", [("date", "2026")]),
    ("yesterday", [("date", "2026-10-22")]),
    ("today", [("date", "2026-10-23")]),
    ("this week", [("after", "2026-10-19")]),
    ("last week", [("after", "2026-10-12"), ("before", "2026-10-19")]),
    ("in the last 6 months", [("after", "2026-04-26")]),
    ("past 30 days", [("after", "2026-09-23")]),
])
def test_date_phrases_become_date_filters(text, expected):
    left, applied = read_dates(text, TODAY)
    assert ops(applied) == expected
    # and every value is one the operator parser accepts
    for op, value in expected:
        assert not search_query.parse(f"{op}:{value}").problems


def test_january_wraps_to_december_of_the_year_before():
    _, applied = read_dates("last month", date(2026, 1, 15))
    assert ops(applied) == [("date", "2025-12")]


def test_a_phrase_that_is_not_a_date_is_left_alone():
    left, applied = read_dates("limitation of liability clause", TODAY)
    assert applied == [] and left == "limitation of liability clause"


# ── the firm's words ─────────────────────────────────────────────────────────

def test_the_longest_document_type_wins():
    left, applied = read_vocabulary_phrases("share purchase agreements", VOCAB)
    assert ops(applied) == [("type", "Share Purchase Agreement")] and left.strip() == ""


def test_a_plain_plural_finds_the_type():
    _, applied = read_vocabulary_phrases("board resolutions and leases", VOCAB)
    assert sorted(ops(applied)) == [("type", "Board Resolution"), ("type", "Lease")]


def test_short_names_stand_for_the_firms_types_only_if_it_has_them():
    _, applied = read_vocabulary_phrases("ndas", VOCAB)
    assert ops(applied) == [("type", "Non-Disclosure Agreement")]
    left, applied = read_vocabulary_phrases("msa", VOCAB)       # no master services type here: stays a word
    assert applied == [] and "msa" in left


def test_a_client_is_found_with_or_without_its_company_suffix():
    for text in ("for Northbridge Capital", "Northbridge Capital Ltd matters", "Northbridge Capital's files"):
        _, applied = read_vocabulary_phrases(text, VOCAB)
        assert ops(applied) == [("client", "Northbridge Capital Ltd")], text


def test_the_start_of_a_clients_name_is_enough_when_written_as_a_name_and_unique():
    vocab = Vocabulary(clients=["Acme Technologies Private Limited", "Global Freight Ltd", "Global Shipping Ltd"])
    _, applied = read_vocabulary_phrases("agreements for Acme", vocab)
    assert ops(applied) == [("client", "Acme Technologies Private Limited")]
    _, applied = read_vocabulary_phrases("agreements for acme", vocab)           # lower case: not written as a name
    assert applied == []
    _, applied = read_vocabulary_phrases("agreements for Global", vocab)         # two clients start with it: no guess
    assert applied == []


def test_a_person_is_an_author_only_after_by_or_from():
    _, applied = read_vocabulary_phrases("drafted by Helena Voss", VOCAB)
    assert ops(applied) == [("author", "Helena Voss")]
    left, applied = read_vocabulary_phrases("notes about Helena Voss", VOCAB)
    assert applied == [] and "Helena Voss" in left


def test_a_matter_is_found_by_number_or_title():
    _, applied = read_vocabulary_phrases("everything on 00901-0004", VOCAB)
    assert ops(applied) == [("matter", "00901-0004")]
    _, applied = read_vocabulary_phrases("documents in Acme Technologies — Series B Financing", VOCAB)
    assert ops(applied) == [("matter", "Acme Technologies — Series B Financing")]


def test_file_types_are_found():
    assert ops(read_vocabulary_phrases("the pdfs", VOCAB)[1]) == [("ext", "pdf")]
    assert ops(read_vocabulary_phrases("word documents", VOCAB)[1]) == [("ext", "docx")]


def test_a_status_word_counts_only_beside_a_document():
    _, applied = read_vocabulary_phrases("final share purchase agreements", VOCAB)
    assert ("status", "final") in ops(applied)
    _, applied = read_vocabulary_phrases("final versions", VOCAB)
    assert ops(applied) == [("status", "final")]
    left, applied = read_vocabulary_phrases("the final payment clause", VOCAB)
    assert not applied and "final" in left


# ── the whole request ────────────────────────────────────────────────────────

@pytest.fixture
def fixed_vocab(monkeypatch):
    monkeypatch.setattr(nl_filters, "load_vocabulary", lambda conn, member_id: VOCAB)


def test_a_request_becomes_operators_the_parser_reads(fixed_vocab):
    got = nl_filters.interpret(None, "MEM-1", "show me final share purchase agreements for Northbridge from 2023 by Helena Voss", today=TODAY)
    parsed = search_query.parse(got.query)
    assert not parsed.problems and parsed.text == ""
    assert parsed.filters["client"] == ["Northbridge Capital Ltd"] and parsed.filters["date"] == ["2023"]
    assert parsed.filters["type"] == ["Share Purchase Agreement"] and parsed.filters["author"] == ["Helena Voss"]
    assert all(a.because and a.phrase for a in got.applied)


def test_the_words_that_are_not_filters_stay_as_the_search(fixed_vocab):
    got = nl_filters.interpret(None, "MEM-1", "agreements about indemnity cap from 2023", today=TODAY)
    parsed = search_query.parse(got.query)
    assert parsed.filters["type"] == ["Agreement"] and parsed.filters["date"] == ["2023"]
    assert parsed.text == "indemnity cap" and got.residual == "indemnity cap"


def test_operators_the_person_typed_are_kept_and_not_read_again(fixed_vocab):
    got = nl_filters.interpret(None, "MEM-1", 'type:"Lease" in 2024', today=TODAY)
    assert got.query.startswith('type:"Lease"') and got.query.count("type:") == 1
    assert search_query.parse(got.query).filters["date"] == ["2024"]


def test_quotes_and_punctuation_around_a_taken_name_do_not_stay_behind(fixed_vocab):
    # the matter title was quoted in the question; its quotes and the question mark must not become words
    got = nl_filters.interpret(None, "MEM-1", "What is the fee on 'Acme Technologies — Series B Financing'?", today=TODAY)
    assert [(a.operator, a.value) for a in got.applied] == [("matter", "Acme Technologies — Series B Financing")]
    assert got.residual == "What fee" and "'" not in got.query and "?" not in got.query
    # in double quotes the same words are an exact phrase, searched as written and never read as a matter
    exact = nl_filters.interpret(None, "MEM-1", 'consideration under "Acme Technologies — Series B Financing"', today=TODAY)
    assert exact.applied == [] and exact.query == 'consideration under "Acme Technologies — Series B Financing"'


def test_an_exact_phrase_is_never_read_for_dates_or_names(fixed_vocab):
    got = nl_filters.interpret(None, "MEM-1", '"notice given in 2023" agreements from 2022', today=TODAY)
    parsed = search_query.parse(got.query)
    assert parsed.filters["date"] == ["2022"] and parsed.filters["type"] == ["Agreement"]
    assert parsed.text == '"notice given in 2023"'
    only = nl_filters.interpret(None, "MEM-1", '"agreements in 2023"', today=TODAY)
    assert only.applied == [] and only.query == '"agreements in 2023"'


def test_a_request_with_nothing_to_read_comes_back_unchanged(fixed_vocab):
    got = nl_filters.interpret(None, "MEM-1", "limitation of liability", today=TODAY)
    assert got.query == "limitation of liability" and got.applied == [] and not got.used_llm


def test_the_model_pass_is_off_unless_asked_and_checked_when_on(fixed_vocab, monkeypatch):
    calls = []
    import app.llm.chat_gateway as gateway

    monkeypatch.setattr(gateway, "chat_configured", lambda: True)

    def fake(messages, **kw):
        calls.append(messages)
        return {"content": '{"filters":[{"operator":"author","value":"Someone"},{"operator":"date","value":"soon"},'
                           '{"operator":"salary","value":"1"}],"words":"termination notice"}'}
    monkeypatch.setattr(gateway, "chat_complete", fake)
    text = "anything that mentions the termination notice period please"
    assert nl_filters.interpret(None, "MEM-1", text, today=TODAY).applied == [] and calls == []
    got = nl_filters.interpret(None, "MEM-1", text, today=TODAY, use_llm=True)
    assert got.used_llm and ops(got.applied) == [("author", "Someone")]      # bad date and unknown operator dropped
    assert got.residual == "termination notice"
    sent = " ".join(m["content"] for m in calls[0])
    assert "Northbridge" not in sent and "Helena" not in sent                 # no firm names go to the model


def test_a_model_failure_leaves_the_request_as_typed(fixed_vocab, monkeypatch):
    import app.llm.chat_gateway as gateway

    monkeypatch.setattr(gateway, "chat_configured", lambda: True)
    monkeypatch.setattr(gateway, "chat_complete", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    got = nl_filters.interpret(None, "MEM-1", "anything that mentions the termination notice period", today=TODAY, use_llm=True)
    assert got.applied == [] and got.query == "anything that mentions the termination notice period"


# ── against the database: only what this person may see ──────────────────────

def test_a_walled_matter_is_not_recognised_for_someone_outside_the_wall(walls):
    with connect() as conn:
        found = 0
        for w in walls[:5]:
            outside = nl_filters.load_vocabulary(conn, w.outsider)
            inside = nl_filters.load_vocabulary(conn, w.insider)
            titles_out = {t for t, _, _ in outside.matters}
            titles_in = {t for t, _, _ in inside.matters}
            assert w.title in titles_in and w.title not in titles_out
            got = nl_filters.interpret(conn, w.outsider, f"documents in {w.title}")
            assert not any(a.operator == "matter" for a in got.applied)
            assert w.title not in str(got.as_dict().get("applied"))
            mine = nl_filters.interpret(conn, w.insider, f"documents in {w.title}")
            assert any(a.operator == "matter" for a in mine.applied)
            found += 1
        assert found


def test_the_real_vocabulary_has_types_and_people(seeded):
    with connect() as conn:
        vocab = nl_filters.load_vocabulary(conn, None)
    assert vocab.types and vocab.people and vocab.matters


# ── through the API ──────────────────────────────────────────────────────────

def test_the_documents_list_reads_plain_language_like_the_typed_operators(client, seeded):
    who = {"X-Member-Id": "MEM-00001"}
    with connect() as conn:
        row = conn.execute("""SELECT document_type, count(*) AS n FROM documents WHERE archived_at IS NULL AND home_kind = 'matter'
                              GROUP BY 1 ORDER BY 2 DESC LIMIT 1""").fetchone()
    kind = row["document_type"]
    natural = client.get("/api/documents", params={"q": f"{kind.lower()}s", "natural": "true", "limit": 5}, headers=who)
    typed = client.get("/api/documents", params={"q": f'type:"{kind}"', "limit": 5}, headers=who)
    assert natural.status_code == 200 and typed.status_code == 200
    assert natural.json()["total"] == typed.json()["total"] > 0
    search = natural.json()["search"]
    assert {"operator": "type", "value": kind, "negated": False} in search["filters"]
    assert search["interpreted"]["applied"][0]["operator"] == "type" and search["interpreted"]["original"] == f"{kind.lower()}s"
    assert "interpreted" not in typed.json()["search"]
    off = client.get("/api/documents", params={"q": f"{kind.lower()}s", "limit": 5}, headers=who).json()
    assert "interpreted" not in off["search"] and not off["search"]["filters"]
