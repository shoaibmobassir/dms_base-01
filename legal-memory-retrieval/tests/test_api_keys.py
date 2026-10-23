"""Keys for programs: made, scoped, expired, revoked, rotated, and recorded on the trail (plan 25 S3)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.auth import keys
from app.config import settings
from app.db.connection import connect

PERSON, OTHER, ADMIN = "MEM-00001", "MEM-00002", "MEM-00011"


@pytest.fixture
def made(seeded):
    ids: list[str] = []
    yield ids
    with connect() as conn:
        conn.execute("DELETE FROM api_keys WHERE key_id = ANY(%s)", (ids,))
        conn.commit()


def _issue(client, made, who=PERSON, **body):
    body.setdefault("label", "Test key")
    r = client.post("/api/keys", json=body, headers={"X-Member-Id": who})
    assert r.status_code == 201, r.text
    made.append(r.json()["key_id"])
    return r.json()


def _signed_in(monkeypatch):
    monkeypatch.setattr(settings, "auth_enabled", True)
    return TestClient(app)


def test_a_key_is_shown_once_and_works_as_its_holder(client, made, monkeypatch):
    k = _issue(client, made)
    assert k["secret"].startswith("prc_") and k["prefix"] == k["secret"][:10]
    listed = client.get("/api/keys", headers={"X-Member-Id": PERSON}).json()["items"]
    mine = next(i for i in listed if i["key_id"] == k["key_id"])
    assert "secret" not in mine and mine["label"] == "Test key"
    web = _signed_in(monkeypatch)
    me = web.get("/api/people/me", headers={"X-Api-Key": k["secret"]})
    assert me.status_code == 200 and me.json()["person"]["member_id"] == PERSON
    with connect() as conn:
        assert conn.execute("SELECT last_used_at FROM api_keys WHERE key_id = %s", (k["key_id"],)).fetchone()["last_used_at"]


def test_a_read_key_cannot_change_anything(client, made, monkeypatch):
    k = _issue(client, made, scopes=["read"])
    web = _signed_in(monkeypatch)
    assert web.get("/api/matters", headers={"X-Api-Key": k["secret"]}).status_code == 200
    r = web.delete(f"/api/keys/{k['key_id']}", headers={"X-Api-Key": k["secret"]})
    assert r.status_code == 403 and "scope" in r.text


def test_an_ai_client_key_reaches_only_its_endpoint(client, made, monkeypatch):
    k = _issue(client, made, scopes=["mcp"])
    web = _signed_in(monkeypatch)
    assert web.get("/api/people/me", headers={"X-Api-Key": k["secret"]}).status_code == 403
    holder = keys.Holder(key_id="KEY-X", member_id=PERSON, kind="person", scopes=("mcp",))
    assert keys.permits(holder, "POST", "/api/mcp/") and not keys.permits(holder, "GET", "/api/documents")


def test_an_agent_key_reaches_the_context_api_and_the_ai_endpoint_only(client, made, monkeypatch):
    k = _issue(client, made, scopes=["context"])
    web = _signed_in(monkeypatch)
    assert web.get("/api/people/me", headers={"X-Api-Key": k["secret"]}).status_code == 403
    assert web.delete(f"/api/keys/{k['key_id']}", headers={"X-Api-Key": k["secret"]}).status_code == 403
    holder = keys.Holder(key_id="KEY-X", member_id=PERSON, kind="person", scopes=("context",))
    assert keys.permits(holder, "POST", "/api/context/search") and keys.permits(holder, "GET", "/api/context/items/DOC-1/why")
    assert keys.permits(holder, "POST", "/api/mcp/")
    assert not keys.permits(holder, "POST", "/api/documents") and not keys.permits(holder, "GET", "/api/matters")


def test_a_revoked_or_expired_key_stops_working(client, made, monkeypatch):
    a, b = _issue(client, made), _issue(client, made)
    assert client.delete(f"/api/keys/{a['key_id']}", headers={"X-Member-Id": PERSON}).json()["revoked"]
    with connect() as conn:
        conn.execute("UPDATE api_keys SET expires_at = now() - interval '1 minute' WHERE key_id = %s", (b["key_id"],))
        conn.commit()
    web = _signed_in(monkeypatch)
    for k in (a, b):
        assert web.get("/api/people/me", headers={"X-Api-Key": k["secret"]}).status_code == 401


def test_rotating_gives_a_new_secret_and_ends_the_old(client, made, monkeypatch):
    old = _issue(client, made, label="Rotate me", scopes=["read"])
    new = client.post(f"/api/keys/{old['key_id']}/rotate", headers={"X-Member-Id": PERSON}).json()
    made.append(new["key_id"])
    assert new["label"] == "Rotate me" and new["scopes"] == ["read"] and new["secret"] != old["secret"]
    web = _signed_in(monkeypatch)
    assert web.get("/api/people/me", headers={"X-Api-Key": old["secret"]}).status_code == 401
    assert web.get("/api/people/me", headers={"X-Api-Key": new["secret"]}).status_code == 200


def test_only_the_holder_or_a_key_manager_can_revoke(client, made):
    k = _issue(client, made)
    assert client.delete(f"/api/keys/{k['key_id']}", headers={"X-Member-Id": OTHER}).status_code == 404
    assert client.get("/api/keys/all", headers={"X-Member-Id": OTHER}).status_code == 403
    everyone = client.get("/api/keys/all", headers={"X-Member-Id": ADMIN}).json()["items"]
    assert k["key_id"] in {i["key_id"] for i in everyone}
    assert client.delete(f"/api/keys/{k['key_id']}", headers={"X-Member-Id": ADMIN}).status_code == 200


def test_a_personal_key_cannot_ask_for_a_service_scope(client, seeded):
    r = client.post("/api/keys", json={"label": "sneaky", "scopes": ["sync"]}, headers={"X-Member-Id": PERSON})
    assert r.status_code == 422


def test_what_a_key_does_is_recorded_with_the_key(client, made, monkeypatch):
    k, other = _issue(client, made), _issue(client, made, label="to stop")
    web = _signed_in(monkeypatch)
    r = web.delete(f"/api/keys/{other['key_id']}", headers={"X-Api-Key": k["secret"]})
    assert r.status_code == 200
    with connect() as conn:
        row = conn.execute("SELECT member_id, detail FROM audit_events WHERE action = 'apikey.revoke' AND object_id = %s",
                           (other["key_id"],)).fetchone()
    assert row["member_id"] == PERSON and row["detail"]["via_key"] == k["key_id"]


def test_a_key_cannot_make_another_key(client, made, monkeypatch):
    k = _issue(client, made)
    web = _signed_in(monkeypatch)
    for path in ("/api/keys", f"/api/keys/{k['key_id']}/rotate", "/api/keys/service-accounts"):
        body = {"label": "successor"} if path == "/api/keys" else {"purpose": "sync"}
        r = web.post(path, json=body, headers={"X-Api-Key": k["secret"]})
        assert r.status_code == 403 and "signed in" in r.text, (path, r.status_code, r.text)


def test_a_service_account_key_works_on_its_routes_only(client, made, monkeypatch):
    made_sa = client.post("/api/keys/service-accounts", json={"purpose": "sync", "name": "Billing sync test"},
                          headers={"X-Member-Id": ADMIN})
    assert made_sa.status_code == 201, made_sa.text
    sa = made_sa.json()
    made.append(sa["key_id"])
    assert client.post("/api/keys/service-accounts", json={"purpose": "sync"}, headers={"X-Member-Id": PERSON}).status_code == 403
    web = _signed_in(monkeypatch)
    assert web.get("/api/matters", headers={"X-Api-Key": sa["secret"]}).status_code == 403
    with connect() as conn:
        row = conn.execute("SELECT is_service, active FROM members WHERE member_id = %s", (sa["member_id"],)).fetchone()
        roles = [r["role_key"] for r in conn.execute("SELECT role_key FROM member_roles WHERE member_id = %s", (sa["member_id"],))]
        conn.execute("UPDATE members SET active = false WHERE member_id = %s", (sa["member_id"],))
        conn.commit()
    assert row["is_service"] and roles == ["integration"]


def test_the_firm_can_switch_personal_keys_off(client, seeded):
    try:
        assert client.put("/api/settings/auth.personal_keys", json={"value": False}, headers={"X-Member-Id": ADMIN}).status_code == 200
        r = client.post("/api/keys", json={"label": "not now"}, headers={"X-Member-Id": PERSON})
        assert r.status_code == 403
    finally:
        client.delete("/api/settings/auth.personal_keys", headers={"X-Member-Id": ADMIN})


def test_sign_in_settings_need_the_sign_in_permission(client, seeded):
    # How people sign in is held by auth.manage, not by the general settings permission.
    r = client.put("/api/settings/auth.password_enabled", json={"value": True}, headers={"X-Member-Id": PERSON})
    assert r.status_code == 403 and "auth.manage" in r.text
