"""Search mode inside a conversation: memory for follow-ups, suggested follow-ups, and the same walls as Ask."""
from __future__ import annotations

import json
import uuid

import pytest

from app.chat.models import ChatMessage, MessageRole
from app.config import settings
from app.db.connection import connect
from app.km import conversation
from app.km.answer import _RELATIVE_TO_TODAY, _SECOND_QUESTION
from tests.conftest import Wall, as_member

MATTER = {"matter_id": "MTR-1", "matter_code": "REG/1", "title": "Fjordwind inquiry"}


def _message(role: str, content: str = "", events: list[dict] | None = None) -> ChatMessage:
    return ChatMessage(id=str(uuid.uuid4()), session_id="s", role=MessageRole(role), content=content, events=events)


def _search_event(answer: str, matters: list[dict] | None = None, **result) -> dict:
    return {"type": "search_result", "standalone": "", "followups": [],
            "result": {"answer": answer, "key_finding": "", "status": "answered", "abstained": False,
                       "resolved_scope": {"matters": matters or []}, **result}}


@pytest.fixture
def wall():
    """A matter with a document, restricted to one member for the length of the test."""
    with connect() as conn:
        row = conn.execute(
            """SELECT m.matter_id, m.matter_code, m.title, m.client_id, p.restricted, p.allowed_members, p.denied_members,
                      (SELECT min(d.document_id) FROM documents d WHERE d.matter_id = m.matter_id) AS document_id
               FROM matters m JOIN permissions p ON p.matter_id = m.matter_id
               WHERE EXISTS (SELECT 1 FROM documents d WHERE d.matter_id = m.matter_id)
               ORDER BY m.matter_id LIMIT 1""").fetchone()
        members = [r["member_id"] for r in conn.execute("SELECT member_id FROM members ORDER BY member_id LIMIT 2")]
        if not row or len(members) < 2:
            pytest.skip("no matters with documents: load the corpus with scripts/ingest.py")
        insider, outsider = members
        conn.execute("UPDATE permissions SET restricted = true, allowed_members = %s, denied_members = '{}' "
                     "WHERE matter_id = %s", ([insider], row["matter_id"]))
        conn.commit()
    yield Wall(row["matter_id"], row["matter_code"], row["title"], row["client_id"], row["document_id"], insider, outsider)
    with connect() as conn:
        conn.execute("UPDATE permissions SET restricted = %s, allowed_members = %s, denied_members = %s WHERE matter_id = %s",
                     (row["restricted"], row["allowed_members"], row["denied_members"], row["matter_id"]))
        conn.commit()


@pytest.fixture
def model(monkeypatch):
    """The rewrite and suggestion model: replies are queued by the test, calls are recorded."""
    calls: list[str] = []
    replies: list[dict | None] = []

    def fake(system, user, timeout, max_tokens):
        calls.append(user)
        return replies.pop(0) if replies else None

    monkeypatch.setattr(conversation, "_ask_json", fake)
    return calls, replies


# ── memory ───────────────────────────────────────────────────────────────────

def test_turns_keep_questions_answers_and_the_matter():
    turns = conversation.turns_from([
        _message("user", "Who led the Fjordwind inquiry?"),
        _message("assistant", "x", [_search_event("Anya Shah led it [1] (MTR-1).", [MATTER])]),
        _message("user", "Draft a note"),
        _message("assistant", "Here is the note."),
        _message("user", "still unanswered"),
    ])
    assert [t.question for t in turns] == ["Who led the Fjordwind inquiry?", "Draft a note"]
    assert turns[0].answer == "Anya Shah led it." and turns[0].matters[0]["matter_id"] == "MTR-1"
    assert turns[1].answer == "Here is the note." and turns[1].matters == []


def test_a_withdrawn_answer_leaves_no_memory():
    event = _search_event("gone", reason="source_access_changed", abstained=True)
    assert conversation.turns_from([_message("user", "secret?"), _message("assistant", "", [event])]) == []


def test_a_first_question_is_never_rewritten(model):
    calls, _ = model
    assert conversation.rewrite("Who led it?", []) == conversation.Rewrite("Who led it?")
    assert calls == []


def test_a_follow_up_is_searched_as_a_question_that_stands_alone(model):
    calls, replies = model
    replies.append({"standalone": "Who else worked on the Fjordwind inquiry?", "uses_context": True, "same_matter": True})
    turns = [conversation.Turn("Who led the Fjordwind inquiry?", "Anya Shah.", matters=[MATTER])]
    out = conversation.rewrite("Who else worked on it?", turns)
    assert out.question == "Who else worked on the Fjordwind inquiry?" and out.used_context
    assert out.matter == MATTER
    assert "Anya Shah." in calls[0]


def test_the_matter_is_not_carried_when_the_topic_moves(model):
    _, replies = model
    replies.append({"standalone": "Have we handled other Fjordwind work?", "uses_context": True, "same_matter": False})
    out = conversation.rewrite("have we handled other work for them?",
                               [conversation.Turn("Who led the Fjordwind inquiry?", matters=[MATTER])])
    assert out.used_context and out.matter is None


def test_a_rewrite_may_not_invent_names_or_numbers(model):
    _, replies = model
    replies.append({"standalone": "Who else worked on the Acme claim of 500 crore?", "uses_context": True})
    out = conversation.rewrite("Who else worked on it?", [conversation.Turn("Who led the Fjordwind inquiry?")])
    assert "Acme" not in out.question and "500" not in out.question
    assert out.question == "Who led the Fjordwind inquiry? Follow-up: Who else worked on it?"


def test_without_the_model_a_dependent_question_keeps_the_topic(model):
    out = conversation.rewrite("and the claim amount?", [conversation.Turn("Who led the Fjordwind inquiry?")])
    assert out.used_context and "Fjordwind" in out.question


def test_without_the_model_a_new_question_is_left_alone(model):
    question = "List the open arbitration matters for Summit Holdings"
    out = conversation.rewrite(question, [conversation.Turn("Who led the Fjordwind inquiry?")])
    assert out == conversation.Rewrite(question)


def test_a_question_that_names_its_matter_needs_no_rewrite(model):
    calls, _ = model
    question = "What relief was sought in CORP/HQ/10038/2026?"
    assert conversation.rewrite(question, [conversation.Turn("Who led it?")]).question == question
    assert calls == []


def test_suggestions_stay_within_the_answer(model):
    _, replies = model
    replies.append({"questions": [
        "What are the next dates in the Fjordwind inquiry?",
        "Did Zenith Capital join the Fjordwind inquiry?",      # a name found nowhere in the answer
        "Who led the Fjordwind inquiry?",                       # the question just asked
    ]})
    result = {"status": "answered", "abstained": False, "answer": "Anya Shah led the Fjordwind inquiry.",
              "matter_cards": [{"title": "Fjordwind inquiry", "matter_code": "REG/1"}]}
    assert conversation.follow_up_ideas("Who led the Fjordwind inquiry?", result) == [
        "What are the next dates in the Fjordwind inquiry?"]


def test_nothing_is_suggested_under_an_abstention(model):
    calls, _ = model
    assert conversation.follow_up_ideas("q", {"abstained": True, "status": "not_found"}) == []
    assert calls == []


def test_second_part_of_a_question_and_relative_dates_are_recognised():
    assert _SECOND_QUESTION.search("Who led the Fjordwind inquiry, and what have we advised?")
    assert not _SECOND_QUESTION.search("Who led the Fjordwind inquiry?")
    assert not _SECOND_QUESTION.search("Who are the partners and associates on the team?")
    assert _RELATIVE_TO_TODAY.search("What are the upcoming dates?")
    assert not _RELATIVE_TO_TODAY.search("What was held on appeal?")


def test_the_assistant_searches_with_the_conversation_after_a_search(model):
    from app.api.routers.chat_router import _for_retrieval
    from app.chat.models import ChatMessageCreate, FileAttachment

    calls, replies = model
    history = [_message("user", "Who led the Fjordwind inquiry?"),
               _message("assistant", "Anya Shah.", [_search_event("Anya Shah.", [MATTER])]),
               _message("user", "who is the lead on it?")]
    replies.append({"standalone": "who is the lead on the Fjordwind inquiry?", "uses_context": True})
    ask = ChatMessageCreate(content="who is the lead on it?")
    assert _for_retrieval(ask, history).content == "who is the lead on the Fjordwind inquiry?"
    # After an Assistant answer, or with a document attached, the words are used as they are.
    plain = history[:1] + [_message("assistant", "A note."), history[2]]
    assert _for_retrieval(ask, plain) is ask
    attached = ChatMessageCreate(content="compare this with it", files=[FileAttachment(filename="a.docx")])
    assert _for_retrieval(attached, history) is attached
    assert len(calls) == 1


# ── the endpoint ─────────────────────────────────────────────────────────────

def _events(response) -> list[dict]:
    return [json.loads(line[6:]) for line in response.text.splitlines()
            if line.startswith("data: ") and not line.endswith("[DONE]")]


@pytest.fixture
def asked(monkeypatch):
    """Replace the Ask pipeline: it records what was searched and answers about ``state['matter']``."""
    state: dict = {"calls": [], "matter": None}

    def fake_stream(conn, question, member_id, scope=None):
        state["calls"].append((question, member_id, scope))
        matter = state["matter"]
        matters = [{"matter_id": matter.matter_id, "matter_code": matter.matter_code, "title": matter.title}] if matter else []
        yield {"type": "evidence", "hits": [], "resolved_scope": None, "people": [], "matter_cards": [], "panel": None}
        yield {"type": "verifying"}
        yield {"type": "final", "replaced": False, "result": {
            "query": question, "answer": "The checked answer.", "key_finding": "", "status": "answered",
            "abstained": False, "provider": "records", "citations": [], "span_citations": [], "hits": [],
            "people": [], "matter_cards": [], "latency_ms": {},
            "resolved_scope": {"kind": "matter", "matters": matters, "matter_ids": [m["matter_id"] for m in matters]},
            "panel": {"matters": [], "people": [], "documents": []}}}

    monkeypatch.setattr("app.api.routers.chat_router.ask_the_firm_stream", fake_stream)
    return state


def _new_session(client, member: str) -> str:
    return client.post("/api/chat/sessions", json={}, headers=as_member(member)).json()["id"]


def _search(client, session: str, member: str, content: str, **body):
    return client.post(f"/api/chat/sessions/{session}/search", json={"content": content, **body}, headers=as_member(member))


def test_a_search_turn_is_streamed_and_kept_with_the_conversation(client, wall, asked, model):
    asked["matter"] = wall
    session = _new_session(client, wall.insider)
    first = _search(client, session, wall.insider, "Who led it?")
    assert first.status_code == 200
    kinds = [e["type"] for e in _events(first)]
    assert kinds == ["session_id", "search_standalone", "search_evidence", "search_progress", "search_result"]
    kept = client.get(f"/api/chat/sessions/{session}", headers=as_member(wall.insider)).json()
    question, answer = kept["messages"]
    assert question["events"] == [{"type": "search_turn"}]
    assert answer["content"] == "The checked answer."
    assert answer["events"][0]["result"]["query"] == "Who led it?"
    assert kept["session"]["title"] == "Who led it?"


def test_the_second_turn_searches_with_the_conversation(client, wall, asked, model):
    _, replies = model
    asked["matter"] = wall
    session = _new_session(client, wall.insider)
    _search(client, session, wall.insider, "Who led the matter?")
    replies.append({"standalone": "Who else worked on the matter?", "uses_context": True, "same_matter": True})
    second = _search(client, session, wall.insider, "Who else worked on it?")
    result = _events(second)[-1]["result"]
    question, member, scope = asked["calls"][-1]
    assert question == "Who else worked on the matter?" and member == wall.insider
    assert scope == {"type": "matter", "value": wall.matter_id}
    assert result["query"] == "Who else worked on it?" and result["retrieval_query"] == question


def test_a_chosen_scope_is_not_overridden_by_memory(client, wall, asked, model):
    _, replies = model
    asked["matter"] = wall
    session = _new_session(client, wall.insider)
    _search(client, session, wall.insider, "Who led the matter?")
    replies.append({"standalone": "Who else worked on the matter?", "uses_context": True, "same_matter": True})
    _search(client, session, wall.insider, "Who else worked on it?", plan={"scope": {"kind": "firm"}})
    assert asked["calls"][-1][2] is None


def test_lost_access_withholds_the_answer_everywhere(client, wall, asked, model):
    asked["matter"] = wall
    session = _new_session(client, wall.insider)
    _search(client, session, wall.insider, "What did we advise?")
    with connect() as conn:
        before = conn.execute("SELECT denied_members FROM permissions WHERE matter_id = %s", (wall.matter_id,)).fetchone()
        conn.execute("UPDATE permissions SET denied_members = array_append(denied_members, %s) WHERE matter_id = %s",
                     (wall.insider, wall.matter_id))
        conn.commit()
    try:
        shown = client.get(f"/api/chat/sessions/{session}", headers=as_member(wall.insider)).json()["messages"][1]
        assert "no longer shown" in shown["content"] and "checked answer" not in json.dumps(shown)
        assert shown["events"][0]["result"]["reason"] == "source_access_changed"
        # The next search remembers nothing of it.
        _search(client, session, wall.insider, "and then?")
        assert asked["calls"][-1][0] == "and then?"
    finally:
        with connect() as conn:
            conn.execute("UPDATE permissions SET denied_members = %s WHERE matter_id = %s",
                         (before["denied_members"], wall.matter_id))
            conn.commit()
    restored = client.get(f"/api/chat/sessions/{session}", headers=as_member(wall.insider)).json()["messages"][1]
    assert restored["content"] == "The checked answer."


def test_follow_ups_are_made_once_and_kept(client, wall, asked, model):
    _, replies = model
    asked["matter"] = wall
    session = _new_session(client, wall.insider)
    message = _events(_search(client, session, wall.insider, "What did we advise?"))[0]["assistant_message_id"]
    replies.append({"questions": ["What did we advise next?"]})
    url = f"/api/chat/sessions/{session}/messages/{message}/followups"
    assert client.post(url, headers=as_member(wall.insider)).json() == {"items": ["What did we advise next?"]}
    assert client.post(url, headers=as_member(wall.insider)).json() == {"items": ["What did we advise next?"]}
    assert client.post(url, headers=as_member(wall.outsider)).status_code == 404


def test_another_member_cannot_search_in_my_conversation(client, wall, asked, model):
    session = _new_session(client, wall.insider)
    assert _search(client, session, wall.outsider, "What did we advise?").status_code == 404
    assert asked["calls"] == []


def test_a_search_that_fails_says_so_and_can_be_read_back(client, wall, monkeypatch, model):
    def broken(conn, question, member_id, scope=None):
        raise RuntimeError("down")
        yield  # pragma: no cover

    monkeypatch.setattr("app.api.routers.chat_router.ask_the_firm_stream", broken)
    session = _new_session(client, wall.insider)
    assert _events(_search(client, session, wall.insider, "What did we advise?"))[-1]["type"] == "error"
    answer = client.get(f"/api/chat/sessions/{session}", headers=as_member(wall.insider)).json()["messages"][1]
    assert answer["events"][0]["type"] == "error" and answer["content"] == ""


def test_search_is_absent_when_ask_is_off(client, wall, monkeypatch):
    session = _new_session(client, wall.insider)
    monkeypatch.setattr(settings, "feature_ask", False)
    assert _search(client, session, wall.insider, "What did we advise?").status_code == 404
