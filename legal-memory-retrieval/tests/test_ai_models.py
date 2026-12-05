"""The firm's approved AI models (plan 38, phase 7.1): administrators choose them; members pick writers; a withdrawn
choice is said, never silently swapped; the verifier differs from the writer."""
from __future__ import annotations

import json

import pytest

from app import access
from app.api.routers import chat_router
from app.chat import agent
from app.db.connection import connect
from app.resilience.rate_limit import reset_for_tests
from tests.conftest import as_member


@pytest.fixture
def admin(seeded):
    with connect() as conn:
        for r in conn.execute("SELECT member_id FROM members WHERE active ORDER BY member_id"):
            if access.has_permission(conn, r["member_id"], "settings.manage"):
                return r["member_id"]
    pytest.skip("no administrator with settings.manage")


@pytest.fixture
def firm_models(admin, client):
    with connect() as conn:
        conn.execute("DELETE FROM ai_models")
        conn.commit()
    put = lambda mid, **body: client.put(f"/api/ai/models/{mid}", json=body, headers=as_member(admin))  # noqa: E731
    assert put("writer-a", provider="azure", label="Writer A", roles=["writer"], default_roles=["writer"],
               region="Central India", retention="No retention").status_code == 200
    assert put("writer-b", provider="azure", label="Writer B", roles=["writer"]).status_code == 200
    assert put("checker", provider="azure", label="Checker", roles=["verifier"], default_roles=["verifier"]).status_code == 200
    yield put
    with connect() as conn:
        conn.execute("DELETE FROM ai_models")
        conn.commit()


@pytest.fixture
def model_calls(monkeypatch):
    reset_for_tests()
    calls: list[str | None] = []

    def fake(messages, tools, model=None):
        calls.append(model)
        return {"content": "Answer.", "tool_calls": []}

    monkeypatch.setattr(agent, "_call_llm", fake)
    monkeypatch.setattr(agent.settings, "grounding_enabled", False)
    monkeypatch.setattr(chat_router, "generate_chat_title", lambda text: "Test")
    return calls


def _events(resp) -> list[dict]:
    return [json.loads(l[6:]) for l in resp.text.splitlines() if l.startswith("data: ") and l[6:].strip() not in ("", "[DONE]")]


def _colleague(admin: str) -> str:
    """Someone in the administrator's firm who is not an administrator (member ids differ between databases)."""
    with connect() as conn:
        for r in conn.execute("""SELECT member_id FROM members WHERE active AND member_id <> %(a)s
                                 AND firm_id = (SELECT firm_id FROM members WHERE member_id = %(a)s) ORDER BY member_id""",
                              {"a": admin}):
            if not access.has_permission(conn, r["member_id"], "settings.manage"):
                return r["member_id"]
    pytest.skip("no member without settings.manage in the administrator's firm")


def test_members_see_the_firms_writers_and_only_admins_change_them(client, firm_models, admin):
    member = _colleague(admin)
    listed = client.get("/api/chat/models", headers=as_member(member)).json()["models"]
    assert [m["id"] for m in listed] == ["writer-a", "writer-b"] and listed[0]["default"] and listed[0]["region"] == "Central India"
    denied = client.put("/api/ai/models/x", json={"provider": "azure"}, headers=as_member(member))
    assert denied.status_code == 403
    assert client.post("/api/chat/sessions", json={"model": "not-approved"}, headers=as_member(member)).status_code == 422


def test_the_verifier_stays_a_different_model_and_a_default_cannot_be_withdrawn(client, firm_models, admin):
    same = firm_models("writer-a", provider="azure", roles=["writer", "verifier"], default_roles=["writer", "verifier"])
    assert same.status_code == 422 and "different" in same.text
    assert client.delete("/api/ai/models/writer-a", headers=as_member(admin)).status_code == 422
    assert client.delete("/api/ai/models/writer-b", headers=as_member(admin)).status_code == 200


def test_a_withdrawn_choice_is_said_and_no_other_model_answers(client, firm_models, admin, model_calls):
    who = admin
    sid = client.post("/api/chat/sessions", json={"model": "writer-b"}, headers=as_member(who)).json()["id"]
    first = _events(client.post(f"/api/chat/sessions/{sid}/messages", json={"content": "Hello"}, headers=as_member(who)))
    used = next(e for e in first if e["type"] == "model_used")
    assert used == {"type": "model_used", "model": "writer-b", "chosen": True} and model_calls == ["writer-b"]
    client.delete("/api/ai/models/writer-b", headers=as_member(admin))
    second = _events(client.post(f"/api/chat/sessions/{sid}/messages", json={"content": "Again"}, headers=as_member(who)))
    err = next(e for e in second if e["type"] == "error")
    assert err["code"] == "model_not_approved" and "writer-b" in err["message"]
    assert model_calls == ["writer-b"]  # nothing else answered
    client.delete(f"/api/chat/sessions/{sid}", headers=as_member(who))


def test_a_conversation_without_a_choice_follows_the_firm_default(client, firm_models, admin, model_calls):
    sid = client.post("/api/chat/sessions", json={}, headers=as_member(admin)).json()["id"]
    _events(client.post(f"/api/chat/sessions/{sid}/messages", json={"content": "Hi"}, headers=as_member(admin)))
    firm_models("writer-b", provider="azure", roles=["writer"], default_roles=["writer"])
    second = _events(client.post(f"/api/chat/sessions/{sid}/messages", json={"content": "Hi again"}, headers=as_member(admin)))
    assert model_calls == ["writer-a", "writer-b"]
    assert next(e for e in second if e["type"] == "model_used")["chosen"] is False
    client.delete(f"/api/chat/sessions/{sid}", headers=as_member(admin))
