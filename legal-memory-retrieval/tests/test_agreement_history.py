"""Agreement linking, exact date provenance, and the independent history clocks."""

from datetime import date, datetime, timezone

import pytest

from app.km.agreement_history import parse
from app.retrieval.agreement_dates import extract_dates, select_clause, timeline
from app.retrieval.agreement_history import AgreementDocument, family_edits, link_amendments


def doc(identifier, title, body, *, matter="MTR-ONE", recorded="2026-03-01", version=None):
    return AgreementDocument(identifier, matter, title, body,
                             datetime.fromisoformat(recorded).replace(tzinfo=timezone.utc), version)


def test_unique_same_matter_link_uses_original_agreement_date_and_quotes_edit():
    old = doc("base", "Supply Agreement", "This Supply Agreement is made as of January 1, 2026.\n4.1 Notice is 30 days.")
    similar = doc("other", old.title, "This Supply Agreement is made as of January 2, 2026.")
    different_matter = doc("elsewhere", old.title, old.text, matter="MTR-TWO")
    update = doc("change", "Amendment No. 2 to Supply Agreement",
                 "The Supply Agreement dated January 1, 2026 is the original instrument.\n"
                 "Clause 4.1 is hereby amended to require 60 days' notice.")
    ambiguous = doc("ambiguous", "Third Amendment to Supply Agreement", "Clause 4.1 is hereby amended.")
    pleading = doc("pleading", "Application for Amendment", "The application amends Clause 4.1 of the Agreement.")
    result = link_amendments([similar, different_matter, old, update, ambiguous, pleading])
    assert [(r.amendment.document_id, r.agreement.document_id) for r in result] == [("change", "base")]
    edits = family_edits(old, result)
    assert [e.clause for e in edits] == ["4.1", "4.1"]
    assert all(e.quote in e.document.text for e in edits)


def test_clause_reference_can_link_body_without_amendment_title():
    old = doc("base", "Supply Agreement", "This agreement was dated January 1, 2026.")
    amendment = doc("update", "Notice Letter",
                    "This notice amends Clause 4.1 of the Agreement dated January 1, 2026.")
    assert link_amendments([old, amendment])[0].agreement == old


def test_effective_signing_and_recording_are_independent_and_verbatim():
    item = doc("base", "Lease Agreement", "Signed on March 10, 2026. This agreement is effective from March 1, 2026.",
               recorded="2026-03-11")
    dates = extract_dates(item)
    assert dates.effective.day == date(2026, 3, 1)
    assert dates.signed.day == date(2026, 3, 10)
    assert dates.recorded_at.date() == date(2026, 3, 11)
    assert all(s in item.text for field in (dates.effective, dates.signed) for s in field.quotes)


def test_effective_snapshot_and_historic_knowledge_can_disagree():
    base = doc("base", "Supply Agreement",
               "Effective Date: January 1, 2026\n4.1 Notice is 30 days.", recorded="2026-01-02")
    amend = doc("amend", "First Amendment to Supply Agreement",
                "The amendment takes effect on February 1, 2026.\nClause 4.1 is hereby amended to say 60 days.",
                recorded="2026-02-16")
    rows = timeline(family_edits(base, link_amendments([base, amend])))
    assert select_clause(rows, "4.1", effective_at=date(2026, 2, 5))[0].edit.document == amend
    assert select_clause(rows, "4.1", effective_at=date(2026, 2, 5), known_at=date(2026, 2, 5))[0].edit.document == base
    assert select_clause(rows, "4.1", known_at=date(2026, 2, 15), recorded_only=True)[0].edit.document == base
    assert select_clause(rows, "4.1", known_at=date(2026, 2, 16), recorded_only=True)[0].edit.document == amend


@pytest.mark.parametrize(("date_value", "quote", "expected"), [
    ("2026-06-27", "It takes effect at midnight, 27 June 2026.", date(2026, 6, 27)),
    ("2026-06-28", "It takes effect at midnight, 27 June 2026.", None),
    ("2026-06-27", "It becomes effective on 27 June 2026.", None),
    ("2026-06-27", "Prior amendment dated 27 June 2026.", None),
])
def test_model_fallback_requires_the_exact_quote_same_date_and_date_type(date_value, quote, expected):
    d = doc("base", "Agreement", "It takes effect at midnight, 27 June 2026. Prior amendment dated 27 June 2026.")
    expected_result = {"effective": {"date": date_value, "quote": quote}}
    known = extract_dates(d, fallback=lambda *_: expected_result).effective
    assert (known.day if known else None) == expected


def test_undated_amendment_blocks_a_confident_effective_snapshot():
    base = doc("base", "Lease Agreement", "Effective date: January 1, 2026.\n4.1 Notice is 30 days.")
    amendment = doc("amend", "First Amendment to Lease Agreement", "Clause 4.1 is hereby amended to say 60 days.")
    rows = timeline(family_edits(base, link_amendments([base, amendment])))
    assert select_clause(rows, "4.1", effective_at=date(2026, 2, 1)) == []


def test_router_gates_named_agreement_time_queries(monkeypatch):
    query = 'What was clause 4.1 of "Lease Agreement" as of February 5, 2026?'
    monkeypatch.delenv("ASK_VERSION_HISTORY", raising=False)
    assert parse(query) is None
    monkeypatch.setenv("ASK_VERSION_HISTORY", "1")
    request = parse(query)
    assert request.day == date(2026, 2, 5)
    assert not request.recorded
    assert parse("Which matters were open as of February 5, 2026?") is None
    assert parse('What did clause 4.1 of "Lease Agreement" say as of 2026-02-30?').invalid_date
