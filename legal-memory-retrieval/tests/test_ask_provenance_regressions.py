"""Regressions found when reviewing complete public judgments."""
import time

from app.km import answer, decisions
from app.km.docket import parse_docket, title_contains_docket
from app.km.intent import asks_about_reasoning, classify
from app.km.passages import _public
from app.km.scope import ScopeResolution
from app.retrieval.contracts import Candidate


def test_docket_matches_number_marker_without_matching_another_year():
    docket = parse_docket("What did Appeal 54 of 2021 decide?")
    assert docket is not None
    assert title_contains_docket("Judgment in Appeal No. 54 of 2021.pdf", docket)
    assert title_contains_docket("APL No. 54/2021", docket)
    assert not title_contains_docket("Appeal No. 54 of 20210", docket)
    assert not title_contains_docket("Appeal No. 154 of 2021", docket)


def test_hybrid_passage_keeps_page_and_section_from_candidate():
    row = {"document_id": "DOC-1", "chunk_id": "C-1", "matter_id": "M-1",
           "text": "The tribunal dismissed the appeal.", "page_number": 59,
           "section_title": "Order", "version_id": "VER-EXAMPLE", "score": 0.5}
    candidate = Candidate.from_db_row(row, "vector").to_dict()
    passage = _public(candidate)
    assert passage["page_number"] == 59
    assert passage["section_title"] == "Order"
    assert passage["version_id"] == "VER-EXAMPLE"


def test_direct_passage_provenance_takes_precedence():
    passage = _public({"page_number": 4, "section_title": "Findings",
                       "metadata": {"page_number": 5, "section_title": "Order"}})
    assert passage["page_number"] == 4
    assert passage["section_title"] == "Findings"


def test_decision_markers_distinguish_an_order_from_arguments_and_separate_opinions():
    assert decisions.passage_role("The appeal is hereby dismissed.") == "Operative order"
    assert decisions.passage_role("The Tribunal finds that the event prevented performance.") == "Deciding finding"
    assert not decisions.passage_role("The appellant contends that the appeal is dismissed under the old order.")
    assert not decisions.passage_role("The trial court held that the judgment is vacated.")
    assert not decisions.passage_role("EXAMPLE, J., dissenting\nWe hold that the agreement is enforceable.")
    assert not decisions.passage_role("We hold that the agreement is enforceable.", "Respondent’s submissions")


def test_guarded_holding_shows_only_exact_order_when_interpretation_is_partial(monkeypatch):
    quote = "The appeal is hereby dismissed."
    query = "What did the court decide?"
    base = answer._new_base(query, {})
    source = {"document_id": "DOC-001", "chunk_id": "order", "page_number": 9,
              "deciding_role": "Operative order"}
    finding = {"document_id": "DOC-001", "chunk_id": "finding", "page_number": 8,
               "deciding_role": "Deciding finding"}
    gathered = answer._Gathered(base, {}, time.perf_counter(), query, ScopeResolution(question=query),
                                classify(query), passages=[finding, source], check_holding=True)
    parsed = answer._validate({"status": "answered", "answer": "The court dismissed the appeal and awarded costs.",
                               "citations": ["DOC-001"]}, {"DOC-001"})

    def ground(_g, out, _conn):
        out["span_citations"] = [
            {"ref": 1, "document_id": "DOC-001", "chunk_id": "finding", "page": 8,
             "support": "partial", "quote": "The Tribunal finds the evidence credible.", "verified": True},
            {"ref": 2, "document_id": "DOC-001", "chunk_id": "order", "page": 9,
             "support": "partial", "quote": quote, "verified": True},
        ]

    monkeypatch.setattr(answer, "_ground", ground)
    result = answer._finish(gathered, parsed, "test", None)
    assert result["reason"] == "deciding_excerpt"
    assert result["answer"] == f"> {quote} [1]"
    assert result["span_citations"][0]["page"] == 9
    assert not result["abstained"]
    gathered.q = "What proof did the court require?"
    assert not answer._show_deciding_excerpt(gathered, {"span_citations": result["span_citations"]})
    assert asks_about_reasoning("Did the court rule that this needs a 100-year rainfall record?")


def test_true_abstention_drops_candidates_but_preserves_verified_partial_evidence():
    records = [{"document_id": "DOC-001"}]
    result = answer.clean_abstention({"status": "not_found", "abstained": True, "hits": records,
                                      "panel": {"documents": records}, "key_finding": "Nearby document"})
    assert result["hits"] == [] and result["panel"] is None
    assert not result["key_finding"]
    result = answer.clean_abstention({"status": "insufficient", "abstained": False, "hits": records})
    assert result["hits"] == records
