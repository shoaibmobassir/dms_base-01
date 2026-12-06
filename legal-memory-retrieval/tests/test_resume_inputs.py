"""A clarifying question continues the same answer (plan 38, phase 3).

The model is scripted: it asks, the lawyer answers through /inputs, and the answer carries on in the same assistant
message with everything it had already read. Nothing is read twice; a question can be answered once; documents the
lawyer cannot open cannot be given as answers.
"""
from __future__ import annotations

import json

import pytest

from app.api.routers import chat_router
from app.chat import agent
from app.db.connection import connect
from tests.conftest import Wall, as_member

ME = "MEM-00001"
ITEMS = [
    {"id": "party", "kind": "choice", "question": "Which party do we act for?",
     "options": [{"value": "Buyer"}, {"value": "Seller"}]},
    {"id": "agreement", "kind": "documents", "question": "Which agreement should I use?"},
]


def _call(cid: str, name: str, **args) -> dict:
    return {"id": cid, "function": {"name": name, "arguments": json.dumps(args)}}


class Model:
    """Plays the model: each call returns the next scripted reply and keeps the messages it was sent."""

    def __init__(self, replies: list[dict]):
        self.replies = list(replies)
        self.seen: list[list[dict]] = []

    def __call__(self, messages, tools, model=None):
        self.seen.append(json.loads(json.dumps(messages, default=str)))
        return self.replies.pop(0)


@pytest.fixture(autouse=True)
def _fresh_rate_limit():
    """These tests send many chat messages as one member: each starts with the per-minute allowance unused."""
    from app.resilience.rate_limit import reset_for_tests

    reset_for_tests()


@pytest.fixture
def lotus_document(seeded) -> dict:
    with connect() as conn:
        return dict(conn.execute("SELECT document_id, title FROM documents WHERE matter_id = 'MTR-1927-00010' "
                                 "ORDER BY document_id LIMIT 1").fetchone())


@pytest.fixture
def session(client, seeded, monkeypatch):
    monkeypatch.setattr(agent.settings, "grounding_enabled", False)
    monkeypatch.setattr(chat_router, "generate_chat_title", lambda text: "Test")
    made = client.post("/api/chat/sessions", json={}, headers=as_member(ME)).json()
    yield made["id"]
    client.delete(f"/api/chat/sessions/{made['id']}", headers=as_member(ME))


def _events(resp) -> list[dict]:
    assert resp.status_code == 200, resp.text
    return [json.loads(line[6:]) for line in resp.text.splitlines()
            if line.startswith("data: ") and line[6:].strip() not in ("", "[DONE]")]


def _thread(client, session: str) -> list[dict]:
    return client.get(f"/api/chat/sessions/{session}", headers=as_member(ME)).json()["messages"]


def _pause(client, session: str, monkeypatch, model: Model) -> str:
    monkeypatch.setattr(agent, "_call_llm", model)
    events = _events(client.post(f"/api/chat/sessions/{session}/messages", headers=as_member(ME),
                                 json={"content": "Draft the notice under the agreement"}))
    assert any(e["type"] == "ask_inputs" for e in events)
    answer = _thread(client, session)[-1]
    assert answer["role"] == "assistant" and answer["resumable"] is True
    return answer["id"]


def test_answers_continue_the_same_answer_without_reading_again(client, session, monkeypatch, lotus_document):
    doc = lotus_document
    model = Model([
        {"content": "Let me read the outline first.", "tool_calls": [_call("c1", "fetch_documents", document_ids=[doc["document_id"]])]},
        {"content": "", "tool_calls": [_call("c2", "ask_inputs", items=ITEMS)]},
        {"content": "We act for the Buyer, so the notice goes to the Seller.", "tool_calls": []},
    ])
    paused = _pause(client, session, monkeypatch, model)
    assert len(model.seen) == 2

    resp = client.post(f"/api/chat/sessions/{session}/messages/{paused}/inputs", headers=as_member(ME),
                       json={"answers": {"party": "Buyer", "agreement": [doc["document_id"]]}})
    events = _events(resp)
    assert events[0]["assistant_message_id"] == paused
    assert events[1]["type"] == "inputs_answered"

    # The model continued from its own messages: the earlier read is there, and its question got the answers.
    resumed = model.seen[2]
    assert any(m.get("role") == "tool" and m.get("tool_call_id") == "c1" for m in resumed)
    reply = [m for m in resumed if m.get("role") == "tool" and m.get("tool_call_id") == "c2"][0]
    answers = json.loads(reply["content"])["answers"]
    assert answers[0]["answer"] == "Buyer"
    assert answers[1]["answer"][0]["title"] == doc["title"]
    assert not [e for e in events if e.get("tool") == "fetch_documents"], "nothing is read twice"

    thread = _thread(client, session)
    assert [m["role"] for m in thread] == ["user", "assistant"]  # one answer, both halves
    answer = thread[-1]
    assert answer["id"] == paused and answer["resumable"] is False
    # Narration written before a tool call is a step of the same answer, not its text (plan 48).
    assert answer["content"].strip() == "We act for the Buyer, so the notice goes to the Seller."
    kinds = [e["type"] for e in answer["events"]]
    notes = [e.get("text") for e in answer["events"] if e["type"] == "reasoning"]
    assert "Let me read the outline first." in notes
    assert kinds.index("reasoning") < kinds.index("ask_inputs") < kinds.index("inputs_answered") < len(kinds) - 1


def test_a_question_can_be_answered_once(client, session, monkeypatch, lotus_document):
    model = Model([{"content": "", "tool_calls": [_call("c1", "ask_inputs", items=ITEMS)]},
                   {"content": "Done.", "tool_calls": []}])
    paused = _pause(client, session, monkeypatch, model)
    body = {"answers": {"party": "Seller", "agreement": [lotus_document["document_id"]]}}
    url = f"/api/chat/sessions/{session}/messages/{paused}/inputs"
    _events(client.post(url, headers=as_member(ME), json=body))
    again = client.post(url, headers=as_member(ME), json=body)
    assert again.status_code == 409


def test_answers_are_checked_before_anything_continues(client, session, monkeypatch, lotus_document, walls: list[Wall]):
    model = Model([{"content": "", "tool_calls": [_call("c1", "ask_inputs", items=ITEMS)]},
                   {"content": "Done.", "tool_calls": []}])
    paused = _pause(client, session, monkeypatch, model)
    url = f"/api/chat/sessions/{session}/messages/{paused}/inputs"
    doc = lotus_document["document_id"]
    bad = [
        ({"party": "Buyer", "agreement": [doc], "extra": "x"}, 422),   # not a question that was asked
        ({"party": "Buyer"}, 422),                                      # unanswered
        ({"party": "Landlord", "agreement": [doc]}, 422),               # not an offered choice
        ({"party": "Buyer", "agreement": ["DOC-NOPE"]}, 404),           # no such document
    ]
    with connect() as conn:
        hidden = [w for w in walls if w.document_id and not conn.execute(
            "SELECT 1 FROM permissions WHERE matter_id = %s AND %s = ANY(allowed_members)", (w.matter_id, ME)).fetchone()]
    assert hidden, "the seed has walled documents this member cannot open"
    bad.append(({"party": "Buyer", "agreement": [hidden[0].document_id]}, 404))  # walled: same as missing
    for answers, status in bad:
        resp = client.post(url, headers=as_member(ME), json={"answers": answers})
        assert resp.status_code == status, (answers, resp.text)
    # None of the refusals used up the question.
    assert _thread(client, session)[-1]["resumable"] is True
    _events(client.post(url, headers=as_member(ME), json={"answers": {"party": "Buyer", "agreement": [doc]}}))


def test_a_newer_message_means_the_answers_go_as_a_message(client, session, monkeypatch, lotus_document):
    model = Model([
        {"content": "", "tool_calls": [_call("c1", "ask_inputs", items=ITEMS)]},
        {"content": "A new question, answered.", "tool_calls": []},
    ])
    paused = _pause(client, session, monkeypatch, model)
    _events(client.post(f"/api/chat/sessions/{session}/messages", headers=as_member(ME),
                        json={"content": "Never mind, what is the Lotus case about?"}))
    resp = client.post(f"/api/chat/sessions/{session}/messages/{paused}/inputs", headers=as_member(ME),
                       json={"answers": {"party": "Buyer", "agreement": [lotus_document["document_id"]]}})
    assert resp.status_code == 409


def test_someone_else_cannot_answer(client, session, monkeypatch, lotus_document):
    model = Model([{"content": "", "tool_calls": [_call("c1", "ask_inputs", items=ITEMS)]}])
    paused = _pause(client, session, monkeypatch, model)
    resp = client.post(f"/api/chat/sessions/{session}/messages/{paused}/inputs", headers=as_member("MEM-00002"),
                       json={"answers": {"party": "Buyer", "agreement": [lotus_document["document_id"]]}})
    assert resp.status_code == 404
    assert _thread(client, session)[-1]["resumable"] is True


def test_a_pause_too_large_to_keep_falls_back_to_a_new_message(monkeypatch):
    from app.chat.tools.document_tools import DocEntry

    monkeypatch.setattr(agent, "RESUME_STATE_MAX_BYTES", 100)
    index = {"doc-0": DocEntry("doc-0", "DOC-1", "a.docx")}
    assert agent.pause_state([{"role": "system", "content": "x" * 200}], [], "c1", "n", index, {}, [], "", [], {}) is None
    monkeypatch.setattr(agent, "RESUME_STATE_MAX_BYTES", 100_000)
    state = agent.pause_state([], ["c9"], "c1", "n", index, {}, [], "", [], {})
    assert state["messages"][-1]["tool_call_id"] == "c9"  # a call the model asked for but was not run gets a reply
    assert agent.index_from_state(state)["doc-0"].document_id == "DOC-1"
