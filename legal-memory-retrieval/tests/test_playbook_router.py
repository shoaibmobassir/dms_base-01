"""Plan 40 S6: the Assistant chooses the firm's playbook when the lawyer chose none (or chooses none)."""
from __future__ import annotations

import app.playbooks as playbooks
from app.llm import chat_gateway
from app.playbooks import router

BOOKS = [{"playbook_id": "PB-1", "kind": "instructions", "title": "Chronology", "summary": "Dated events", "version": 3},
         {"playbook_id": "PB-2", "kind": "review", "title": "NDA review table", "summary": "Columns", "version": 1}]


def _setup(monkeypatch, reply):
    monkeypatch.setattr(playbooks, "list_playbooks", lambda conn, member: BOOKS)
    seen = {}

    def fake(messages, **kw):
        seen["system"] = messages[0]["content"]
        return {"content": reply}
    monkeypatch.setattr(chat_gateway, "chat_complete", fake)
    return seen


def test_picks_a_listed_instruction_playbook(monkeypatch):
    seen = _setup(monkeypatch, '{"skills": ["PB-1"]}')
    assert router.choose(None, "MEM-1", "Timeline of the Kestrel matter") == {
        "playbook_id": "PB-1", "version": 3, "title": "Chronology", "auto": True}
    assert "PB-1: Chronology" in seen["system"] and "PB-2" not in seen["system"]   # review tables are not procedures


def test_none_unknown_or_broken_replies_choose_nothing(monkeypatch):
    for reply in ('{"skills": []}', '{"skills": ["PB-9"]}', "not json"):
        _setup(monkeypatch, reply)
        assert router.choose(None, "MEM-1", "What is the notice period?") is None
