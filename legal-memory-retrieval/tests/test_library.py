"""The Library (plan 43): prompt filling, workflow step validation and templating, and the composer's precedent anchor
and draft checks. Pure functions only; the HTTP flow is exercised live (evals/p40 notes in plan 43)."""
from __future__ import annotations

import pytest

from app.chat import composer
from app.config import settings
from app.firm import FirmError
from app.playbooks import _steps
from app.playbooks.assist import fill
from app.workflows.library_runner import _template

SRC = [composer.Source("Executed Agreement", "Executed agreement. The parties are Iris Engineering and Cormorant "
                       "Fabrication.\n\nSchedule Z34 — Operative terms\n\nCure period is 36 business days from notice "
                       "receipt.\n\nThe notification channel is matter-portal-127."),
       composer.Source("Unexecuted Negotiation Draft", "Unexecuted draft. Cure period is 27 business days from notice receipt.")]
REQ = ("Draft a short agreement provision in Word using the executed Cure clause as precedent. For Iris Engineering and "
       "Cormorant Fabrication, preserve the trigger and propose the new period of 70 business days.")


def test_fill_keeps_missing_fields_visible():
    assert fill("Review {{agreement}} for the {{ side }}.", {"agreement": "the MSA"}) == "Review the MSA for the [side]."
    assert fill("{{docs}}", {"docs": ["A", "B"]}) == "A, B"


def test_steps_validation():
    ok = _steps([{"type": "search", "title": "Read"}, {"type": "skill", "title": "Apply", "instruction": "x",
                                                         "playbook_id": "PBK-1"}, {"type": "review"}])
    assert [s["type"] for s in ok] == ["search", "skill", "review"] and ok[2]["title"] == "Review"
    with pytest.raises(FirmError):
        _steps([{"type": "analyze", "title": "No instruction"}])
    with pytest.raises(FirmError):
        _steps([{"type": "skill", "instruction": "x"}])          # no skill chosen
    with pytest.raises(FirmError):
        _steps([{"type": "shell"}])


def test_template_fills_only_declared_inputs():
    t = _template("Review {{agreement}} {{unknown}} {% for x in y %}", {"agreement"})
    assert "inputs.get('agreement'" in t
    assert "{% raw %}" in t and "{{unknown}}" in t           # kept literally, never executed
    from jinja2.sandbox import SandboxedEnvironment
    out = SandboxedEnvironment().from_string(t).render(inputs={"agreement": "the MSA"})
    assert out == "Review the MSA {{unknown}} {% for x in y %}"


def test_precedent_sentence_comes_from_the_executed_document():
    assert composer.precedent_sentences(REQ, SRC) == ["Cure period is 36 business days from notice receipt."]


def test_added_wording_flags_new_duties_not_the_brief():
    anchor = composer.precedent_sentences(REQ, SRC)
    good = "Between Iris Engineering and Cormorant Fabrication, the cure period is 70 business days from notice receipt."
    bad = ("If Iris Engineering fails to perform any obligation, the other party may give notice through the portal. "
           "The failing party shall have 70 business days to cure.")
    assert composer.added_wording(good, REQ, anchor) == []
    assert {"fails", "perform", "obligation"} <= set(composer.added_wording(bad, REQ, anchor))


def test_v2_checks(monkeypatch):
    monkeypatch.setattr(settings, "chat_composer_contracts_v2", True)
    need = composer.brief_slots(REQ)
    heading_only = "```draft\nCure — Iris Engineering / Cormorant Fabrication\nCure period is 70 business days from notice receipt.\n```"
    assert any("provision sentence itself" in p for p in composer._anchor_problems(heading_only, REQ, "draft_precedent", [], need))
    cited = "```draft\nDear X, see invoice INV-1 [Payment and Delivery Record — A / B]. Reply by [Response Date].\n```"
    req = "Draft a letter. Leave [Response Date] open."
    assert any("citations out of the draft" in p for p in composer._anchor_problems(cited, req, "draft_new", [], []))
    assert composer._superseded_cited("Follows [Unexecuted Negotiation Draft]", SRC, "draft_precedent")
    assert not composer._superseded_cited("Follows [Executed Agreement, Schedule Z34]", SRC, "draft_precedent")
