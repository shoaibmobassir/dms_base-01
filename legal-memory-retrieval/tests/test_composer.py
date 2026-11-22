"""Plan 41 composer (design A5): the code checks, brief elements and how a written answer becomes product events.
No model or database: the model calls are replaced."""
from __future__ import annotations

from app.chat import composer
from app.chat.composer import Source

AGREEMENT = Source("Executed Agreement — Orchid migration",
                   "Clause 4.1 Acceptance occurs 30 calendar days from system delivery. Schedule Z11 sets the fees.")
DRAFT = Source("Unexecuted Negotiation Draft — Orchid migration",
               "Clause 4.1 Acceptance occurs 45 calendar days from system delivery.")
REQ = ("Draft a short agreement clause. For Orchid Mobility and Ibis Systems, set Acceptance at 47 calendar days "
       "from system delivery. Preserve the unresolved [Effective Date]. Add no ancillary rights.")


def test_brief_slots_reads_names_figures_trigger_and_placeholders():
    slots = composer.brief_slots(REQ)
    assert "Orchid Mobility" in slots and "Ibis Systems" in slots
    assert "47 calendar days from system delivery" in slots and "[Effective Date]" in slots   # period + trigger: one


def test_brief_slots_skip_the_figure_being_replaced():
    assert "30 calendar days" not in composer.brief_slots("Replace 30 calendar days with 47 calendar days.")


def test_clean_draft_passes():
    text = ("```draft\nOrchid Mobility and Ibis Systems agree that Acceptance occurs 47 calendar days from system "
            "delivery, with effect from [Effective Date].\n```")
    assert composer.check(text, REQ, [AGREEMENT, DRAFT], composer.brief_slots(REQ)) == []


def test_checks_find_invented_terms_figures_superseded_and_missing_elements():
    text = ("```draft\nOrchid Mobility shall accept within 45 calendar days. This clause is governed by English law. "
            "Fees are INR 99,000.\n```")
    problems = " ".join(composer.check(text, REQ, [AGREEMENT, DRAFT], composer.brief_slots(REQ)))
    assert "Ibis Systems" in problems and "[Effective Date]" in problems
    assert "governing law" in problems
    assert "99,000" in problems
    assert "superseded" in problems


def test_negated_term_is_not_invented():
    assert composer.invented_terms("Governing law: not stated in the agreement.", "Triage it", [AGREEMENT]) == []


def test_quotes_must_be_word_for_word_and_citations_outside():
    good = '"Acceptance occurs 30 calendar days from system delivery." [Executed Agreement — Orchid migration, Clause 4.1]'
    assert composer.check(good, "Quote clause 4.1", [AGREEMENT], []) == []
    bad = '"Acceptance happens thirty days after the system is delivered to the client."'
    assert any("word for word" in p for p in composer.check(bad, "Quote clause 4.1", [AGREEMENT], []))
    inside = '"Acceptance occurs 30 calendar days from system delivery [Executed Agreement]."'
    assert any("inside a quotation" in p for p in composer.check(inside, "Quote clause 4.1", [AGREEMENT], []))


def test_edit_before_must_be_copied_and_chatter_is_flagged_but_titles_are_not():
    review_copy = Source("Executed Agreement - Review Copy — Orchid", AGREEMENT.text)
    text = ("Per [Executed Agreement - Review Copy — Orchid]:\n```edit\nDocument: Executed Agreement - Review Copy — Orchid\n"
            "Before: Acceptance occurs 30 calendar days from system delivery.\n"
            "After: Acceptance occurs 47 calendar days from system delivery.\n```")
    assert composer.check(text, "Change 30 calendar days to 47 calendar days", [review_copy], []) == []
    wrong = text.replace("Before: Acceptance occurs", "Before: Acceptance happens")
    assert any("Before line" in p for p in composer.check(wrong, "Change it", [review_copy], []))
    assert any("app" in p for p in composer.check("Accept the edit cards above.", "Change it", [review_copy], []))


def test_compose_repairs_once_and_records_both_results(monkeypatch):
    replies = iter([
        "```draft\nOrchid Mobility shall accept within 47 calendar days from system delivery. Governed by English law.\n```",
        "```draft\nOrchid Mobility and Ibis Systems: Acceptance occurs 47 calendar days from system delivery, "
        "from [Effective Date].\n```",
    ])
    sent = []

    def fake(messages, **kw):
        sent.append((messages, kw))
        return {"content": next(replies), "model": kw["model"], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}

    monkeypatch.setattr(composer, "chat_complete", fake)
    out = composer.compose(REQ, [AGREEMENT, DRAFT], "draft_new")
    assert out.repaired and out.problems_first and out.problems_after == []
    assert "Ibis Systems" in out.text
    assert len(sent) == 2 and sent[1][0][-1]["content"].startswith(composer.REPAIR)
    assert sent[0][1]["max_tokens"] <= 2000
    trace = out.trace()
    assert trace["type"] == "composer" and [c["step"] for c in trace["calls"]] == ["write", "repair"]


def test_route_falls_back_to_answer_on_unknown_intent(monkeypatch):
    monkeypatch.setattr(composer, "chat_complete", lambda m, **k: {"content": '{"intent": "poem"}'})
    assert composer.route("Hello")[0] == "answer"
    monkeypatch.setattr(composer, "chat_complete", lambda m, **k: {"content": '{"intent": "edit"}'})
    assert composer.route("Change clause 4")[0] == "edit"


def test_events_helpers():
    text = ('Acceptance is "Acceptance occurs 30 calendar days from system delivery." '
            '[Executed Agreement — Orchid migration, Clause 4.1]\n\n```edit\nDocument: x\nBefore: a b\nAfter: a c\n```'
            "\n\n```draft\nLine one.\n```")
    assert composer.cited_sources(text, [AGREEMENT, DRAFT]) == [(0, "Clause 4.1")]
    assert composer.edits(text) == [{"document": "x", "before": "a b", "after": "a c"}]
    shown = composer.for_display(text)
    assert "```" not in shown and "> Line one." in shown
    assert "**Proposed edit to x**" in shown and "> Before: a b" in shown and "> After: a c" in shown
    assert composer.wants_word_file("Draft a clause as a Word document.")
    assert not composer.wants_word_file("Draft a clause.")


def test_a_draft_with_an_edit_block_is_sent_back_and_the_edit_is_not_shown():
    text = ("```draft\nOrchid Mobility and Ibis Systems: Acceptance occurs 47 calendar days from system delivery, "
            "from [Effective Date].\n```\n```edit\nDocument: x\nBefore: Acceptance occurs 30 calendar days from system delivery.\n"
            "After: Acceptance occurs 47 calendar days from system delivery.\n```")
    problems = composer.check(text, REQ, [AGREEMENT, DRAFT], composer.brief_slots(REQ), intent="draft_new")
    assert any("not changes to the documents" in p for p in problems)
    assert "Before:" not in composer.for_display(text, "draft_new")

