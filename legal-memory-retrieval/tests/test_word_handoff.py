"""The Word task pane signs in with a one-time ticket and then holds a real session (plan 25 S1)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.config import settings
from app.db.connection import connect

MEMBER = "MEM-00001"


@pytest.fixture
def pane(seeded, client, monkeypatch):
    """A fresh client with no cookies or default identity, as the task pane would be."""
    ticket = client.post("/api/word/handoff/ticket", headers={"X-Member-Id": MEMBER}).json()["ticket"]
    monkeypatch.setattr(settings, "auth_enabled", True)
    return TestClient(app), ticket


def test_ticket_is_for_the_caller_whatever_the_body_says(client, seeded):
    r = client.post("/api/word/handoff/ticket", json={"member_id": "MEM-00002"}, headers={"X-Member-Id": MEMBER})
    ticket = r.json()["ticket"]
    with connect() as conn:
        row = conn.execute("SELECT member_id FROM auth_handoff_tickets WHERE ticket_hash = encode(sha256(%s::bytea), 'hex')",
                           (ticket,)).fetchone()
    assert row["member_id"] == MEMBER


def test_exchange_gives_a_session_that_works_as_a_bearer_token(pane):
    web, ticket = pane
    ex = web.post("/api/auth/handoff/exchange", json={"ticket": ticket})
    assert ex.status_code == 200 and ex.json()["member_id"] == MEMBER
    token = ex.json()["token"]
    me = web.get("/api/addin/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200 and me.json()["member_id"] == MEMBER
    # An add-in's session reaches the add-in routes only.
    assert web.get("/api/people/me", headers={"Authorization": f"Bearer {token}"}).status_code == 403
    assert web.get("/api/matters", headers={"Authorization": f"Bearer {token}"}).status_code == 403
    # Nor can it ask for further tickets (it could otherwise keep itself alive).
    assert web.post("/api/word/handoff/ticket", headers={"Authorization": f"Bearer {token}"}).status_code == 403
    ok = web.post("/api/word/analyze-selection", json={"selection_text": " "}, headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 400  # past the identity check, refused for the empty selection


def test_a_ticket_works_once(pane):
    web, ticket = pane
    assert web.post("/api/word/handoff/exchange", json={"ticket": ticket}).status_code == 200
    assert web.post("/api/word/handoff/exchange", json={"ticket": ticket}).status_code == 401


def test_an_expired_ticket_is_refused(pane):
    web, ticket = pane
    with connect() as conn:
        conn.execute("UPDATE auth_handoff_tickets SET expires_at = now() - interval '1 second' WHERE ticket_hash = encode(sha256(%s::bytea), 'hex')", (ticket,))
        conn.commit()
    assert web.post("/api/word/handoff/exchange", json={"ticket": ticket}).status_code == 401


def test_an_invented_bearer_token_is_refused(pane):
    web, _ = pane
    r = web.post("/api/word/analyze-selection", json={"selection_text": "x"}, headers={"Authorization": "Bearer SES-made-up"})
    assert r.status_code == 401


def test_revoking_the_member_ends_the_pane_session(pane):
    web, ticket = pane
    token = web.post("/api/word/handoff/exchange", json={"ticket": ticket}).json()["token"]
    from app.auth import sessions

    sessions.revoke_all(MEMBER)
    r = web.post("/api/word/analyze-selection", json={"selection_text": "x"}, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_analyze_selection_ignores_a_spoofed_member_header(pane):
    web, _ = pane
    r = web.post("/api/word/analyze-selection", json={"selection_text": "x"}, headers={"X-Member-Id": MEMBER})
    assert r.status_code == 401
