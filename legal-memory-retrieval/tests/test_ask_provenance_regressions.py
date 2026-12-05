"""Regressions found when reviewing complete public judgments."""
import json
import time

import httpx
import pytest

from app.config import settings
from app.km import answer, decision_quotes, decisions, document_lookup, executed_fields
from app.km.docket import parse_docket, title_contains_docket
from app.km.evidence import passage_block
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


def test_executed_field_cites_the_actual_table_row_and_version(monkeypatch):
    text = "Fund category: Draft plan\n\nKey term | Agreed position\n Fund category | Category II AIF\n"
    hit = {"document_id": "DOC-1", "chunk_id": "C-1", "title": "Agreement", "version_id": "VER-2",
           "page_number": 12, "text": text}
    monkeypatch.setattr(executed_fields, "_fetch", lambda *_: [hit])
    value, citation, _ = executed_fields.lookup(None, "What is the fund category?", "MEM-1", "MTR-1")
    assert value == "Category II AIF"
    assert citation["page"] == 12 and citation["version_id"] == "VER-2"
    offsets = citation["quotes"][0]["verification"]
    assert text[offsets["start_char"]:offsets["end_char"]] == citation["quote"]
    qualified = "What fund category appears in the execution set (not the early draft)?"
    assert executed_fields.lookup(None, qualified, "MEM-1", "MTR-1")[0] == value
    named = "What is the fund category on 'Fund formation'?"
    assert executed_fields.lookup(None, named, "MEM-1", "MTR-1", matter_title="Fund formation")[0] == value
    assert not executed_fields.lookup(None, named, "MEM-1", "MTR-1", matter_title="Another matter")
    assert not executed_fields.lookup(None, "What is the fund category and fee?", "MEM-1", "MTR-1")
    assert not executed_fields.lookup(None, "What fund category appears in the draft?", "MEM-1", "MTR-1")


def test_executed_field_cannot_choose_between_authoritative_records(monkeypatch):
    rows = [{"document_id": doc, "text": f"Key term | Agreed position\nFee | {amount}"}
            for doc, amount in (("DOC-1", "10%"), ("DOC-2", "11%"))]
    monkeypatch.setattr(executed_fields, "_fetch", lambda *_: rows)
    assert executed_fields.lookup(None, "What is the fee?", "MEM-1", "MTR-1") is None


def test_executed_field_leaves_rulings_to_the_judgment_path(monkeypatch):
    def should_not_search(*_):
        pytest.fail("An executed record cannot establish a court's holding.")

    monkeypatch.setattr(executed_fields, "_fetch", should_not_search)
    assert executed_fields.lookup(None, "What is the holding?", "MEM-1", "MTR-1") is None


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


def test_named_judge_is_the_requested_speaker_only_when_asked_directly():
    assert decisions._named_speaker("What standard would Justice Côté apply?") == "côté"
    assert decisions._named_speaker("What did Lord Lloyd-Jones decide about costs?") == "lloyd-jones"
    assert not decisions._named_speaker("How did the court respond to Justice Côté's concerns?")
    assert not decisions._named_speaker("What did Justice Côté say in dissent?")


def test_opinion_context_preserves_each_voice_before_adding_an_order(monkeypatch):
    rows = [
        {"chunk_id": chunk, "document_id": "DOC-001", "page_number": page, "opinion_role": role,
         "opinion_author": author, "decision_kind": None, "is_primary": primary, "text": body,
         "section_title": None}
        for chunk, page, role, author, primary, body in (
            ("court-reasoning", 12, "court", None, False, "The general rule covers applications of this type."),
            ("court-primary", 10, "court", None, True, "The first issue concerns this application."),
            ("court-order", 17, "court", None, False, "The application is dismissed."),
            ("dissent-primary", 20, "dissent", "côté", True, "I would permit the application to proceed."),
        )
    ]
    monkeypatch.setattr(decisions, "rank_passages", lambda _, group, **__: group)
    question = "What was the outcome for the majority and dissent?"
    hits = decisions._opinion_context(question, rows, ["court", "dissent"])
    assert [hit["chunk_id"] for hit in hits] == [
        "court-primary", "dissent-primary", "court-order", "court-reasoning",
    ]
    assert "Côté" in hits[1]["deciding_role"]

    budget = sum(len(passage_block(hit)) + 2 for hit in hits[:3])
    monkeypatch.setattr(decisions, "DECISION_CONTEXT_CHARS", budget)
    packed = decisions._opinion_context(question, rows, ["court", "dissent"])
    assert packed == hits[:3]


def test_disposition_question_keeps_each_opinions_closing_passage(monkeypatch):
    def row(index, page, body, primary=True):
        return {"chunk_id": f"c{index}", "chunk_index": index, "document_id": "DOC-001", "page_number": page,
                "last_page": 44, "opinion_role": "court", "opinion_author": "lady simler", "decision_kind": None,
                "is_primary": primary, "text": body, "section_title": None}

    rows = [row(i, 10 + i, "Reasoning about the statutory question.") for i in range(12)]
    rows.append(row(134, 44, "Issue three is unrelated. I would make a declaration under section 4."))
    # The reranker puts the closing chunk last.
    monkeypatch.setattr(decisions, "rank_passages", lambda _, group, **__: group)
    hits = decisions._opinion_context("What relief did the Supreme Court grant?", rows, ["court"])
    assert hits[0]["chunk_id"] == "c134"
    assert len([hit for hit in hits[:10]]) == 10

    # A question about the reasons keeps the reranker's order.
    hits = decisions._opinion_context("Why did the Supreme Court grant relief?", rows, ["court"])
    assert hits[0]["chunk_id"] == "c0"


def test_passage_selection_moves_chosen_passages_first_and_falls_back_quietly(monkeypatch):
    from app.config import settings
    from app.llm import chat_gateway

    rows = [{"chunk_id": f"c{i}", "chunk_index": i, "document_id": "DOC-001", "page_number": i + 1,
             "opinion_role": "court", "opinion_author": None, "decision_kind": None, "is_primary": True,
             "text": f"Passage {i} about the issue.", "section_title": None} for i in range(6)]
    monkeypatch.setattr(decisions, "rank_passages", lambda _, group, **__: group)
    monkeypatch.setattr(settings, "ask_passage_select_enabled", True)

    replies = iter([{"content": '{"passages": [5, 3, 99, "x", 5]}'}])
    monkeypatch.setattr(chat_gateway, "chat_complete", lambda *_, **__: next(replies))
    hits = decisions._opinion_context("What did the court hold?", rows, ["court"])
    assert [hit["chunk_id"] for hit in hits] == ["c4", "c2", "c0", "c1", "c3", "c5"]

    def unavailable(*_, **__):
        raise TimeoutError
    monkeypatch.setattr(chat_gateway, "chat_complete", unavailable)
    hits = decisions._opinion_context("What did the court hold?", rows, ["court"])
    assert [hit["chunk_id"] for hit in hits] == [f"c{i}" for i in range(6)]


def test_opinion_context_can_use_all_primary_slots_for_one_judgment(monkeypatch):
    rows = [
        {"chunk_id": str(index), "document_id": "DOC-001", "page_number": index + 1,
         "opinion_role": "court", "opinion_author": None, "decision_kind": None,
         "is_primary": True, "text": "The reasons for the outcome of the case.", "section_title": None}
        for index in range(10)
    ]
    monkeypatch.setattr(decisions, "rank_passages", lambda _, group, **__: group)
    hits = decisions._opinion_context("What did the court decide?", rows, ["court"])
    assert len(hits) == 10


def test_scoped_fact_stream_withholds_provisional_sources_until_checked(monkeypatch):
    question = "What bond amount did the parties agree for the inspection?"
    base = answer._new_base(question, {})
    base["panel"] = {"documents": [{"document_id": "DOC-001"}]}
    scope = ScopeResolution(question=question, kind="matter")
    gathered = answer._Gathered(base, {}, time.perf_counter(), question, scope, classify(question))
    monkeypatch.setattr(settings, "ask_document_navigation_enabled", True)
    monkeypatch.setattr(answer, "gather_evidence", lambda *_: gathered)
    monkeypatch.setattr(answer, "_end_reads", lambda *_: None)
    monkeypatch.setattr(answer, "_check_publish_access", lambda _, __, result: answer.clean_abstention(result))
    monkeypatch.setattr(answer, "_stream_llm", lambda *_: (
        iter(["STATUS: not_found\nKEY FINDING: The requested amount is unavailable.\n---\n"]), "test",
    ))
    events = list(answer.ask_the_firm_stream(None, question, "MEM-001"))
    assert [event["type"] for event in events] == ["verifying", "evidence", "final"]
    assert events[1]["panel"] is None
    assert events[-1]["result"]["status"] == "not_found"


def test_writer_restarts_only_before_the_first_token(monkeypatch):
    def fails(before_first: bool):
        if not before_first:
            yield "already emitted"
        raise httpx.ReadTimeout("fixture timeout")

    attempts = iter([fails(True), fails(False)])
    monkeypatch.setattr(answer, "_stream_llm", lambda *_: (next(attempts), "test"))
    timings = {}
    tokens, model = answer._start_writer("question", "context", "", timings)
    assert model == "test"
    assert next(tokens) == "already emitted"
    with pytest.raises(httpx.ReadTimeout):
        next(tokens)
    assert timings["writer_transport_restart"] == 1


def test_guarded_excerpt_requires_the_requested_disposition_even_on_the_right_page(monkeypatch):
    order = "The appeal is hereby dismissed."
    unrelated = "The Tribunal finds the evidence credible."
    query = "What did the court decide about the appeal?"
    base = answer._new_base(query, {})
    source = {"document_id": "DOC-001", "chunk_id": "order", "page_number": 9, "title": "Case A",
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
        if "names_a_case" in messages[0]["content"]:
            return '{"names_a_case": false, "same_case": false}'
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


def test_excerpt_check_names_the_case_of_every_option_and_refuses_another_case(monkeypatch):
    query = "What result did Justice Rowe's separate opinion in Kruk favour?"
    passage = {"document_id": "DOC-DICKSON", "chunk_id": "c1", "page_number": 4, "version_id": "V1",
               "title": "2024 SCC 10 — Dickson v Vuntut Gwitchin First Nation", "deciding_role": "Dissent (Rowe)",
               "text": "I would dismiss Ms. Dickson's appeal and allow the cross-appeal."}
    cited = [{"chunk_id": "c1", "page": 4, "document_id": "DOC-DICKSON", "quote": passage["text"]}]
    seen = {}

    def run(case_reply):
        def verifier(messages):
            if "names_a_case" in messages[0]["content"]:
                seen["case_check"] = json.loads(messages[1]["content"])
                if isinstance(case_reply, Exception):
                    raise case_reply
                return case_reply
            seen["system"] = messages[0]["content"]
            seen["options"] = json.loads(messages[1]["content"])["options"]
            return '{"excerpt": 1}'

        monkeypatch.setattr(decision_quotes, "verifier_llm", lambda **_: verifier)
        return decision_quotes.closest_excerpt(query, [passage], cited)

    # The question names Kruk; the excerpt is from Dickson: withheld, never shown as verified.
    assert run('{"names_a_case": true, "same_case": false}') is None
    assert {option["case"] for option in seen["options"]} == {passage["title"]}
    assert "an excerpt from any other case is insufficient" in seen["system"]
    assert seen["case_check"] == {"question": query, "source": passage["title"]}
    # The model calling a different case "the same" is not enough: no party word of the title is in the question.
    assert run('{"names_a_case": true, "same_case": true}') is None
    # The same case, or a question that names no case, passes.
    query = "What did Justice Rowe's dissent in Dickson decide?"
    assert run('{"names_a_case": true, "same_case": true}')["document_id"] == "DOC-DICKSON"
    assert run('{"names_a_case": false, "same_case": false}')["document_id"] == "DOC-DICKSON"
    # A question that names no case passes even when the model wrongly says it does.
    query = "What did Justice Rowe's separate opinion say about judicial notice?"
    assert run('{"names_a_case": true, "same_case": false}')["document_id"] == "DOC-DICKSON"
    # An unreadable or unavailable check withholds.
    assert run("not json") is None
    assert run('{"same_case": true}') is None
    assert run(TimeoutError()) is None


def test_party_like_words_ignore_judges_courts_and_the_first_word():
    words = decision_quotes._party_like_words
    assert words("What did Justice Rowe's separate opinion say a judge is doing with a generalized expectation?") == set()
    assert words("What did Lord Burrows and Lady Simler decide about the Supreme Court's costs order?") == set()
    assert words("Did the majority in Kruk adopt the proposed rule?") == {"kruk"}
    assert words("How did the court dispose of Augusta’s appeal in Abbey Healthcare v Augusta?") == {"augusta", "abbey", "healthcare"}
    assert words("In SkyKick, who infringed?") == {"skykick"}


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


def _page_store(pages, roles):
    return {("DOC-J", "V1"): {"pages": pages, "roles": roles,
                              "chunk": {(p, next(iter(r))): f"c{p}" for p, r in roles.items() if len(r) == 1}}}


def _pick(monkeypatch, wanted):
    def verifier(messages):
        if "names_a_case" in messages[0]["content"]:
            return '{"names_a_case": false, "same_case": false}'
        offered = json.loads(messages[1]["content"])["options"]
        return json.dumps({"excerpt": next(o["id"] for o in offered if wanted in o["text"])})

    monkeypatch.setattr(decision_quotes, "verifier_llm", lambda **_: verifier)


def test_double_spaced_lines_are_one_sentence_and_page_numbers_are_dropped():
    page = "The court\n\nis really doing is taking judicial\n\nnotice of the fact.\n\nNext point here.\n\n          Page 4\n"
    cleaned = decision_quotes._clean(page)
    assert "Page 4" not in cleaned
    assert "taking judicial\nnotice of the fact." in cleaned


def test_a_sentence_cut_by_a_chunk_edge_is_quoted_whole_from_the_page(monkeypatch):
    # The chunk stops mid-sentence; the page holds the whole sentence.
    page3 = "Earlier text.\n\nThe appeal is allowed and the order of the judge is restored with costs.\n"
    passage = {"document_id": "DOC-J", "chunk_id": "c3", "page_number": 3, "version_id": "V1", "title": "J v K",
               "deciding_role": "Opinion of the court", "opinion_role": "court",
               "text": "Earlier text.\n\nThe appeal is allowed and the order"}
    pages = _page_store(["one.", "two.", page3, "four."], {1: {"court"}, 2: {"court"}, 3: {"court"}, 4: {"court"}})
    _pick(monkeypatch, "appeal is allowed")
    out = decision_quotes.closest_excerpt("Was the appeal allowed?", [passage], [], pages)
    assert out["quote"] == "The appeal is allowed and the order of the judge is restored with costs."
    assert [q["page"] for q in out["quotes"]] == [3]


def test_a_sentence_over_a_page_break_becomes_one_quote_per_page(monkeypatch):
    page3 = "Some reasoning.\n\nFor these reasons I would allow the appeal and\n        Page 3\n"
    page4 = "remit the case to the tribunal.\n\nPostscript.\n"
    passage = {"document_id": "DOC-J", "chunk_id": "c3", "page_number": 3, "version_id": "V1", "title": "J v K",
               "deciding_role": "Opinion of the court", "opinion_role": "court", "text": page3}
    pages = _page_store(["one.", "two.", page3, page4], {1: {"court"}, 2: {"court"}, 3: {"court"}, 4: {"court"}})
    _pick(monkeypatch, "allow the appeal")
    out = decision_quotes.closest_excerpt("Did the court allow the appeal?", [passage], [], pages)
    assert [q["page"] for q in out["quotes"]] == [3, 4]
    assert out["quotes"][1]["quote"] == "remit the case to the tribunal."
    assert out["quote"] == "For these reasons I would allow the appeal and [[PAGE_BREAK]] remit the case to the tribunal."
    assert out["display"] == "For these reasons I would allow the appeal and remit the case to the tribunal."


def test_a_page_shared_with_another_opinion_is_not_read_whole(monkeypatch):
    # Page 3 holds the end of the majority and the start of a dissent: only the passage itself can be quoted.
    page3 = "The appeal is dismissed.\n\nI would allow the appeal.\n"
    passage = {"document_id": "DOC-J", "chunk_id": "c3", "page_number": 3, "version_id": "V1", "title": "J v K",
               "deciding_role": "Opinion of the court", "opinion_role": "court", "text": "The appeal is dismissed."}
    pages = _page_store(["one.", "two.", page3], {1: {"court"}, 2: {"court"}, 3: {"court", "dissent"}})
    seen = {}

    def verifier(messages):
        if "names_a_case" in messages[0]["content"]:
            return '{"names_a_case": false, "same_case": false}'
        seen["texts"] = [o["text"] for o in json.loads(messages[1]["content"])["options"]]
        return '{"excerpt": 1}'

    monkeypatch.setattr(decision_quotes, "verifier_llm", lambda **_: verifier)
    out = decision_quotes.closest_excerpt("Was the appeal dismissed?", [passage], [], pages)
    assert out["quote"] == "The appeal is dismissed."
    assert not any("I would allow" in t for t in seen["texts"])
    assert not any(t == "two." for t in seen["texts"])  # the neighbouring pages are not offered either


def test_a_span_cut_at_a_line_wrap_is_widened_to_the_whole_sentence():
    text = "VI. Conclusion\n\n[249] For the reasons above, I would allow both appeals and restore the\n\n\nconvictions.\n"
    start = text.index("For the reasons")
    end = text.index("restore the") + len("restore the")
    s, e = decision_quotes._sentence_bounds(text, start, end)
    assert " ".join(text[s:e].split()) == "[249] For the reasons above, I would allow both appeals and restore the convictions."


def test_a_content_filtered_excerpt_check_is_asked_of_the_answer_model(monkeypatch):
    import httpx

    from app.config import settings

    monkeypatch.setattr(settings, "grounding_verifier_model", "Verifier")
    monkeypatch.setattr(settings, "azure_openai_deployment", "Writer")
    asked = []

    def model(name=None, **_):
        def call(_messages):
            asked.append(name or "Verifier")
            if name is None:
                body = '{"choices":[{"finish_reason":"content_filter"}]}'
                raise httpx.HTTPStatusError("400", request=httpx.Request("POST", "https://x"),
                                            response=httpx.Response(400, text=body))
            return '{"excerpt": 1}'
        return call

    monkeypatch.setattr(decision_quotes, "verifier_llm", model)
    assert decision_quotes._judge([]) == '{"excerpt": 1}'
    assert asked == ["Verifier", "Writer"]

    # Any other HTTP error is not sent elsewhere: the excerpt is withheld.
    def broken(name=None, **_):
        def call(_messages):
            raise httpx.HTTPStatusError("500", request=httpx.Request("POST", "https://x"), response=httpx.Response(500))
        return call

    monkeypatch.setattr(decision_quotes, "verifier_llm", broken)
    with pytest.raises(httpx.HTTPStatusError):
        decision_quotes._judge([])
