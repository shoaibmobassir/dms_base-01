"""The MVP is the document system: no email, mailbox, connector hub, SCIM or Office add-in surface (plan 32, phase 1).

These pin the decision, so that a later change that brings one back has to say so. Plan 38, phase 6 says so for one
thing: the Word editing pane at ``/api/word``, mounted only with the Assistant feature (``test_mvp_surface`` keeps it
out of the MVP build). Email returns as a new source kind
(see ``app/sources/registry.py``), not through these routes.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.config import settings
from tests.conftest import as_member

GONE = [
    ("get", "/api/mail/matters/MTR-1/address"),
    ("post", "/api/mail/inbound"),
    ("get", "/api/connectors/mailboxes"),
    ("get", "/api/connectors/systems"),
    ("post", "/api/connectors/nango/webhook"),
    ("get", "/api/addin/me"),
    ("post", "/api/auth/handoff/ticket"),
    ("post", "/api/auth/handoff/exchange"),
    ("post", "/api/auth/addin/logout"),
    ("get", "/scim/v2/Users"),
    ("get", "/api/matters/MTR-1/emails"),
    ("get", "/api/matters/MTR-1/emails/thread"),
]


@pytest.mark.parametrize("method, path", GONE)
def test_the_removed_routes_are_not_there(client, method, path):
    r = getattr(client, method)(path, headers=as_member("MEM-00001"))
    assert r.status_code in (404, 405), (path, r.status_code)


def test_no_route_in_the_api_mentions_mail_connectors_scim_or_the_add_ins():
    paths = list(app.openapi()["paths"])
    bad = [p for p in paths if any(w in p for w in ("/mail", "/connectors", "/scim", "/addin", "/handoff", "/emails"))
           and not p.startswith("/api/word/")]
    assert not bad, bad


def test_email_files_are_refused_with_a_clear_message(client, seeded):
    import io

    matter = client.get("/api/matters", params={"limit": 1}, headers=as_member("MEM-00001")).json()["items"][0]["matter_id"]
    for name in ("note.eml", "note.msg"):
        r = client.post("/api/uploads/batches", data={"matter_id": matter}, headers=as_member("MEM-00001"),
                        files=[("files", (name, io.BytesIO(b"From: a@b.example\r\n\r\nhi"), "message/rfc822"))])
        assert r.status_code in (400, 415, 422) or "email files cannot be filed yet" in r.text, (name, r.status_code, r.text[:200])


def test_a_bearer_token_that_is_not_a_key_is_ignored_not_trusted(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_enabled", True)
    web = TestClient(app)
    assert web.get("/api/matters", headers={"Authorization": "Bearer not-a-key-and-not-a-session"}).status_code == 401


# ── firms must stay apart in production ──────────────────────────────────────

def _boot(monkeypatch, *, auth: bool, app_url: str, auth_url: str, firms: int, env: str = "production", bypass: bool | None = None):
    """The startup check (plan 29 W1) looks at the request login itself: with no isolation logins the request path runs
    as the owner (bypass), with both it runs as precentis_app (bound)."""
    import app.api.main as main
    import app.db.connection as connection

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, *a, **k):
            class R:
                def fetchone(_self):
                    return {"n": firms, "rolname": "legal" if unbound else "precentis_app", "bypass": unbound, "owner": unbound}
            return R()

    unbound = bypass if bypass is not None else not (app_url and auth_url)
    monkeypatch.delenv("ALLOW_SHARED_OWNER_DB", raising=False)
    monkeypatch.setattr(connection, "connect", lambda *a, **k: Conn())
    monkeypatch.setattr(settings, "auth_enabled", auth)
    monkeypatch.setattr(settings, "app_database_url", app_url)
    monkeypatch.setattr(settings, "auth_database_url", auth_url)
    monkeypatch.setattr(settings, "env", env)
    return main._check_firm_isolation


def test_a_signed_in_server_with_several_firms_and_no_isolation_logins_refuses_to_start(monkeypatch):
    check = _boot(monkeypatch, auth=True, app_url="", auth_url="", firms=2)
    with pytest.raises(RuntimeError, match="row-level security does not"):
        check()
    check = _boot(monkeypatch, auth=True, app_url="postgresql://app", auth_url="", firms=2)       # one login is not enough
    with pytest.raises(RuntimeError):
        check()


def test_isolation_logins_one_firm_or_development_sign_in_are_allowed(monkeypatch, caplog):
    _boot(monkeypatch, auth=True, app_url="postgresql://app", auth_url="postgresql://auth", firms=2)()
    _boot(monkeypatch, auth=True, app_url="", auth_url="", firms=1)()
    with caplog.at_level("ERROR"):
        _boot(monkeypatch, auth=False, app_url="", auth_url="", firms=3, env="development")()   # development: said, not refused
    assert "row-level security does not" in caplog.text
