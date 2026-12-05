"""Confirm it is you before a sensitive action (plan 38, R8.3), with real browser sessions against the fake IdP."""
from __future__ import annotations

import hashlib
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.auth import passwords, step_up, throttle, totp
from app.auth.key_vault import get_key_vault
from app.db.connection import connect
from tests.test_oidc_sessions import ISSUER, MEMBER, _sign_in, idp  # noqa: F401  (idp is a fixture)

SECRET = totp.new_secret()


def _csrf(browser: TestClient) -> dict:
    return {"X-CSRF-Token": browser.cookies.get("precentis_csrf")}


def _age(browser: TestClient, minutes: int = 11) -> None:
    """Pretend the last proof was ``minutes`` ago."""
    token = browser.cookies.get("precentis_session")
    with connect("auth") as conn:
        conn.execute("UPDATE auth_sessions SET verified_at = now() - make_interval(mins => %s) WHERE session_hash = %s",
                     (minutes, hashlib.sha256(token.encode()).hexdigest()))
        conn.commit()


def _make_key(browser: TestClient):
    return browser.post("/api/keys", json={"label": "step-up test", "scopes": ["read"], "expires_in_days": 1}, headers=_csrf(browser))


@pytest.fixture
def clean(seeded, monkeypatch):
    monkeypatch.setattr(throttle, "_client", lambda: None)
    throttle._local.clear()

    keys = ("auth.password_enabled", "auth.step_up_minutes")
    with connect() as conn:   # the firm's own settings, put back afterwards (a shared database keeps them)
        saved = [dict(r) for r in conn.execute("SELECT firm_id, key, value FROM firm_settings WHERE key = ANY(%s)", (list(keys),)).fetchall()]

    def wipe():
        with connect() as conn:
            for t in ("member_totp", "member_recovery_codes", "member_credentials"):
                conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (MEMBER,))
            conn.execute("UPDATE api_keys SET revoked_at = now() WHERE member_id = %s AND label = 'step-up test' AND revoked_at IS NULL", (MEMBER,))
            conn.execute("DELETE FROM firm_settings WHERE key = ANY(%s)", (list(keys),))
            conn.commit()

    wipe()
    yield
    wipe()
    with connect() as conn:
        from psycopg.types.json import Jsonb

        for r in saved:
            conn.execute("INSERT INTO firm_settings (firm_id, key, value) VALUES (%s, %s, %s) ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value",
                         (r["firm_id"], r["key"], Jsonb(r["value"])))
        conn.commit()
    throttle._local.clear()


def _authenticator(recovery: str | None = None) -> None:
    with connect() as conn:
        firm = conn.execute("SELECT firm_id FROM members WHERE member_id = %s", (MEMBER,)).fetchone()["firm_id"]
        conn.execute("INSERT INTO member_totp (member_id, firm_id, secret_enc, confirmed_at, last_step) VALUES (%s, %s, %s, now(), 0)",
                     (MEMBER, firm, get_key_vault().encrypt_key(SECRET)))
        if recovery:
            conn.execute("INSERT INTO member_recovery_codes (code_hash, member_id, firm_id) VALUES (%s, %s, %s)",
                         (hashlib.sha256(recovery.replace("-", "").encode()).hexdigest(), MEMBER, firm))
        conn.commit()


def test_signing_in_counts_then_the_proof_runs_out(idp, clean):
    browser, _ = _sign_in(idp)
    assert _make_key(browser).status_code == 201          # just signed in: no prompt
    _age(browser)
    r = _make_key(browser)
    assert r.status_code == 403
    detail = r.json()["detail"]
    assert detail["code"] == "step_up_required" and detail["minutes"] == 10
    assert "sso" in detail["methods"]                     # linked at sign-in, firm has single sign-on
    status = browser.get("/api/auth/step-up").json()
    assert status["applies"] and status["fresh"] is False


def test_authenticator_code_confirms_once_and_the_request_goes_through(idp, clean):
    _authenticator()
    browser, _ = _sign_in(idp)
    _age(browser)
    assert _make_key(browser).status_code == 403
    assert browser.post("/api/auth/step-up", json={"code": "000000"}, headers=_csrf(browser)).status_code == 401
    code = totp.code_at(SECRET)
    ok = browser.post("/api/auth/step-up", json={"code": code}, headers=_csrf(browser))
    assert ok.status_code == 200 and ok.json()["method"] == "authenticator" and ok.json()["fresh"]
    assert _make_key(browser).status_code == 201          # the same request, sent again
    _age(browser)
    assert browser.post("/api/auth/step-up", json={"code": code}, headers=_csrf(browser)).status_code == 401  # no reuse


def test_a_recovery_code_works_once(idp, clean):
    _authenticator(recovery="abcde12345-fghij67890")
    browser, _ = _sign_in(idp)
    _age(browser)
    assert browser.post("/api/auth/step-up", json={"code": "abcde12345-fghij67890"}, headers=_csrf(browser)).json()["method"] == "recovery_code"
    _age(browser)
    assert browser.post("/api/auth/step-up", json={"code": "abcde12345-fghij67890"}, headers=_csrf(browser)).status_code == 401


def test_password_only_without_an_authenticator(idp, clean):
    with connect() as conn:
        firm = conn.execute("SELECT firm_id FROM members WHERE member_id = %s", (MEMBER,)).fetchone()["firm_id"]
        conn.execute("INSERT INTO member_credentials (member_id, firm_id, password_hash) VALUES (%s, %s, %s)",
                     (MEMBER, firm, passwords.hash_password("a long walk to the harbour at dawn")))
        conn.execute("INSERT INTO firm_settings (firm_id, key, value) VALUES (%s, 'auth.password_enabled', 'true')", (firm,))
        conn.commit()
    browser, _ = _sign_in(idp)
    _age(browser)
    assert "password" in step_up.methods(MEMBER)
    assert browser.post("/api/auth/step-up", json={"password": "wrong one entirely"}, headers=_csrf(browser)).status_code == 401
    assert browser.post("/api/auth/step-up", json={"password": "a long walk to the harbour at dawn"},
                        headers=_csrf(browser)).json()["method"] == "password"
    # Once there is an authenticator, the password alone no longer confirms.
    _authenticator()
    _age(browser)
    assert "password" not in step_up.methods(MEMBER)
    assert browser.post("/api/auth/step-up", json={"password": "a long walk to the harbour at dawn"},
                        headers=_csrf(browser)).status_code == 422


def test_confirming_needs_the_csrf_token(idp, clean):
    _authenticator()
    browser, _ = _sign_in(idp)
    assert browser.post("/api/auth/step-up", json={"code": totp.code_at(SECRET)}).status_code == 403


def test_single_sign_on_round_trip_refreshes_this_session_and_starts_none(idp, clean):
    browser, _ = _sign_in(idp)
    token = browser.cookies.get("precentis_session")
    _age(browser)
    start = browser.get("/api/auth/step-up/sso")
    assert start.status_code == 302
    q = parse_qs(urlparse(start.headers["location"]).query)
    assert q["prompt"] == ["login"] and q["max_age"] == ["0"]
    idp.nonce = q["nonce"][0]
    done = browser.get(f"/api/auth/callback?code=abc&state={q['state'][0]}")
    assert done.status_code == 200 and "ok:true" in done.text
    assert browser.cookies.get("precentis_session") == token   # the same session, refreshed
    assert _make_key(browser).status_code == 201


def test_single_sign_on_as_someone_else_does_not_confirm(idp, clean):
    browser, _ = _sign_in(idp)
    _age(browser)
    start = browser.get("/api/auth/step-up/sso")
    q = parse_qs(urlparse(start.headers["location"]).query)
    idp.nonce = q["nonce"][0]
    idp.claims_override = {"sub": "idp-someone-else"}
    done = browser.get(f"/api/auth/callback?code=abc&state={q['state'][0]}")
    assert "ok:false" in done.text
    assert _make_key(browser).status_code == 403
    with connect() as conn:  # and nobody new was linked or created
        assert conn.execute("SELECT 1 FROM member_identities WHERE issuer = %s AND subject = 'idp-someone-else'", (ISSUER,)).fetchone() is None


def test_an_old_identity_provider_sign_in_does_not_count(idp, clean):
    import time

    browser, _ = _sign_in(idp)
    _age(browser)
    q = parse_qs(urlparse(browser.get("/api/auth/step-up/sso").headers["location"]).query)
    idp.nonce = q["nonce"][0]
    idp.claims_override = {"auth_time": int(time.time()) - 3600}   # the IdP did not ask again
    assert "ok:false" in browser.get(f"/api/auth/callback?code=abc&state={q['state'][0]}").text


def test_only_sign_in_settings_ask(idp, clean):
    browser, _ = _sign_in(idp)
    _age(browser)
    # MEM-00001 may not manage settings; the point is which refusal comes first.
    assert browser.put("/api/settings/auth.step_up_minutes", json={"value": 5}, headers=_csrf(browser)).json()["detail"]["code"] == "step_up_required"
    r = browser.put("/api/settings/captions.client", json={"value": "Client"}, headers=_csrf(browser))
    assert r.status_code != 403 or "step_up_required" not in r.text


def test_development_sign_in_and_keys_are_not_asked(client, seeded):
    r = client.post("/api/keys", json={"label": "step-up test", "scopes": ["read"], "expires_in_days": 1})
    assert r.status_code == 201
    with connect() as conn:
        conn.execute("UPDATE api_keys SET revoked_at = now() WHERE label = 'step-up test' AND revoked_at IS NULL")
        conn.commit()


SENSITIVE = [
    ("GET", "/api/records/matters/{matter_id}/export.zip"),
    ("GET", "/api/records/matters/{matter_id}/documents.zip"),
    ("POST", "/api/records/holds/{hold_id}/release"),
    ("POST", "/api/records/holds/{hold_id}/matters/{matter_id}/remove"),
    ("POST", "/api/editor/documents/{document_id}/versions/{version_id}/purge"),
    ("POST", "/api/keys"),
    ("POST", "/api/keys/service-accounts"),
    ("POST", "/api/keys/{key_id}/rotate"),
    ("POST", "/api/integrations/webhooks"),
    ("PATCH", "/api/integrations/webhooks/{endpoint_id}"),
    ("POST", "/api/integrations/webhooks/{endpoint_id}/secret"),
    ("PUT", "/api/admin/sign-in/provider"),
    ("DELETE", "/api/admin/sign-in/provider"),
    ("PUT", "/api/admin/roles/{role_key}/permissions"),
    ("POST", "/api/admin/roles"),
    ("DELETE", "/api/admin/roles/{role_key}"),
    ("PUT", "/api/admin/users/{target}/roles"),
    ("PUT", "/api/admin/teams/{team_id}/roles"),
    ("DELETE", "/api/auth/members/{target}/mfa"),
    ("POST", "/api/audit/export-bundle"),
    ("GET", "/api/privacy/members/{target}/export.zip"),
    ("POST", "/api/privacy/members/{target}/erasure"),
    ("POST", "/api/tool-servers"),
    ("PATCH", "/api/tool-servers/{connector_id}"),
]


def _deps(dependant) -> set:
    out = set()
    for d in dependant.dependencies:
        out.add(d.call)
        out |= _deps(d)
    return out


def _routes():
    """Every route with its full path and dependency tree (FastAPI 0.14x keeps included routers nested)."""
    for r in app.routes:
        if hasattr(r, "effective_route_contexts"):
            yield from r.effective_route_contexts()
        elif hasattr(r, "dependant"):
            yield r


@pytest.mark.parametrize("method,path", SENSITIVE)
def test_every_sensitive_route_asks(method, path):
    routes = [r for r in _routes() if r.path == path and method in (r.methods or set())]
    assert routes, f"{method} {path} is not mounted"
    assert step_up.required in _deps(routes[0].dependant), f"{method} {path} does not ask for a recent confirmation"
