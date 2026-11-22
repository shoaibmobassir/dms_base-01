"""Regressions found when reviewing complete public judgments."""
import json
import time

from app.km import answer, decision_quotes, decisions, document_lookup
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


def test_requested_opinion_resolves_possessives_and_leaves_unnamed_authors_open():
    assert decisions.requested_opinions("What did Justice Barrett's dissent say?") == (["dissent"], "barrett")
    assert decisions.requested_opinions("What did justice côte’s dissent say?") == (["dissent"], "côte")
    assert decisions.requested_opinions("In her concurrence, which justice said this?") == (["concurrence"], None)
    assert decisions.requested_opinions("What did the majority say?") == (["court"], None)


def test_guarded_excerpt_requires_the_requested_disposition_even_on_the_right_page(monkeypatch):
    order = "The appeal is hereby dismissed."
    unrelated = "The Tribunal finds the evidence credible."
    query = "What did the court decide about the appeal?"
    base = answer._new_base(query, {})
    source = {"document_id": "DOC-001", "chunk_id": "order", "page_number": 9,
              "text": f"{unrelated} {order}", "version_id": "VER-123", "deciding_role": "Operative order"}
    gathered = answer._Gathered(base, {}, time.perf_counter(), query, ScopeResolution(question=query),
                                classify(query), passages=[source], check_holding=True)
    parsed = answer._validate({"status": "answered", "answer": "The court dismissed the appeal and awarded costs.",
                               "citations": ["DOC-001"]}, {"DOC-001"})

    def ground(_g, out, _conn):
        out["span_citations"] = [
            {"ref": 1, "document_id": "DOC-001", "chunk_id": "order", "page": 9,
             "support": "partial", "quote": unrelated, "verified": True},
        ]

    def verifier(messages):
        offered = json.loads(messages[1]["content"])["options"]
        assert any(item["text"] == unrelated for item in offered)
        choice = next(item["id"] for item in offered if item["text"] == order)
        return json.dumps({"excerpt": choice})

    monkeypatch.setattr(answer, "_ground", ground)
    monkeypatch.setattr(decision_quotes, "verifier_llm", lambda **_: verifier)
    result = answer._finish(gathered, parsed, "test", None)
    assert result["reason"] == "deciding_excerpt"
    assert result["answer"] == f"> {order} [1]"
    assert result["span_citations"][0]["page"] == 9
    assert result["span_citations"][0]["version_id"] == "VER-123"
    assert not result["abstained"]
    monkeypatch.setattr(decision_quotes, "verifier_llm", lambda **_: lambda _: '{"excerpt": null}')
    assert not answer._show_deciding_excerpt(gathered, {"span_citations": result["span_citations"]})
    assert asks_about_reasoning("Did the court rule that this needs a 100-year rainfall record?")


def test_document_lookup_keeps_rank_and_requires_an_offered_excerpt(monkeypatch):
    purpose = document_lookup.requested_purpose("Find the draft about the slipped shipment schedule")
    assert purpose.label == "draft"
    text = "The delay moved the shipment schedule to the last week of June."
    candidates = [{"document_id": f"DOC-{i}", "title": f"File {i}", "document_type": "Pleading", "text": text}
                  for i in range(5)]
    rows = [{"id": f"DOC-{i}", "evidence": evidence} for i, evidence in ((4, 1), (3, 1), (2, 9), (1, 0), (5, 1))]
    monkeypatch.setattr(document_lookup, "verifier_llm", lambda **_: lambda _: json.dumps({"matches": rows}))
    selected = document_lookup.verify("Find the draft about the slipped shipment schedule", purpose, candidates, {})
    assert [hit["document_id"] for hit in selected] == ["DOC-3", "DOC-4"]


def test_true_abstention_drops_candidates_but_preserves_verified_partial_evidence():
    records = [{"document_id": "DOC-001"}]
    result = answer.clean_abstention({"status": "not_found", "abstained": True, "hits": records,
                                      "panel": {"documents": records}, "key_finding": "Nearby document"})
    assert result["hits"] == [] and result["panel"] is None
    assert not result["key_finding"]
    result = answer.clean_abstention({"status": "insufficient", "abstained": False, "hits": records})
    assert result["hits"] == records


def test_only_plain_lookup_prefix_drops_the_document_kind_from_the_topic():
    question = "Find the unfiled draft about the generator breakdown"
    purpose = document_lookup.requested_purpose(question)
    assert document_lookup.plain_topic(question, purpose) == "the generator breakdown"
    explicit = "Find the draft seeking seizure of the generator after the breakdown"
    assert document_lookup.plain_topic(explicit, document_lookup.requested_purpose(explicit)) is None


def test_related_order_cannot_satisfy_a_receiver_lookup_without_remedy_text(monkeypatch):
    question = "Open the court order appointing a receiver for the lease dispute"
    purpose = document_lookup.requested_purpose(question)
    hit = {"document_id": "DOC-LEASE-1", "title": "Case directions", "document_type": "Court Order",
           "text": "The court directs an exchange of evidence in the lease dispute."}
    monkeypatch.setattr(document_lookup, "verifier_llm",
                        lambda **_: lambda _: '{"matches":[{"id":"DOC-LEASE-1","evidence":1}]}')
    assert document_lookup.verify(question, purpose, [hit], {}) == []
    hit["text"] = "The court orders Jenny Oaks's appointment as receiver in this lease dispute."
    assert document_lookup.verify(question, purpose, [hit], {}) == [hit]


def test_lookup_retry_preserves_topic_and_evidence_boundary(monkeypatch):
    import httpx

    question = "Open the version we were still editing on the lorry gate dispute"
    purpose = document_lookup.requested_purpose(question)
    assert document_lookup.plain_topic(question, purpose) == "the lorry gate dispute"
    hits = [{"document_id": f"DOC-GATE-{i}", "title": "Working copy", "document_type": "Draft",
             "text": "This is the working draft about delivery access through the truck gate."}
            for i in range(3)]
    calls = []

    def judge(messages):
        offered = json.loads(messages[1]["content"])["records"]
        calls.append([record["id"] for record in offered])
        if len(calls) == 1:
            raise httpx.ReadTimeout("fixture timeout")
        if len(calls) == 2:
            return '{"matches":[]}'
        return '{"matches":[{"id":"DOC-GATE-1","evidence":1},{"id":"DOC-GATE-2","evidence":1}]}'

    monkeypatch.setattr(document_lookup, "verifier_llm", lambda **_: judge)
    assert document_lookup.verify(question, purpose, hits, {}) == [hits[1]]
    assert calls == [
        ["DOC-GATE-0", "DOC-GATE-1", "DOC-GATE-2"],
        ["DOC-GATE-0", "DOC-GATE-1", "DOC-GATE-2"],
        ["DOC-GATE-0", "DOC-GATE-1"],
    ]
