"""Plan 40 E3b: mechanical edits carried out by code after one classifying call; judgement goes to the engine."""
from __future__ import annotations

import json

from app.editing import structured
from app.editing.engine import apply_plan

PARAS = ["1.1 Acme Holdings Limited (\"Acme Holdings\") supplies the Services.",
         "7.2 Payment is due within 30 days.",
         "7.3 Acme Holdings may audit the records.",
         "8.1 Notices must be in writing."]


def ops(it):
    return structured.structured_ops(PARAS, it)


def test_rename_carries_the_short_form_derived_by_code():
    out = apply_plan(PARAS, ops({"kind": "rename", "find": "Acme Holdings Limited", "replace": "Zenith Group Limited"}))
    assert out[0] == '1.1 Zenith Group Limited ("Zenith Group") supplies the Services.'
    assert out[2] == "7.3 Zenith Group may audit the records."


def test_replace_in_clause_touches_only_that_clause_and_whole_words():
    out = apply_plan(PARAS, ops({"kind": "replace_in_clause", "clause": "7.2", "find": "30 days", "replace": "45 days"}))
    assert out[1] == "7.2 Payment is due within 45 days." and out[2:] == PARAS[2:]


def test_delete_and_insert_after_a_clause():
    assert apply_plan(PARAS, ops({"kind": "delete_clause", "clause": "7.3"})) == [PARAS[0], PARAS[1], PARAS[3]]
    out = apply_plan(PARAS, ops({"kind": "insert_after_clause", "clause": "8.1", "text": "8.2 Email counts."}))
    assert out[-1] == "8.2 Email counts."


def test_judgement_missing_or_ambiguous_clause_goes_to_the_engine():
    assert ops({"kind": "judgement"}) is None
    assert ops({"kind": "delete_clause", "clause": "9.9"}) is None
    twice = PARAS + ["7.2 A second clause numbered 7.2."]
    assert structured.structured_ops(twice, {"kind": "delete_clause", "clause": "7.2"}) is None
    assert ops({"kind": "replace_in_clause", "clause": "7.2", "find": "60 days", "replace": "90 days"}) is None


def test_classify_reads_the_models_json():
    it = structured.classify("Rename X to Y", llm=lambda m: 'note {"kind": "rename", "find": "X", "replace": "Y"}')
    assert it == {"kind": "rename", "find": "X", "replace": "Y"}
    assert structured.classify("x", llm=lambda m: "not json") == {}


def test_plan_edits_uses_the_structured_path_in_production(monkeypatch):
    from app.editing import engine

    monkeypatch.setattr(structured, "classify", lambda instruction, llm=None: {
        "kind": "replace_in_clause", "clause": "7.2", "find": "30 days", "replace": "45 days"})
    plan = engine.plan_edits(PARAS, "In clause 7.2 change 30 days to 45 days")
    assert plan.ops == [{"op": "replace", "pid": 1, "text": "7.2 Payment is due within 45 days."}]
    assert plan.calls == 1 and plan.notes == ["structured edit: replace_in_clause"]
    assert json.dumps(plan.ops)
