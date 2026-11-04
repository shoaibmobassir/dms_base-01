"""Playbooks chosen with "/" or a quick action (plan 38, phase 5.5): the server reads the playbook (the browser never
sends its text), the model sees it fenced like any playbook, a revoked one cannot be used, and tiles follow access."""
from __future__ import annotations

import json

import pytest

from app.api.routers import chat_router
from app.chat import agent
from app.resilience.rate_limit import reset_for_tests
from tests.conftest import as_member
from tests.test_playbooks import mine, plain, publisher  # noqa: F401  (fixtures)
from tests.test_workspaces import _ok


@pytest.fixture
def seen(monkeypatch):
    """The model replaced: records the messages it was sent, answers with one line."""
    reset_for_tests()
    calls: list[list[dict]] = []

    def model(messages, tools, model=None):
        calls.append(json.loads(json.dumps(messages, default=str)))
        return {"content": "Done.", "tool_calls": []}

    monkeypatch.setattr(agent, "_call_llm", model)
    monkeypatch.setattr(agent.settings, "grounding_enabled", False)
    monkeypatch.setattr(chat_router, "generate_chat_title", lambda text: "Test")
    return calls


def _session(client, who):
    return client.post("/api/chat/sessions", json={}, headers=as_member(who)).json()["id"]


def _send(client, who, sid, body):
    return client.post(f"/api/chat/sessions/{sid}/messages", json=body, headers=as_member(who))


def test_a_chosen_playbook_is_read_by_the_server_and_fenced(client, plain, mine, seen):
    a = plain["a"]
    pb = _ok(client.post("/api/playbooks", json={"kind": "instructions", "title": "E2E-TMP NDA way",
                                                 "body_md": "Step one: confirm the parties."}, headers=as_member(a)), 201)
    mine.append(pb["playbook_id"])
    _ok(client.patch(f"/api/playbooks/{pb['playbook_id']}", json={"body_md": "Step one: check the term.",
                                                                  "row_version": pb["row_version"]}, headers=as_member(a)))
    sid = _session(client, a)
    resp = _send(client, a, sid, {"content": "Review it", "playbook": {"playbook_id": pb["playbook_id"], "version": 1}})
    events = [json.loads(line[6:]) for line in resp.text.splitlines()
              if line.startswith("data: ") and line[6:].strip() not in ("", "[DONE]")]
    used = next(e for e in events if e["type"] == "playbook_used")
    assert used["title"] == "E2E-TMP NDA way" and used["version"] == 1
    reads = [m for m in seen[0] if m.get("role") == "tool" and m.get("name") == "read_workflow"]
    body = json.loads(reads[0]["content"])
    assert body["chosen_by_user"] is True and "<workflow-instructions" in body["instructions"]
    assert "confirm the parties" in body["instructions"]  # the version chosen, not the current one
    assert "check the term" not in json.dumps(seen[0])
    saved = client.get(f"/api/chat/sessions/{sid}", headers=as_member(a)).json()["messages"][-1]
    assert any(e["type"] == "playbook_used" for e in saved["events"])


def test_a_playbook_the_member_cannot_use_is_refused_before_anything_is_sent(client, plain, mine, seen):
    pb = _ok(client.post("/api/playbooks", json={"kind": "instructions", "title": "E2E-TMP private way",
                                                 "body_md": "Secret method."}, headers=as_member(plain["a"])), 201)
    mine.append(pb["playbook_id"])
    sid = _session(client, plain["b"])
    resp = _send(client, plain["b"], sid, {"content": "Use it", "playbook": {"playbook_id": pb["playbook_id"]}})
    assert resp.status_code == 404 and seen == []
    assert client.get(f"/api/chat/sessions/{sid}", headers=as_member(plain["b"])).json()["messages"] == []


def test_firm_tiles_need_publishers_and_pins_are_personal(client, plain, publisher, mine):
    shipped = "PBK-MSA-REVIEW"
    denied = client.put(f"/api/playbooks/{shipped}/quick-action", json={"on": True}, headers=as_member(plain["a"]))
    assert denied.status_code == 403
    _ok(client.put(f"/api/playbooks/{shipped}/quick-action",
                   json={"on": True, "prompt": "Review the attached MSA for our client", "needs_documents": True},
                   headers=as_member(publisher)))
    try:
        tiles = _ok(client.get("/api/playbooks/quick-actions", headers=as_member(plain["b"])))["items"]
        msa = next(t for t in tiles if t["playbook_id"] == shipped)
        assert msa["origin"] == "firm" and msa["needs_documents"] is True
        assert msa["prompt"] == "Review the attached MSA for our client"
        own = _ok(client.post("/api/playbooks", json={"kind": "instructions", "title": "E2E-TMP my tile",
                                                      "body_md": "Do it."}, headers=as_member(plain["a"])), 201)
        mine.append(own["playbook_id"])
        _ok(client.put(f"/api/playbooks/{own['playbook_id']}/pin", json={"pinned": True}, headers=as_member(plain["a"])))
        mine_tiles = [t["playbook_id"] for t in _ok(client.get("/api/playbooks/quick-actions", headers=as_member(plain["a"])))["items"]]
        theirs = [t["playbook_id"] for t in _ok(client.get("/api/playbooks/quick-actions", headers=as_member(plain["b"])))["items"]]
        assert own["playbook_id"] in mine_tiles and own["playbook_id"] not in theirs
        assert client.put(f"/api/playbooks/{own['playbook_id']}/pin", json={"pinned": True},
                          headers=as_member(plain["b"])).status_code == 404  # cannot pin what you cannot read
    finally:
        _ok(client.put(f"/api/playbooks/{shipped}/quick-action", json={"on": False}, headers=as_member(publisher)))
