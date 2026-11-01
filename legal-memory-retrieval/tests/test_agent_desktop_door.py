"""Plan 35 F1 (owner decision R5): the desktop-client door — authorization code + PKCE with rotating refresh tokens.

Design: docs/designs/agent-desktop-door.md (§R overrides the body). The firm's IdP is stood in for: its discovery, the
code exchange and the ID-token check are replaced, so each test drives the real routes end to end.
"""
from __future__ import annotations

import base64
import hashlib
import re
import secrets
import uuid
from html import unescape
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from fastapi.testclient import TestClient

from app.agents import oauth_door
from app.api.main import app
from app.auth import oidc
from app.config import settings
from app.db.connection import system_connect
from tests.conftest import as_member
from tests.test_agent_protocol import ag, _signed_in  # noqa: F401  (fixtures)
from tests.test_firms_rls import other_firm, rls_only  # noqa: F401  (fixtures)
from tests.test_mcp import space  # noqa: F401  (fixture)

ISSUER = "https://idp.door.test"
LOOPBACK = "http://127.0.0.1:33418/"
ADMIN = "MEM-00011"


@pytest.fixture()
def door(monkeypatch, ag, client):
    """The door switched on, a stand-in IdP, a public client for the Docketing agent, the member linked and allowing it."""
    who = {"sub": None, "azp": None, "idp_calls": []}
    cfg = oidc.IdpConfig(firm_id=None, issuer=ISSUER, client_id="precentis-signin", client_secret="x", scopes="openid")
    monkeypatch.setattr(settings, "feature_agent_oauth", True)
    monkeypatch.setattr(settings, "feature_agent_oauth_desktop", True)
    monkeypatch.setattr(oidc, "config_for", lambda firm_id: cfg)
    monkeypatch.setattr(oidc, "discovery", lambda cfg=None: {"issuer": ISSUER, "authorization_endpoint": ISSUER + "/authorize",
                                                              "token_endpoint": ISSUER + "/token", "jwks_uri": ISSUER + "/jwks"})
    def post_form(url, data):
        who["idp_calls"].append(dict(data))
        return {"id_token": "stand-in"}
    monkeypatch.setattr(oidc, "_post_form", post_form)
    # The ID token is issued to the app the IdP leg used (cfg.client_id), unless a test says otherwise.
    monkeypatch.setattr(oidc, "verify_id_token", lambda token, nonce, cfg=None: {"iss": ISSUER, "sub": who["sub"], "azp": who["azp"] or cfg.client_id})
    subs = {}
    with system_connect() as conn:
        for person in ("member", "lead"):
            subs[person] = f"door-{uuid.uuid4().hex[:10]}"
            firm = conn.execute("SELECT firm_id FROM members WHERE member_id = %s", (ag[person],)).fetchone()["firm_id"]
            conn.execute("DELETE FROM member_identities WHERE issuer = %s AND member_id = %s", (ISSUER, ag[person]))
            conn.execute("INSERT INTO member_identities (issuer, subject, member_id, email_at_link, firm_id) VALUES (%s, %s, %s, 'd@example.test', %s)",
                         (ISSUER, subs[person], ag[person], firm))
        conn.commit()
    made = client.post(f"/api/agents/{ag['agent']['agent_id']}/oauth-clients", headers=as_member(ADMIN),
                       json={"label": "VS Code", "public": True, "redirect_uris": [LOOPBACK]})
    assert made.status_code == 201, made.text
    pub = made.json()
    assert "client_secret" not in pub and pub["public"] and pub["redirect_uris"] == [LOOPBACK]
    conf = client.post(f"/api/agents/{ag['agent']['agent_id']}/oauth-clients", headers=as_member(ADMIN),
                       json={"label": "Claude", "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"]}).json()
    for c, app_id in ((pub, f"vscode-{uuid.uuid4().hex[:6]}"), (conf, f"claude-{uuid.uuid4().hex[:6]}")):
        assert client.put(f"/api/agents/oauth-clients/{c['client_id']}/grant", headers=as_member(ag["member"])).status_code == 200
        r = client.put(f"/api/agents/oauth-clients/{c['client_id']}/idp-apps", headers=as_member(ADMIN), json={"idp_client_ids": [app_id]})
        assert r.status_code == 200, r.text
        c["app"] = app_id
    yield {"who": who, "subs": subs, "public": pub, "confidential": conf, "ag": ag}
    with system_connect() as conn:
        for c in (pub, conf):
            conn.execute("UPDATE api_keys SET oauth_client_id = NULL, oauth_family = NULL, kind = 'person', expires_at = coalesce(expires_at, now()) "
                         "WHERE oauth_client_id = %s", (c["client_id"],))
            conn.execute("DELETE FROM agent_oauth_clients WHERE client_id = %s", (c["client_id"],))
        conn.execute("DELETE FROM api_keys WHERE oauth_client_id IS NULL AND label LIKE '%%(OAuth)' AND kind = 'person'")
        conn.execute("DELETE FROM member_identities WHERE issuer = %s", (ISSUER,))
        conn.commit()


def _pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _browser():
    return TestClient(app, follow_redirects=False)


def _authorize(browser, client_id, redirect=LOOPBACK, **extra):
    verifier, challenge = _pkce()
    params = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect, "code_challenge": challenge,
              "code_challenge_method": "S256", "state": "st-" + uuid.uuid4().hex[:8], "resource": settings.public_base_url.rstrip("/") + "/api/mcp",
              "scope": "agent offline_access", **extra}
    params = {k: v for k, v in params.items() if v is not None}
    return browser.get("/api/oauth/authorize?" + urlencode(params)), verifier, params


def _idp_returns(browser, start, d, person="member"):
    """The IdP sends the browser back to the existing callback with a code and the state it was given."""
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    d["who"]["sub"] = d["subs"].get(person, person)
    return browser.get(f"/api/auth/callback?code=idp-code&state={state}")


def _confirm(browser, page, decision="allow"):
    fields = dict(re.findall(r"name='(request|confirm)' value='([^']+)'", page.text))
    return browser.post("/api/oauth/authorize/confirm", data={**{k: unescape(v) for k, v in fields.items()}, "decision": decision})


def _sign_in(d, client=None, person="member"):
    """The whole door, as a desktop app and its lawyer would go through it. Returns (token response, verifier, code)."""
    c = client or d["public"]
    b = _browser()
    start, verifier, params = _authorize(b, c["client_id"], redirect=c["redirect_uris"][0])
    assert start.status_code == 302 and start.headers["location"].startswith(ISSUER + "/authorize"), start.text
    page = _idp_returns(b, start, d, person)
    assert page.status_code == 200 and "Allow this sign-in" in page.text, page.text
    back = _confirm(b, page)
    assert back.status_code == 302, back.text
    q = parse_qs(urlsplit(back.headers["location"]).query)
    assert q["state"] == [params["state"]] and q["iss"] == [settings.public_base_url.rstrip("/")]
    code = q["code"][0]
    return code, verifier, c


def _redeem(code, verifier, c, **extra):
    data = {"grant_type": "authorization_code", "code": code, "redirect_uri": c["redirect_uris"][0], "code_verifier": verifier,
            "client_id": c["client_id"], **extra}
    if c.get("client_secret") and "client_secret" not in extra:
        data["client_secret"] = c["client_secret"]
    return TestClient(app).post("/api/oauth/token", data={k: v for k, v in data.items() if v is not None})


def _refresh(refresh, c, **extra):
    data = {"grant_type": "refresh_token", "refresh_token": refresh, "client_id": c["client_id"], **extra}
    return TestClient(app).post("/api/oauth/token", data=data)


def _manifest(token):
    with _signed_in() as web:
        return web.get("/api/agent/manifest", headers={"Authorization": f"Bearer {token}"})


# ── the whole door ───────────────────────────────────────────────────────────

def test_a_desktop_app_signs_in_and_refreshes(door):
    code, verifier, c = _sign_in(door)
    r = _redeem(code, verifier, c)
    assert r.status_code == 200, r.text
    t = r.json()
    assert r.headers["cache-control"] == "no-store" and t["token_type"] == "Bearer" and t["scope"] == "agent"
    assert t["expires_in"] == 900 and t["refresh_token"].startswith("prr_")
    man = _manifest(t["access_token"])
    assert man.status_code == 200 and man.json()["acting_as"]["member_id"] == door["ag"]["member"]
    again = _refresh(t["refresh_token"], c)
    assert again.status_code == 200 and again.json()["refresh_token"] != t["refresh_token"]
    assert _manifest(again.json()["access_token"]).status_code == 200


def _end_grace(refresh_token):
    with system_connect() as conn:
        conn.execute("UPDATE agent_oauth_refresh SET grace_until = now() - interval '1 second' WHERE token_hash = %s",
                     (hashlib.sha256(refresh_token.encode()).hexdigest(),))
        conn.commit()


def test_a_reused_refresh_token_kills_the_whole_chain(door):
    code, verifier, c = _sign_in(door)
    first = _redeem(code, verifier, c).json()
    second = _refresh(first["refresh_token"], c).json()
    _end_grace(first["refresh_token"])
    reused = _refresh(first["refresh_token"], c)
    assert reused.status_code == 400 and reused.json()["error"] == "invalid_grant"
    assert _manifest(second["access_token"]).status_code == 401                         # the live token died with the chain
    assert _refresh(second["refresh_token"], c).json()["error"] == "invalid_grant"


def test_a_confidential_client_like_claude_signs_in_with_its_secret(door):
    code, verifier, c = _sign_in(door, door["confidential"])
    no_secret = _redeem(code, verifier, c, client_secret=None)
    assert no_secret.status_code == 401 and no_secret.json()["error"] == "invalid_client"
    code, verifier, c = _sign_in(door, door["confidential"])
    ok = _redeem(code, verifier, c)
    assert ok.status_code == 200, ok.text
    assert _refresh(ok.json()["refresh_token"], c).status_code == 401                  # refresh needs the secret too
    assert _refresh(ok.json()["refresh_token"], c, client_secret=c["client_secret"]).status_code == 200


def test_sign_in_creates_no_session_and_no_person(door, client):
    with system_connect() as conn:
        people = conn.execute("SELECT count(*) AS n FROM members").fetchone()["n"]
    b = _browser()
    start, _v, _p = _authorize(b, door["public"]["client_id"])
    page = _idp_returns(b, start, door, person="someone-never-seen")
    assert page.status_code == 403 and "Sign-in stopped" in page.text
    good = _browser()
    start, _v, _p = _authorize(good, door["public"]["client_id"])
    confirm_page = _idp_returns(good, start, door)
    for r in (page, confirm_page):
        assert "precentis_session" not in r.headers.get("set-cookie", "")
    with system_connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM members").fetchone()["n"] == people


# ── what stops the door ──────────────────────────────────────────────────────

@pytest.mark.parametrize("redirect", ["http://127.0.0.1:33419/", "http://127.0.0.1:33418/other", "http://localhost:33418/",
                                      "https://evil.example/", "cursor://anysphere.cursor-mcp/oauth/callback", None])
def test_an_unregistered_return_address_gets_a_page_never_a_redirect(door, redirect):
    r, _v, _p = _authorize(_browser(), door["public"]["client_id"], redirect=redirect)
    assert r.status_code == 400 and "location" not in r.headers and "cannot continue" in r.text
    assert "default-src 'none'" in r.headers["content-security-policy"]


def test_unknown_and_revoked_clients_get_the_same_page(door, client):
    unknown, _v, _p = _authorize(_browser(), "agc_doesnotexist")
    client.post(f"/api/agents/oauth-clients/{door['public']['client_id']}/revoke", headers=as_member(ADMIN))
    revoked, _v, _p = _authorize(_browser(), door["public"]["client_id"])
    assert unknown.status_code == revoked.status_code == 400 and unknown.text == revoked.text
    assert "VS Code" not in revoked.text and door["ag"]["agent"]["name"] not in revoked.text


@pytest.mark.parametrize("change,error", [({"code_challenge_method": "plain"}, "invalid_request"), ({"code_challenge": None}, "invalid_request"),
                                          ({"code_challenge": "short"}, "invalid_request"), ({"response_type": "token"}, "unsupported_response_type"),
                                          ({"resource": "https://elsewhere.example/api/mcp"}, "invalid_target"), ({"scope": "admin"}, "invalid_scope")])
def test_bad_requests_go_back_to_the_registered_address_with_an_error(door, change, error):
    r, _v, params = _authorize(_browser(), door["public"]["client_id"], **change)
    assert r.status_code == 302 and r.headers["location"].startswith(LOOPBACK)
    q = parse_qs(urlsplit(r.headers["location"]).query)
    assert q["error"] == [error] and q["state"] == [params["state"]] and q["iss"] == [settings.public_base_url.rstrip("/")]


def test_a_parameter_sent_twice_is_refused(door):
    r = _browser().get(f"/api/oauth/authorize?client_id={door['public']['client_id']}&client_id=x&redirect_uri={LOOPBACK}")
    assert r.status_code == 400 and "location" not in r.headers


def test_without_the_lawyers_allow_the_door_stops_and_issues_no_code(door):
    b = _browser()
    start, _v, _p = _authorize(b, door["public"]["client_id"])
    page = _idp_returns(b, start, door, person="lead")                  # linked, but never allowed this client
    assert page.status_code == 403 and "You have not allowed" in page.text and "Allow this sign-in" not in page.text


def test_the_idp_coming_back_in_another_browser_is_refused_without_spending_the_sign_in(door):
    b = _browser()
    start, _v, _p = _authorize(b, door["public"]["client_id"])
    stranger = _idp_returns(_browser(), start, door)
    assert stranger.status_code == 400 and "this browser" in stranger.text
    page = _idp_returns(b, start, door)                                 # the right browser can still finish
    assert page.status_code == 200 and "Allow this sign-in" in page.text


def test_the_confirmation_needs_the_same_browser_and_cancel_tells_the_app(door):
    b = _browser()
    start, _v, params = _authorize(b, door["public"]["client_id"])
    page = _idp_returns(b, start, door)
    fields = dict(re.findall(r"name='(request|confirm)' value='([^']+)'", page.text))
    other = _browser().post("/api/oauth/authorize/confirm", data={**fields, "decision": "allow"})
    assert other.status_code == 400 and "expired" in other.text
    cancelled = _confirm(b, page, decision="deny")
    q = parse_qs(urlsplit(cancelled.headers["location"]).query)
    assert q["error"] == ["access_denied"] and q["state"] == [params["state"]] and "code" not in q
    assert _confirm(b, page).status_code == 400                         # spent


# ── the code (I5) ────────────────────────────────────────────────────────────

def test_a_code_works_once_and_a_replay_kills_what_it_issued(door):
    code, verifier, c = _sign_in(door)
    first = _redeem(code, verifier, c).json()
    replay = _redeem(code, verifier, c)
    assert replay.status_code == 400 and replay.json()["error"] == "invalid_grant"
    assert _manifest(first["access_token"]).status_code == 401
    assert _refresh(first["refresh_token"], c).json()["error"] == "invalid_grant"


@pytest.mark.parametrize("change", ["verifier", "redirect", "client", "expired", "resource"])
def test_a_code_is_bound_to_its_verifier_redirect_client_and_minute(door, change):
    code, verifier, c = _sign_in(door)
    kwargs = {}
    if change == "verifier":
        kwargs["code_verifier"] = secrets.token_urlsafe(48)
    if change == "redirect":
        kwargs["redirect_uri"] = "http://127.0.0.1:33418/x"
    if change == "client":
        c = door["confidential"]
    if change == "resource":
        kwargs["resource"] = settings.public_base_url.rstrip("/")
    if change == "expired":
        with system_connect() as conn:
            conn.execute("UPDATE agent_oauth_codes SET expires_at = now() - interval '1 second' WHERE code_hash = %s",
                         (hashlib.sha256(code.encode()).hexdigest(),))
            conn.commit()
    r = _redeem(code, verifier, c, **kwargs)
    assert r.status_code == 400 and r.json()["error"] in ("invalid_grant", "invalid_target"), (change, r.text)


def test_a_public_client_cannot_use_token_exchange(door):
    r = TestClient(app).post("/api/oauth/token", data={"grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "client_id": door["public"]["client_id"],
                                                       "subject_token": "x", "subject_token_type": "urn:ietf:params:oauth:token-type:id_token"})
    assert r.status_code == 400 and r.json()["error"] == "unauthorized_client"


# ── the kill switches (I7) ───────────────────────────────────────────────────

def _live_chain(door):
    code, verifier, c = _sign_in(door)
    return _redeem(code, verifier, c).json(), c


def _dead(t, c):
    return _manifest(t["access_token"]).status_code in (401, 403) and _refresh(t["refresh_token"], c).json().get("error") == "invalid_grant"


def test_withdrawing_allow_ends_the_chain(door, client):
    t, c = _live_chain(door)
    client.delete(f"/api/agents/oauth-clients/{c['client_id']}/grant", headers=as_member(door["ag"]["member"]))
    assert _dead(t, c)


def test_switching_the_agent_off_ends_the_chain_for_good(door, client):
    t, c = _live_chain(door)
    aid = door["ag"]["agent"]["agent_id"]
    cur = next(a for a in client.get("/api/agents", headers=as_member(ADMIN)).json()["agents"] if a["agent_id"] == aid)
    off = client.patch(f"/api/agents/{aid}", headers=as_member(ADMIN), json={"status": "suspended", "reason": "test", "row_version": cur["row_version"]})
    on = client.patch(f"/api/agents/{aid}", headers=as_member(ADMIN), json={"status": "active", "row_version": off.json()["row_version"]})
    assert on.status_code == 200
    assert _dead(t, c)                                                  # resuming the agent does not revive the chain


def test_revoking_the_client_ends_the_chain(door, client):
    t, c = _live_chain(door)
    client.post(f"/api/agents/oauth-clients/{c['client_id']}/revoke", headers=as_member(ADMIN))
    assert _manifest(t["access_token"]).status_code == 401
    assert _refresh(t["refresh_token"], c).status_code in (400, 401)


def test_ending_the_lawyers_sessions_ends_the_chain(door):
    from app.auth import sessions

    t, c = _live_chain(door)
    sessions.revoke_all(door["ag"]["member"])                           # a lost device, a password reset
    assert _dead(t, c)


def test_the_chain_ends_twelve_hours_after_the_sign_in(door):
    t, c = _live_chain(door)
    with system_connect() as conn:
        conn.execute("UPDATE agent_oauth_families SET expires_at = now() - interval '1 second' WHERE family_id = "
                     "(SELECT family_id FROM agent_oauth_refresh WHERE token_hash = %s)", (hashlib.sha256(t["refresh_token"].encode()).hexdigest(),))
        conn.commit()
    assert _refresh(t["refresh_token"], c).json()["error"] == "invalid_grant"


def test_the_app_revoking_its_refresh_token_ends_the_chain(door):
    t, c = _live_chain(door)
    r = TestClient(app).post("/api/oauth/revoke", data={"token": t["refresh_token"], "client_id": c["client_id"]})
    assert r.status_code == 200
    assert _dead(t, c)


# ── addresses, discovery ─────────────────────────────────────────────────────

def test_which_return_addresses_a_firm_may_register(monkeypatch):
    ok = ["https://claude.ai/api/mcp/auth_callback", "http://127.0.0.1:33418/", "http://[::1]:8080/cb"]
    for uri in ok:
        assert oauth_door.clean_redirect(uri)
    from app.agents import AgentError

    assert oauth_door.clean_redirect("http://localhost:33418/") == "http://localhost:33418/"     # F14: on by default
    monkeypatch.setattr(settings, "agent_oauth_allow_localhost", False)                       # a firm may turn it off
    for uri in ("http://localhost:33418/", "http://example.com/cb", "cursor://anysphere.cursor-mcp/oauth/callback", "https://a.example/#x",
                "https://user:pw@a.example/", "ftp://a.example/", ""):
        with pytest.raises(AgentError):
            oauth_door.clean_redirect(uri)
    with pytest.raises(AgentError):
        oauth_door.clean_redirect("http://localhost.evil.example:33418/")                      # the host must be localhost itself
    monkeypatch.setattr(settings, "agent_oauth_allow_localhost", True)
    with pytest.raises(AgentError):
        oauth_door.clean_redirect("http://localhost.evil.example:33418/")


def test_discovery_offers_the_door_only_when_it_is_on(client, monkeypatch):
    monkeypatch.setattr(settings, "feature_agent_oauth", True)
    monkeypatch.setattr(settings, "feature_agent_oauth_desktop", False)
    off = client.get("/.well-known/oauth-authorization-server").json()
    assert "authorization_endpoint" not in off and off["grant_types_supported"] == ["urn:ietf:params:oauth:grant-type:token-exchange"]
    assert client.get("/api/oauth/authorize?client_id=x").status_code == 400
    monkeypatch.setattr(settings, "feature_agent_oauth_desktop", True)
    on = client.get("/.well-known/oauth-authorization-server").json()
    assert on["authorization_endpoint"].endswith("/api/oauth/authorize") and on["code_challenge_methods_supported"] == ["S256"]
    assert {"authorization_code", "refresh_token"} <= set(on["grant_types_supported"]) and "none" in on["token_endpoint_auth_methods_supported"]
    assert on["authorization_response_iss_parameter_supported"] is True and "registration_endpoint" not in on


def test_a_public_client_cannot_be_made_while_the_door_is_off(ag, client, monkeypatch):
    monkeypatch.setattr(settings, "feature_agent_oauth", True)
    monkeypatch.setattr(settings, "feature_agent_oauth_desktop", False)
    r = client.post(f"/api/agents/{ag['agent']['agent_id']}/oauth-clients", headers=as_member(ADMIN), json={"public": True, "redirect_uris": [LOOPBACK]})
    assert r.status_code == 409


def test_the_confirmation_page_lets_its_form_end_at_the_registered_address_only(door):
    b = _browser()
    start, _v, _p = _authorize(b, door["public"]["client_id"])
    page = _idp_returns(b, start, door)
    csp = page.headers["content-security-policy"]
    assert "form-action 'self' http://127.0.0.1:33418" in csp and "default-src 'none'" in csp and "script-src" not in csp


def test_a_page_with_its_own_policy_gets_only_that_policy(door):
    r, _v, _p = _authorize(_browser(), "agc_doesnotexist")
    policies = [v for k, v in r.headers.multi_items() if k.lower() == "content-security-policy"]
    assert len(policies) == 1 and "style-src 'unsafe-inline'" in policies[0]



# ── owner decisions F14, F16, F17 ────────────────────────────────────────────

def test_f14_a_registered_localhost_port_signs_in_and_another_port_does_not(door, client):
    r = client.put(f"/api/agents/oauth-clients/{door['public']['client_id']}/redirects", headers=as_member(ADMIN),
                   json={"redirect_uris": [LOOPBACK, "http://localhost:43210/callback"]})
    assert r.status_code == 200, r.text
    c = {**door["public"], "redirect_uris": ["http://localhost:43210/callback"]}
    b = _browser()
    start, verifier, params = _authorize(b, c["client_id"], redirect="http://localhost:43210/callback")
    page = _idp_returns(b, start, door)
    assert "localhost:43210" in page.text                                     # the page shows that host and port
    back = _confirm(b, page)
    assert back.headers["location"].startswith("http://localhost:43210/callback?")
    code = parse_qs(urlsplit(back.headers["location"]).query)["code"][0]
    assert _redeem(code, verifier, c).status_code == 200
    other, _v, _p = _authorize(_browser(), c["client_id"], redirect="http://localhost:43211/callback")
    assert other.status_code == 400 and "location" not in other.headers      # F15: any other port is refused


def test_f16_the_idp_leg_uses_the_clients_own_app_and_refuses_without_one(door, client):
    door["who"]["idp_calls"].clear()
    _sign_in(door)
    call = door["who"]["idp_calls"][-1]
    assert call["client_id"] == door["public"]["app"] and "client_secret" not in call
    b = _browser()
    start, _v, _p = _authorize(b, door["public"]["client_id"])
    assert parse_qs(urlsplit(start.headers["location"]).query)["client_id"] == [door["public"]["app"]]
    # a token issued to another app is refused, even with Allow and a live IdP sign-in
    door["who"]["azp"] = "precentis-signin"
    refused = _idp_returns(b, start, door)
    assert refused.status_code == 403 and "Allow this sign-in" not in refused.text
    door["who"]["azp"] = None
    # no app registered: the door stops at once, no fallback to Precentis's own sign-in app
    with system_connect() as conn:
        conn.execute("DELETE FROM agent_oauth_idp_apps WHERE client_id = %s", (door["public"]["client_id"],))
        conn.commit()
    none, _v, _p = _authorize(_browser(), door["public"]["client_id"])
    assert none.status_code == 403 and "no app registered" in none.text and "location" not in none.headers


def test_f16_clearing_the_app_ends_a_live_sign_in_at_once(door, client):
    t, c = _live_chain(door)
    assert _manifest(t["access_token"]).status_code == 200
    r = client.put(f"/api/agents/oauth-clients/{c['client_id']}/idp-apps", headers=as_member(ADMIN), json={"idp_client_ids": []})
    assert r.status_code == 200, r.text
    assert _manifest(t["access_token"]).status_code == 401                   # the live access token, not just the next refresh
    assert _refresh(t["refresh_token"], c).json()["error"] == "invalid_grant"


def test_f16_swapping_in_a_different_app_ends_a_live_sign_in_at_once(door, client):
    t, c = _live_chain(door)
    r = client.put(f"/api/agents/oauth-clients/{c['client_id']}/idp-apps", headers=as_member(ADMIN),
                   json={"idp_client_ids": [f"other-{uuid.uuid4().hex[:6]}"]})
    assert r.status_code == 200, r.text
    assert _manifest(t["access_token"]).status_code == 401
    assert _refresh(t["refresh_token"], c).json()["error"] == "invalid_grant"


def test_f16_saving_the_same_app_list_leaves_live_sign_ins_alone(door, client):
    t, c = _live_chain(door)
    client.put(f"/api/agents/oauth-clients/{c['client_id']}/idp-apps", headers=as_member(ADMIN), json={"idp_client_ids": [c["app"]]})
    assert _manifest(t["access_token"]).status_code == 200


def test_f17_a_refresh_replayed_within_ten_seconds_gets_the_same_successor_then_reuse_kills(door):
    t, c = _live_chain(door)
    first = _refresh(t["refresh_token"], c)
    again = _refresh(t["refresh_token"], c)
    assert first.status_code == again.status_code == 200
    assert again.json() == first.json()                                       # one successor; nothing new minted
    successor = first.json()
    assert _manifest(successor["access_token"]).status_code == 200
    with system_connect() as conn:
        replays = conn.execute("SELECT count(*) AS n FROM audit_events WHERE action = 'agent.oauth.refresh_replayed' AND detail->>'client_id' = %s",
                               (c["client_id"],)).fetchone()["n"]
        issued = conn.execute("SELECT count(*) AS n FROM api_keys WHERE oauth_client_id = %s", (c["client_id"],)).fetchone()["n"]
    assert replays == 1 and issued == 2                                       # the redeem and one refresh: both uses recorded
    _end_grace(t["refresh_token"])
    third = _refresh(t["refresh_token"], c)
    assert third.json()["error"] == "invalid_grant"
    assert _manifest(successor["access_token"]).status_code == 401           # the family and its live token died


def test_f17_no_grace_for_another_client_or_after_a_kill_switch(door, client):
    t, c = _live_chain(door)
    _refresh(t["refresh_token"], c)
    stranger = _refresh(t["refresh_token"], door["confidential"], client_secret=door["confidential"]["client_secret"])
    assert stranger.status_code == 400 and stranger.json()["error"] == "invalid_grant"
    client.delete(f"/api/agents/oauth-clients/{c['client_id']}/grant", headers=as_member(door["ag"]["member"]))
    inside = _refresh(t["refresh_token"], c)                                  # still inside the 10 seconds
    assert inside.status_code == 400 and inside.json()["error"] == "invalid_grant"


def test_a_lawyer_sees_their_live_sign_ins_and_ends_one(door, client):
    t, c = _live_chain(door)
    mine = client.get("/api/agents/sign-ins", headers=as_member(door["ag"]["member"])).json()["sign_ins"]
    row = next(s for s in mine if s["client_id"] == c["client_id"])
    assert row["label"] == "VS Code" and row["agent_name"] == door["ag"]["agent"]["name"]
    others = client.get("/api/agents/sign-ins", headers=as_member(door["ag"]["lead"])).json()["sign_ins"]
    assert all(x["family_id"] != row["family_id"] for x in others)
    assert client.delete(f"/api/agents/sign-ins/{row['family_id']}", headers=as_member(door["ag"]["lead"])).status_code == 404
    assert client.delete(f"/api/agents/sign-ins/{row['family_id']}", headers=as_member(door["ag"]["member"])).status_code == 200
    assert _dead(t, c)
