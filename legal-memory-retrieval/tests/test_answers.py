from app.answers.citations import extract_document_ids, filter_citations
from app.answers.extractive import extractive_answer
from app.answers.generate import answer_question
from app.answers.llm import parse_model_json


def test_filter_citations_drops_hallucinated_ids() -> None:
    hits = [{"document_id": "DOC-00122"}]
    kept = filter_citations(["DOC-00122", "DOC-99999"], hits)
    assert kept == ["DOC-00122"]


def test_extract_document_ids_order() -> None:
    assert extract_document_ids("see DOC-00002 and doc-00001 and DOC-00002") == [
        "DOC-00002",
        "DOC-00001",
    ]


def test_parse_model_json_abstains_without_allowed_citation() -> None:
    hits = [{"document_id": "DOC-00122", "text": "flood"}]
    parsed = parse_model_json(
        '{"abstain": false, "answer": "We deny", "citations": ["DOC-99999"]}',
        hits,
    )
    assert parsed["abstained"] is True
    assert parsed["citations"] == []


def test_parse_model_json_keeps_allowed_citation() -> None:
    hits = [{"document_id": "DOC-00122", "text": "flood"}]
    parsed = parse_model_json(
        '{"abstain": false, "answer": "Position is X [DOC-00122]", '
        '"citations": ["DOC-00122"]}',
        hits,
    )
    assert parsed["abstained"] is False
    assert parsed["citations"] == ["DOC-00122"]


def test_extractive_cites_retrieved_only() -> None:
    hits = [
        {
            "document_id": "DOC-00122",
            "title": "Note",
            "text": "The firm denied liability for flooding.",
        }
    ]
    out = extractive_answer("what was our position", hits)
    assert out["abstained"] is False
    assert out["citations"] == ["DOC-00122"]
    assert "DOC-00122" in out["answer"]


def test_extractive_abstains_on_empty_hits() -> None:
    out = extractive_answer("anything", [])
    assert out["abstained"] is True
    assert out["reason"] == "no_evidence"


def test_groq_abstain_falls_back_to_extractive(monkeypatch) -> None:
    hits = [
        {
            "document_id": "DOC-03076",
            "title": "MSEDCL note",
            "text": "Floods were treated as force majeure in Appeal 163 of 2018.",
        }
    ]
    monkeypatch.setattr("app.answers.generate.settings.groq_api_key", "test-key")
    monkeypatch.setattr(
        "app.answers.generate.groq_complete",
        lambda *_args, **_kwargs: '{"abstain": true, "answer": "", "citations": []}',
    )
    from app.answers.generate import _generate

    out = _generate("groq", "Has MSEDCL argued floods?", hits)
    assert out["abstained"] is False
    assert out["provider"] == "extractive_after_groq_abstain"
    assert "DOC-03076" in out["citations"]


class _EmptyConn:
    pass


def test_answer_question_empty_query_abstains(monkeypatch) -> None:
    def _no_retrieve(*_args, **_kwargs):
        raise AssertionError("retrieve must not run on empty query")

    monkeypatch.setattr("app.answers.generate.retrieve", _no_retrieve)
    out = answer_question(_EmptyConn(), "   ", member_id="MEM-00001")
    assert out["abstained"] is True
    assert out["hits"] == []


def test_answer_question_abstains_when_named_matter_missing(monkeypatch) -> None:
    def _other_matter(*_args, **_kwargs):
        return (
            [
                {
                    "document_id": "DOC-00999",
                    "matter_id": "MTR-2019-00001",
                    "title": "Unrelated",
                    "text": "noise",
                }
            ],
            {},
        )

    monkeypatch.setattr("app.answers.generate.retrieve", _other_matter)
    out = answer_question(
        _EmptyConn(),
        "What is in MTR-2020-00004?",
        member_id="MEM-00099",
        provider="extractive",
    )
    assert out["abstained"] is True
    assert out["hits"] == []
    assert out["citations"] == []


# ── Ask: a checker that fails on part of an answer must not produce an answer that contradicts itself ──

def _grounded(*, kept: int = 0, unsupported: int = 0, unchecked: int = 0, text: str = ""):
    from app.grounding.compose import Grounded
    from app.grounding.verify import SUPPORTED, UNSUPPORTED, Claim

    claims = [Claim(f"supported {i}", support=SUPPORTED) for i in range(kept)]
    claims += [Claim(f"unsupported {i}", support=UNSUPPORTED, reason="no source") for i in range(unsupported)]
    claims += [Claim(f"unchecked {i}", support=UNSUPPORTED, reason="not verified") for i in range(unchecked)]
    removed = [{"text": f"unsupported {i}", "verdict": "unsupported", "reason": "no source"} for i in range(unsupported)]
    return Grounded(text=text, citations=[], claims=claims, removed=removed, unchecked=unchecked)


def _ground_with(monkeypatch, key, body) -> dict:
    from types import SimpleNamespace

    from app.km import answer as km_answer

    monkeypatch.setattr("app.grounding.verifier_llms", lambda: [lambda _m: ""])
    results = iter([key, body])  # _ground runs the key finding first, then the body
    monkeypatch.setattr("app.grounding.ground_answer", lambda *_a, **_k: next(results))
    g = SimpleNamespace(passages=[], cards=[], people=[], panel_people=lambda: [], timings={}, check_holding=False)
    base = {"answer": "body", "key_finding": "key", "status": "answered", "abstained": False}
    km_answer._ground(g, base, None)
    return base


def test_a_confirmed_summary_over_a_body_the_checker_could_not_check_is_marked_incomplete(monkeypatch):
    """The saved answer that read "In short …" and then "the records do not contain a supported answer"."""
    base = _ground_with(monkeypatch, _grounded(kept=1, text="The relief is a declaration and damages."),
                        _grounded(unchecked=8))
    assert base["answer"] == "" and "do not contain" not in base["answer"]
    assert base["status"] == "answered" and base["abstained"] is False
    assert base["grounding"]["incomplete"] is True and base["grounding"]["unverified"] == 8
    assert base["grounding"]["removed"] == 0


def test_a_confirmed_summary_over_a_body_the_sources_do_not_support_does_not_claim_the_records_are_empty(monkeypatch):
    base = _ground_with(monkeypatch, _grounded(kept=1, text="Only this is confirmed."), _grounded(unsupported=3))
    assert base["answer"] == ""
    assert base["status"] == "answered" and base["grounding"]["removed"] == 3
    assert not base["grounding"].get("incomplete")


def test_nothing_confirmed_and_some_never_checked_is_a_checker_problem_not_a_records_problem(monkeypatch):
    base = _ground_with(monkeypatch, _grounded(unchecked=1), _grounded(unsupported=2, unchecked=3))
    assert base["reason"] == "verifier_unavailable" and base["status"] == "unverified" and base["abstained"] is True
    assert "could not be checked" in base["answer"]


def test_nothing_confirmed_and_all_of_it_ruled_unsupported_says_the_records_do_not_support_it(monkeypatch):
    base = _ground_with(monkeypatch, _grounded(unsupported=1), _grounded(unsupported=4))
    assert base["reason"] == "not_supported_by_sources" and base["status"] == "insufficient"
