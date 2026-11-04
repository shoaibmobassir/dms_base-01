"""The Assistant works out scope, mode and forum before answering (plan 38, phase 2).

Runs against the seeded Harbour firm. The planner's accuracy is measured by evals/turn_plan_eval.py; these tests pin
the behaviour that must never change: walls hold, a lawyer's choice wins and stays, an unclear matter is asked about.
"""
from __future__ import annotations

import json

import pytest

from app.api.routers import chat_router
from app.chat.turn_plan import classify_wording, forum_in_text, plan_turn
from app.db.connection import connect
from tests.conftest import Wall, as_member

LOTUS = "MTR-1927-00010"


def _plan(question: str, member: str = "MEM-00001", **kw):
    with connect() as conn:
        return plan_turn(conn, question, member_id=member, classifier=None, **kw)


def test_a_case_named_in_the_question_scopes_the_turn(seeded):
    plan = _plan("Should we appeal the Lotus judgment?")
    assert plan.scope.kind == "matter" and plan.scope.matter_ids == [LOTUS]
    assert plan.scope.confidence == "high" and plan.scope.source == "text"
    assert plan.mode.value == "reason"
    assert plan.forum.legal_system == "international" and plan.forum.source == "matter"
    assert plan.matter == {"matter_id": LOTUS, "matter_code": "PIL/HAG/0010/1927", "title": plan.scope.matters[0]["title"]}


def test_one_case_held_as_several_matters_is_scoped_as_one(seeded):
    plan = _plan("Summarise the Chorzow Factory judgment on reparation")
    assert plan.scope.kind == "matter" and len(plan.scope.matter_ids) == 5
    assert all(m["title"].startswith("Chorzow Factory") for m in plan.scope.matters)


def test_an_unclear_name_is_asked_about_not_guessed(seeded):
    plan = _plan("Summarise the Polish case")
    assert plan.ask and plan.scope.confidence == "low" and plan.scope.matter_ids == []
    options = [o for o in plan.ask["options"] if o["kind"] == "matter"]
    assert len(options) >= 2 and plan.ask["options"][-1]["kind"] == "firm"


def test_a_legal_term_shared_with_one_matter_does_not_narrow_the_search(seeded):
    plan = _plan("What is the law on force majeure under the Electricity Act?")
    assert plan.scope.kind == "firm"
    assert plan.mode.value == "research" and plan.forum.legal_system == "india"


def test_restricted_matters_never_appear_in_any_plan(walls: list[Wall]):
    """Named by title, by code, as the conversation's matter, or carried from an earlier turn: an outsider's plan
    never contains a walled matter's id, code or title, nor offers it as a choice."""
    assert walls
    for w in walls:
        short = w.title.split(" — ")[0]
        attempts = [
            dict(question=f"Summarise the {short} matter"),
            dict(question=f"What is in {w.matter_code}?"),
            dict(question=f"who led our work on {w.title}?"),
            dict(question="What did the court decide?", conversation_matter=w.matter_id),
            dict(question="And the relief sought?",
                 previous={"scope": {"kind": "matter", "matter_ids": [w.matter_id], "source": "resolver"}}),
        ]
        for attempt in attempts:
            event = json.dumps(_plan(member=w.outsider, **attempt).to_event())
            for secret in (w.matter_id, w.matter_code, short):
                assert secret not in event, (w.matter_id, attempt)


def test_wording_sets_mode_deliverable_and_forum():
    assert classify_wording("Review the attached SPA and redline the indemnity")[0].value == "review"
    assert classify_wording("Review the attached SPA and redline the indemnity")[1].value == "edits"
    assert classify_wording("Is resolution 1373 binding?")[0].value == "research"
    assert classify_wording("Assess the risk that the tribunal declines jurisdiction")[0].value == "reason"
    assert classify_wording("who led our work on Interpretation Memel Statute?")[0].value == "cite"
    assert classify_wording("Prepare a chronology as a table")[1].value == "table"
    assert forum_in_text("Can APTEL condone the delay?").legal_system == "india"
    assert forum_in_text("Which paragraph of resolution 242 (1967) refers to withdrawal?").legal_system == "international"
    assert forum_in_text("What happened at closing?") is None


# --- through the API -------------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _fresh_rate_limit():
    """These tests send many chat messages as one member: each starts with the per-minute allowance unused."""
    from app.resilience.rate_limit import reset_for_tests

    reset_for_tests()


@pytest.fixture
def agent_calls(monkeypatch):
    """Replace the model loop: record what each turn was given, answer with a fixed line."""
    calls: list[dict] = []

    def fake_agent(conn, user_message, history, doc_index, model=None, **kw):
        calls.append({"message": user_message, "documents": len(doc_index), **kw})
        yield chat_router.sse_event("text_delta", {"text": "Answer."})
        return {"full_text": "Answer.", "events": [], "citations": []}

    monkeypatch.setattr(chat_router, "run_chat_agent", fake_agent)
    monkeypatch.setattr(chat_router, "generate_chat_title", lambda text: "Test")
    return calls


def _send(client, session_id: str, member: str, content: str, plan: dict | None = None) -> list[dict]:
    body = {"content": content, **({"plan": plan} if plan else {})}
    resp = client.post(f"/api/chat/sessions/{session_id}/messages", json=body, headers=as_member(member))
    assert resp.status_code == 200, resp.text
    return [json.loads(line[6:]) for line in resp.text.splitlines()
            if line.startswith("data: ") and line[6:].strip() not in ("", "[DONE]")]


@pytest.fixture
def session(client, seeded):
    made = client.post("/api/chat/sessions", json={}, headers=as_member("MEM-00001")).json()
    yield made["id"]
    client.delete(f"/api/chat/sessions/{made['id']}", headers=as_member("MEM-00001"))


def test_the_plan_is_the_first_event_and_is_saved_with_the_answer(client, session, agent_calls):
    events = _send(client, session, "MEM-00001", "Should we appeal the Lotus judgment?")
    assert [e["type"] for e in events[:2]] == ["session_id", "turn_plan"]
    assert events[1]["scope"]["matter_ids"] == [LOTUS]
    assert agent_calls[0]["mode"] == "reason" and agent_calls[0]["matter"]["matter_id"] == LOTUS
    saved = client.get(f"/api/chat/sessions/{session}", headers=as_member("MEM-00001")).json()
    answer = [m for m in saved["messages"] if m["role"] == "assistant"][-1]
    assert answer["events"][0]["type"] == "turn_plan"


def test_a_follow_up_keeps_the_earlier_matter(client, session, agent_calls):
    _send(client, session, "MEM-00001", "Should we appeal the Lotus judgment?")
    events = _send(client, session, "MEM-00001", "What are the chances of success?")
    plan = events[1]
    assert plan["scope"]["matter_ids"] == [LOTUS] and plan["scope"]["source"] == "earlier_turn"
    assert plan["scope"]["confidence"] == "medium"
    assert agent_calls[-1]["matter"]["matter_id"] == LOTUS


def test_an_unclear_matter_is_asked_about_and_nothing_is_answered(client, session, agent_calls):
    events = _send(client, session, "MEM-00001", "Summarise the Polish case")
    assert events[1]["ask"]["question"] == "Which matter do you mean?"
    assert "".join(e.get("text", "") for e in events if e["type"] == "text_delta") == "Which matter do you mean?"
    assert agent_calls == []


def test_a_chip_the_lawyer_changes_stays_until_set_back_to_auto(client, session, agent_calls):
    _send(client, session, "MEM-00001", "Should we appeal the Lotus judgment?",
          plan={"mode": "review", "scope": {"kind": "firm"}, "forum": "india"})
    stored = client.get(f"/api/chat/sessions/{session}", headers=as_member("MEM-00001")).json()
    assert stored["session"]["plan_choices"] == {"mode": "review", "scope": {"kind": "firm", "value": None}, "forum": "india"}
    assert agent_calls[-1]["mode"] == "review" and agent_calls[-1]["matter"] is None

    plan = _send(client, session, "MEM-00001", "And the Wimbledon judgment?")[1]  # no chips sent: they stay
    assert plan["mode"]["source"] == "lawyer" and plan["scope"]["kind"] == "firm"
    assert plan["forum"]["legal_system"] == "india"

    plan = _send(client, session, "MEM-00001", "Should we appeal the Wimbledon judgment?",
                 plan={"mode": "auto", "scope": {"kind": "auto"}, "forum": "auto"})[1]
    assert plan["mode"] == {"value": "reason", "confidence": "high", "source": "text", "why": plan["mode"]["why"]}
    assert plan["scope"]["matter_ids"] == ["MTR-1923-00001"]
    assert client.get(f"/api/chat/sessions/{session}", headers=as_member("MEM-00001")).json()["session"]["plan_choices"] == {}


def test_a_matter_chosen_on_the_chip_becomes_the_conversation_matter(client, session, agent_calls):
    _send(client, session, "MEM-00001", "What happened?", plan={"scope": {"kind": "matter", "value": LOTUS}})
    stored = client.get(f"/api/chat/sessions/{session}", headers=as_member("MEM-00001")).json()
    assert stored["session"]["matter_id"] == LOTUS
    assert agent_calls[-1]["matter"]["matter_id"] == LOTUS


def test_a_walled_matter_cannot_be_chosen_on_the_chip(client, walls: list[Wall], agent_calls):
    w = walls[0]
    made = client.post("/api/chat/sessions", json={}, headers=as_member(w.outsider)).json()
    try:
        resp = client.post(f"/api/chat/sessions/{made['id']}/messages", headers=as_member(w.outsider),
                           json={"content": "Summarise", "plan": {"scope": {"kind": "matter", "value": w.matter_id}}})
        assert resp.status_code == 404
        assert agent_calls == []
    finally:
        client.delete(f"/api/chat/sessions/{made['id']}", headers=as_member(w.outsider))


def test_preview_shows_the_plan_without_changing_anything(client, session):
    plan = client.post("/api/chat/plan", json={"content": "Quote the operative paragraph of the Lotus judgment",
                                               "session_id": session}, headers=as_member("MEM-00001")).json()
    assert plan["type"] == "turn_plan" and plan["mode"]["value"] == "cite"
    assert plan["scope"]["matter_ids"] == [LOTUS]
    stored = client.get(f"/api/chat/sessions/{session}", headers=as_member("MEM-00001")).json()
    assert stored["messages"] == [] and stored["session"]["plan_choices"] == {}
