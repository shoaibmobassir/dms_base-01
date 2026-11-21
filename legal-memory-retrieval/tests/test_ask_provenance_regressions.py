"""Regressions found when reviewing complete public judgments."""
from app.km.docket import parse_docket, title_contains_docket
from app.km.passages import _public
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
           "section_title": "Order", "score": 0.5}
    candidate = Candidate.from_db_row(row, "vector").to_dict()
    passage = _public(candidate)
    assert passage["page_number"] == 59
    assert passage["section_title"] == "Order"


def test_direct_passage_provenance_takes_precedence():
    passage = _public({"page_number": 4, "section_title": "Findings",
                       "metadata": {"page_number": 5, "section_title": "Order"}})
    assert passage["page_number"] == 4
    assert passage["section_title"] == "Findings"
