"""Plan 37: Ask the Firm highlights the exact supporting words and lists only what the answer relies on.

No database: the checker is scripted and the panel's reads are stubbed.
"""
from __future__ import annotations

import pytest

from app.grounding.verify import SUPPORTED, Claim, Source, is_heading, narrow, segment, verify_claims
from app.km import panel as panel_mod
from app.km.answer import _loose_payload, shown_citations
from tests.test_grounding import scripted_judge

SHEET = (
    "Key terms\nItem\tDescription\tValue\tNotes\n"
    "1\tPrimary figure — software licence\t5810000\texecution\n"
    "royalty_pct\troyalty pct\t4%\tagreed\n"
    "territory\tterritory\tworldwide excluding China\tagreed"
)


def _units(text: str) -> list[str]:
    return [text[s:e] for s, e in segment(text)]


def test_each_table_row_is_its_own_quotable_unit():
    units = _units(SHEET)
    assert "royalty_pct\troyalty pct\t4%\tagreed" in units
    assert not any("royalty" in u and "territory" in u for u in units)


def test_pipe_tables_and_csv_records_split_by_row():
    assert "Royalty pct | 4%" in _units("Key term | Agreed position\nClient | Larkspur Biotech Ltd\nRoyalty pct | 4%")
    csv = "date,event,type,matter\n2024-11-04,Engagement for Indigo,Engagement letter,Indigo\n2025-02-18,Notice,Letter,Liability"
    assert "2025-02-18,Notice,Letter,Liability" in _units(csv)


def test_prose_around_a_table_still_splits_into_sentences():
    text = "The Licensee shall pay a royalty. It is due quarterly.\nRoyalty pct | 4%"
    assert _units(text) == ["The Licensee shall pay a royalty.", "It is due quarterly.", "Royalty pct | 4%"]


def test_a_row_with_a_value_is_data_not_a_heading():
    assert not is_heading("royalty_pct\troyalty pct\t4%\tagreed")
    assert is_heading("Approval of transfer of shares")


LONG = (
    "Subject to clause 9, the Purchaser shall pay to the Sellers the sum of GBP 5,329,000 on Completion, provided "
    "that the Purchaser may withhold any amount claimed under the Tax Deed; and the balance shall be paid within 30 "
    "days of the date on which the Completion Accounts are agreed or determined in accordance with Schedule 4, "
    "together with interest at the rate of 2 per cent above base rate."
)


def test_a_long_sentence_is_narrowed_to_the_clause_with_the_figure():
    s, e = narrow(LONG, 0, len(LONG), "The price of GBP 5,329,000 is payable on Completion.")
    quote = LONG[s:e]
    assert "5,329,000" in quote and "Completion" in quote
    assert len(quote) < len(LONG) / 2
    assert LONG.find(quote) == s  # verbatim, offsets index the source


def test_narrowing_never_drops_a_figure_the_claim_needs():
    claim = "GBP 5,329,000 is payable on Completion and the balance within 30 days."
    s, e = narrow(LONG, 0, len(LONG), claim)
    assert "5,329,000" in LONG[s:e] and "30" in LONG[s:e]


def test_a_short_sentence_is_left_whole():
    text = "The royalty is 4% of net sales."
    assert narrow(text, 0, len(text), "The royalty is 4%.") == (0, len(text))


def test_the_supporting_row_is_cited_with_the_passage_page():
    src = Source(key="DOC-SHEET", document_id="DOC-SHEET", title="Key terms schedule.xlsx", text=SHEET, page=3)
    claim = Claim(text="The royalty is 4%.", cited=["DOC-SHEET"])
    verify_claims([claim], [src], scripted_judge({"royalty": (SUPPORTED, ["royalty pct"])}))
    assert claim.support == SUPPORTED
    assert [sp.quote for sp in claim.spans] == ["royalty_pct royalty pct 4% agreed"]
    assert claim.spans[0].page == 3


def test_shown_citations_are_what_the_shown_answer_cites():
    base = {
        "key_finding": "The royalty is 4% [1] (MTR-2026-10172).",
        "answer": "",
        "span_citations": [{"ref": 1, "document_id": "DOC-AB247E3989"}],
        # The writer also cited a draft whose sentence the checker removed.
        "citations": ["MTR-2026-10172", "DOC-AB247E3989", "DOC-5720B3E256"],
    }
    assert shown_citations(base) == ["MTR-2026-10172", "DOC-AB247E3989"]


@pytest.fixture
def stub_reads(monkeypatch):
    def rows(conn, ids, member_id):
        return {i: {"matter_id": i, "matter_code": i.replace("MTR-", "C-"), "title": i} for i in ids}

    monkeypatch.setattr(panel_mod, "_related", lambda conn, seeds, member_id: [])
    monkeypatch.setattr(panel_mod, "_matter_rows", rows)
    monkeypatch.setattr(panel_mod, "_teams", lambda conn, ids: [])
    monkeypatch.setattr(panel_mod, "_authors", lambda conn, ids: [])


CANDIDATES = [{"matter_id": "MTR-OTHER-1", "score": 0.6}, {"matter_id": "MTR-OTHER-2", "score": 0.5}]


def _panel(**kw):
    return panel_mod.build_panel(None, member_id="MEM-1", cards=[], passages=[], experts=[], people_first=False, **kw)


def test_a_settled_matter_does_not_bring_the_runners_up(stub_reads):
    panel = _panel(scope_ids=["MTR-ASKED"], candidates=CANDIDATES)
    assert [m["matter_id"] for m in panel["matters"]] == ["MTR-ASKED"]


def test_runners_up_show_when_nothing_was_settled_or_similar_matters_are_asked_for(stub_reads):
    assert {m["matter_id"] for m in _panel(scope_ids=[], candidates=CANDIDATES)["matters"]} == {"MTR-OTHER-1", "MTR-OTHER-2"}
    asked = _panel(scope_ids=["MTR-ASKED"], candidates=CANDIDATES, wants_similar=True)
    assert [m["matter_id"] for m in asked["matters"]][0] == "MTR-ASKED" and len(asked["matters"]) == 3


def test_a_draft_is_not_cited_beside_the_executed_document_that_says_the_same():
    final = Source(key="DOC-EXEC", document_id="DOC-EXEC", title="Licence agreement (execution version).docx",
                   text="Royalty pct | 4%")
    draft = Source(key="DOC-DRAFT", document_id="DOC-DRAFT", title="Licence agreement (draft).docx",
                   text="Royalty pct | 4%")
    claim = Claim(text="The royalty is 4%.", cited=["DOC-EXEC", "DOC-DRAFT"])
    verify_claims([claim], [final, draft], scripted_judge({"royalty": (SUPPORTED, ["Royalty pct"])}))
    assert [sp.document_id for sp in claim.spans] == ["DOC-EXEC"]


def test_a_draft_is_cited_when_it_is_the_only_support():
    draft = Source(key="DOC-DRAFT", document_id="DOC-DRAFT", title="Licence agreement (draft).docx",
                   text="Royalty pct | 35%")
    claim = Claim(text="The draft put the royalty at 35%.", cited=["DOC-DRAFT"])
    verify_claims([claim], [draft], scripted_judge({"royalty": (SUPPORTED, ["Royalty pct"])}))
    assert [sp.document_id for sp in claim.spans] == ["DOC-DRAFT"]


def test_a_passage_cited_in_the_summary_and_the_body_keeps_one_number(monkeypatch):
    from app.grounding.compose import Grounded
    from app.grounding.verify import Claim
    from tests.test_answers import _ground_with

    def cite(ref, doc, quote):
        return {"ref": ref, "document_id": doc, "quote": quote, "quotes": [{"quote": quote, "page": 1}]}

    key = Grounded(text="The royalty is 4% [1].", claims=[Claim("k", support=SUPPORTED)], removed=[], unchecked=0,
                   citations=[cite(1, "DOC-EXEC", "Royalty pct | 4%")])
    body = Grounded(text="The royalty is 4% [1] [2]. The term is 5 years [2].", claims=[Claim("b", support=SUPPORTED)],
                    removed=[], unchecked=0,
                    citations=[cite(1, "DOC-EXEC", "Royalty pct | 4%"), cite(2, "DOC-SHEET", "term_years 5")])
    base = _ground_with(monkeypatch, key, body)
    assert [c["ref"] for c in base["span_citations"]] == [1, 2]
    assert base["answer"] == "The royalty is 4% [1] [2]. The term is 5 years [2]."


def test_a_stored_answer_from_before_plan_37_is_asked_again_not_replayed():
    from app.api.routers.answers import _outdated
    from app.km.answer import ANSWER_VERSION, _new_base

    assert _outdated({"answer": "old", "span_citations": []})
    assert not _outdated({"answer": "new", "answer_version": ANSWER_VERSION})
    assert _new_base("q", {})["answer_version"] == ANSWER_VERSION


def test_a_reply_that_bends_the_format_never_shows_its_labels():
    # Seen live: the writer gave STATUS but no KEY FINDING / --- lines, and "STATUS: answered" became the summary.
    p = _loose_payload("STATUS: answered\n\n Resolution 39 established a Commission [DOC-1].")
    assert p == {"status": "answered", "key_finding": "", "answer": "Resolution 39 established a Commission [DOC-1]."}
    p = _loose_payload("STATUS: not_found\nKEY FINDING: Nothing on file.\n\nNo record covers this.")
    assert (p["status"], p["key_finding"], p["answer"]) == ("not_found", "Nothing on file.", "No record covers this.")
    assert _loose_payload("Plain answer [DOC-2].")["answer"] == "Plain answer [DOC-2]."
    # Also seen live: no "---" and no body, the whole answer on the KEY FINDING line. An empty body used to drop the
    # written answer for raw passages.
    p = _loose_payload("STATUS: answered\n\nKEY FINDING: Resolution 39 set up a Commission (DOC-00298).")
    assert p == {"status": "answered", "key_finding": "", "answer": "Resolution 39 set up a Commission (DOC-00298)."}
