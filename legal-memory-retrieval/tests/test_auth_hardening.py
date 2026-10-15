"""Plan 25, part A: the fixes from the 16 October auth review, each tested against the real database.

- A1 anonymous refusals are throttled in the hash-chained audit trail;
- A2 session revocation and the raw audit stream follow the firm's roles, not the old ``is_admin`` flag;
- A3 development secrets are named by the production check; the signed export needs audit.read;
- A4 sign-in is tied to the provider's (issuer, subject), email only links the first time;
- A5 API keys have a scope, an end and can be revoked; people make read/MCP keys for themselves;
- A7 an Office add-in signs in with a one-time ticket and reaches only /api/addin/;
- A8 an unknown "is this person active" is a 503, not a yes.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app import access
from app.api.main import app
from app.auth import deps, handoff, keys, sessions
from app.config import settings
from app.db.connection import connect
from tests.conftest import as_member
from tests.test_oidc_sessions import ISSUER, _sign_in, idp  # noqa: F401  (fixture)


def _holders(conn, role: str, alone: bool = True) -> list[str]:
    ids = [r["member_id"] for r in conn.execute(
        "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = %s AND m.active ORDER BY 1",
        (role,))]
    return [m for m in ids if not alone or access.member_roles(conn, m) == [role]]


@pytest.fixture
def cast(client, seeded):
    with connect() as conn:
        admins = [m for m in _holders(conn, "firm_admin", alone=False) if access.has_permission(conn, m, "users.manage")]
        earners = _holders(conn, "fee_earner")
    if not admins or not earners:
        pytest.skip("needs an administrator and a fee earner")
    made: list[str] = []

    def hire(roles: list[str]) -> str:
        r = client.post("/api/people", headers=as_member(admins[0]),
                        json={"name": f"Auth Test {uuid.uuid4().hex[:6]}", "role": "Staff", "roles": roles})
        assert r.status_code == 201, r.text
        made.append(r.json()["member_id"])
        return made[-1]

    yield {"admin": admins[0], "earner": earners[0], "hire": hire}
    with connect() as conn:
        for mid in made:
            for t in ("member_roles", "api_keys", "auth_sessions", "auth_handoff_tickets", "member_identities"):
                conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (mid,))
            conn.execute("DELETE FROM members WHERE member_id = %s", (mid,))
        conn.commit()


@pytest.fixture
def auth_on(monkeypatch):
    monkeypatch.setattr(settings, "auth_enabled", True)
    deps._anon_seen.clear()
    yield
    deps._anon_seen.clear()


@pytest.fixture
def issued():
    """Keys a test makes; removed afterwards."""
    ids: list[str] = []

    def make(member: str, scope: str, days: int | None = 1, label: str = "test") -> str:
        with connect() as conn:
            k = keys.issue(conn, member, scope=scope, days=days, label=label)
        ids.append(k["key_id"])
        return k["key"]
    yield make
    with connect() as conn:
        conn.execute("DELETE FROM api_keys WHERE key_id = ANY(%s)", (ids,))
        conn.commit()


def _audit_count(action: str, reason: str) -> int:
    with connect() as conn:
        return conn.execute("SELECT count(*) AS n FROM audit_events WHERE action = %s AND detail->>'reason' = %s",
                            (action, reason)).fetchone()["n"]


# ── A1 ───────────────────────────────────────────────────────────────────────

def test_anonymous_refusals_are_written_to_the_trail_once_per_window(client, auth_on):
    before = _audit_count("auth.request", "invalid api key")
    for _ in range(5):
        assert client.get("/api/matters", headers={"X-Api-Key": f"nope-{uuid.uuid4().hex}"}).status_code == 401
    assert _audit_count("auth.request", "invalid api key") == before + 1
    # A refusal tied to a person is always written.
    assert deps._anon_seen  # the four suppressed refusals are counted for the next entry


# ── A2 ───────────────────────────────────────────────────────────────────────

def test_revoking_sessions_and_reading_the_raw_audit_stream_follow_roles(client, cast):
    appointed = cast["hire"](["firm_admin"])           # an administrator made in Admin → Roles (is_admin stays false)
    flagged = cast["hire"](["fee_earner"])             # the old flag set, no role
    with connect() as conn:
        conn.execute("UPDATE members SET is_admin = true WHERE member_id = %s", (flagged,))
        conn.commit()
    target = cast["earner"]
    assert client.post(f"/api/auth/members/{target}/revoke-sessions", headers=as_member(appointed)).status_code == 200
    assert client.post(f"/api/auth/members/{target}/revoke-sessions", headers=as_member(flagged)).status_code == 403
    assert client.get("/api/audit/events?limit=1", headers=as_member(appointed)).status_code == 200
    assert client.get("/api/audit/events?limit=1", headers=as_member(flagged)).status_code == 403


# ── A3 ───────────────────────────────────────────────────────────────────────

def test_development_secrets_and_open_dev_mode_are_named_by_the_production_check():
    from app.config import Settings

    problems = "\n".join(Settings(auth_enabled=False, dev_auth_any_host=True, user_api_keys_encryption_secret="",
                                   download_signing_secret="").production_problems())
    assert "USER_API_KEYS_ENCRYPTION_SECRET" in problems and "DOWNLOAD_SIGNING_SECRET" in problems and "DEV_AUTH_ANY_HOST" in problems
    problems = "\n".join(Settings(user_api_keys_encryption_secret="a" * 40, download_signing_secret="b" * 40).production_problems())
    assert "USER_API_KEYS_ENCRYPTION_SECRET" not in problems and "DOWNLOAD_SIGNING_SECRET" not in problems
    # An empty value (an example env file loaded as-is) or a short one is not a secret.
    problems = "\n".join(Settings(user_api_keys_encryption_secret="", download_signing_secret="short").production_problems())
    assert "USER_API_KEYS_ENCRYPTION_SECRET" in problems and "DOWNLOAD_SIGNING_SECRET" in problems


def test_the_signed_export_is_for_people_who_may_read_the_audit_trail(client, cast):
    body = {"title": "t", "files": [{"path": "a.txt", "content": "made up"}], "metadata": {}}
    assert client.post("/api/audit/export-bundle", headers=as_member(cast["earner"]), json=body).status_code == 403
    assert client.post("/api/audit/export-bundle", headers=as_member(cast["admin"]), json=body).status_code == 200


# ── A4 ───────────────────────────────────────────────────────────────────────

def test_sign_in_links_the_account_once_and_an_address_alone_cannot_move_it(idp):  # noqa: F811
    browser, location = _sign_in(idp)
    assert location == "/ui/matters"
    with connect() as conn:
        link = conn.execute("SELECT member_id, subject FROM member_identities WHERE issuer = %s", (ISSUER,)).fetchone()
    assert link["member_id"] == "MEM-00001" and link["subject"] == "idp-user-1"

    # The provider later reports another address for the same account: still the same person.
    idp.claims_override = {"email": "renamed@example.test"}
    _, location = _sign_in(idp)
    assert location == "/ui/matters"

    # A different account presenting the linked person's address is refused.
    idp.claims_override = {"sub": "someone-else"}
    _, location = _sign_in(idp)
    assert location == "/ui/?signin=failed"


def test_a_sign_in_from_another_microsoft_tenant_is_refused(idp, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "oidc_tenant_id", "firm-tenant")
    idp.claims_override = {"tid": "other-tenant"}
    _, location = _sign_in(idp)
    assert location == "/ui/?signin=failed"
    idp.claims_override = {"tid": "firm-tenant"}
    _, location = _sign_in(idp)
    assert location == "/ui/matters"


# ── A5 ───────────────────────────────────────────────────────────────────────

def test_keys_reach_only_what_their_scope_allows(client, auth_on, cast, issued):
    me = cast["earner"]
    mcp, read, full = issued(me, "mcp"), issued(me, "read"), issued(me, "full")
    assert client.get("/api/matters?limit=1", headers={"X-Api-Key": full}).status_code == 200
    assert client.get("/api/matters?limit=1", headers={"X-Api-Key": read}).status_code == 200
    assert client.get("/api/matters?limit=1", headers={"X-Api-Key": mcp}).status_code == 403
    assert client.put("/api/me/follows/matter/MTR-NOPE", headers={"X-Api-Key": read}).status_code == 403
    assert client.post("/api/me/keys", headers={"X-Api-Key": mcp}, json={"label": "x"}).status_code == 403


def test_expired_and_revoked_keys_stop_working(client, auth_on, cast, issued):
    me = cast["earner"]
    key = issued(me, "full")
    assert client.get("/api/matters?limit=1", headers={"X-Api-Key": key}).status_code == 200
    with connect() as conn:
        conn.execute("UPDATE api_keys SET expires_at = now() - interval '1 minute' WHERE key_hash = %s", (deps._hash_key(key),))
        conn.commit()
    r = client.get("/api/matters?limit=1", headers={"X-Api-Key": key})
    assert r.status_code == 401 and "expired" in r.text
    other = issued(me, "full")
    with connect() as conn:
        conn.execute("UPDATE api_keys SET revoked_at = now() WHERE key_hash = %s", (deps._hash_key(other),))
        conn.commit()
    assert "revoked" in client.get("/api/matters?limit=1", headers={"X-Api-Key": other}).text


def test_people_make_list_and_revoke_their_own_mcp_keys(client, cast):
    me = cast["hire"](["fee_earner"])
    refused = client.post("/api/me/keys", headers=as_member(me), json={"label": "x", "scope": "full", "days": 5})
    assert refused.status_code == 422  # only read or mcp can be asked for
    too_long = client.post("/api/me/keys", headers=as_member(me), json={"label": "x", "scope": "mcp", "days": 365})
    assert too_long.status_code == 422
    made = client.post("/api/me/keys", headers=as_member(me), json={"label": "Claude on my laptop", "scope": "mcp", "days": 30})
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["key"].startswith("pk_mcp_") and body["scope"] == "mcp" and body["expires_at"]
    listed = client.get("/api/me/keys", headers=as_member(me)).json()["items"]
    assert [k["key_id"] for k in listed] == [body["key_id"]] and "key" not in listed[0] and listed[0]["live"]
    assert client.delete(f"/api/me/keys/{body['key_id']}", headers=as_member(me)).status_code == 204
    assert client.get("/api/me/keys", headers=as_member(me)).json()["items"][0]["live"] is False
    assert client.delete(f"/api/me/keys/{body['key_id']}", headers=as_member(me)).status_code == 404


# ── A7 ───────────────────────────────────────────────────────────────────────

def test_an_add_in_signs_in_with_a_one_time_ticket_and_reaches_only_its_routes(client, cast):
    me = cast["hire"](["fee_earner"])
    t = client.post("/api/auth/handoff/ticket", headers=as_member(me))
    assert t.status_code == 200, t.text
    ticket = t.json()["ticket"]
    first = client.post("/api/auth/handoff/exchange", json={"ticket": ticket})
    assert first.status_code == 200 and first.json()["member_id"] == me
    assert client.post("/api/auth/handoff/exchange", json={"ticket": ticket}).status_code == 401  # once only
    token = first.json()["token"]
    bearer = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/addin/me", headers=bearer).json()["member_id"] == me
    # Outside the add-in's routes the session is refused, with sign-in on or off.
    assert client.get("/api/matters?limit=1", headers=bearer).status_code in (401, 403)
    with connect() as conn:
        assert conn.execute("SELECT kind FROM auth_sessions WHERE member_id = %s", (me,)).fetchone()["kind"] == "addin"
    # Signing out ends it.
    assert client.post("/api/auth/addin/logout", headers=bearer).status_code == 204
    assert client.get("/api/addin/me", headers=bearer).status_code == 401


def test_an_add_in_session_never_works_as_a_browser_cookie(client, cast, monkeypatch):
    me = cast["hire"](["fee_earner"])
    monkeypatch.setattr(settings, "auth_enabled", True)
    token, _ = sessions.create_token(me, kind="addin", hours=1)
    jar = TestClient(app)
    jar.cookies.set(sessions.SESSION_COOKIE, token)
    assert jar.get("/api/matters?limit=1").status_code == 401


def test_a_ticket_for_a_deactivated_person_is_worthless(client, cast):
    me = cast["hire"](["fee_earner"])
    ticket, _ = handoff.create_ticket(me)
    with connect() as conn:
        conn.execute("UPDATE members SET active = false WHERE member_id = %s", (me,))
        conn.commit()
    assert client.post("/api/auth/handoff/exchange", json={"ticket": ticket}).status_code == 401


# ── A8 ───────────────────────────────────────────────────────────────────────

def test_an_unknown_active_state_is_a_503_not_a_yes(client, monkeypatch, cast):
    me = cast["hire"](["fee_earner"])
    deps.forget_active(me)

    def broken(*_a, **_k):
        raise RuntimeError("database down")
    import app.db.connection as db
    monkeypatch.setattr(db, "connect", broken)
    assert client.get("/api/matters?limit=1", headers=as_member(me)).status_code == 503
