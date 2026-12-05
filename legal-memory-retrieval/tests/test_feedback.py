"""The in-app feedback form reaches the firm's support (plan 38, R8.5) — submitted for real, as Mike's never could be."""
from __future__ import annotations

import base64

import pytest

from app.auth import mailer, throttle
from app.config import settings
from app.db.connection import connect

ADMIN = "MEM-00011"
PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64).decode()


@pytest.fixture
def mail(monkeypatch, seeded):
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: sent.append((to, subject, body)) or True)
    monkeypatch.setattr(throttle, "_client", lambda: None)
    throttle._local.clear()
    yield sent
    throttle._local.clear()
    with connect() as conn:
        conn.execute("DELETE FROM feedback_messages WHERE subject LIKE 'test: %%'")
        conn.commit()


def test_feedback_is_stored_and_emailed(client, mail, monkeypatch):
    monkeypatch.setattr(settings, "feedback_email", "support@firm.example")
    r = client.post("/api/feedback", json={"subject": "test: search is slow", "message": "Typing a client name takes 5 s.",
                                            "page": "/ui/search?q=acme", "screenshot": PNG})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["emailed"] is True and out["feedback_id"].startswith("FB-")
    to, subject, body = mail[-1]
    assert to == "support@firm.example" and "search is slow" in subject and out["feedback_id"] in body and "/ui/search" in body
    with connect() as conn:
        row = conn.execute("SELECT emailed, screenshot_uri, page FROM feedback_messages WHERE feedback_id = %s", (out["feedback_id"],)).fetchone()
    assert row["emailed"] and row["screenshot_uri"] and row["page"] == "/ui/search?q=acme"


def test_without_an_address_it_is_kept_for_administrators(client, mail, monkeypatch):
    monkeypatch.setattr(settings, "feedback_email", "")
    r = client.post("/api/feedback", json={"subject": "test: kept", "message": "No mail configured."})
    assert r.status_code == 201 and r.json()["emailed"] is False and not mail
    items = client.get("/api/feedback", headers={"X-Member-Id": ADMIN}).json()["items"]
    assert any(i["subject"] == "test: kept" for i in items)
    assert client.get("/api/feedback", headers={"X-Member-Id": "MEM-00002"}).status_code == 403


@pytest.mark.parametrize("shot,status", [
    ("data:image/gif;base64,R0lGODlh", 422),                                        # not PNG/JPEG
    ("data:image/png;base64," + base64.b64encode(b"<svg onload=alert(1)>").decode(), 422),  # says PNG, is not
    ("data:image/png;base64,@@@", 422),
    ("data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * (2 * 1024 * 1024)).decode(), 413),
])
def test_bad_screenshots_are_refused(client, mail, shot, status):
    r = client.post("/api/feedback", json={"subject": "test: shot", "message": "x", "screenshot": shot})
    assert r.status_code == status, r.text


def test_empty_messages_are_refused(client, mail):
    assert client.post("/api/feedback", json={"subject": "  ", "message": "x"}).status_code == 422
