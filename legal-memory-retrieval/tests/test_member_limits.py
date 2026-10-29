"""Plan 36: daily usage limits and account expiry for investor and trial accounts."""
from __future__ import annotations

import io

import pytest

from app import usage
from app.db.connection import connect
from tests.conftest import as_member
from tests.test_agent_protocol import _signed_in

ADMIN = "MEM-00011"


@pytest.fixture()
def person(client):
    """A fee earner with no limits, cleaned up afterwards."""
    with connect() as conn:
        row = conn.execute("""SELECT m.member_id FROM members m JOIN member_roles r USING (member_id)
                               WHERE r.role_key = 'fee_earner' AND m.active AND NOT coalesce(m.is_service, false) ORDER BY 1 LIMIT 1""").fetchone()
    if row is None:
        pytest.skip("needs a fee earner")
    member = row["member_id"]

    def reset():
        with connect() as conn:
            conn.execute("DELETE FROM member_limits WHERE member_id = %s", (member,))
            conn.execute("DELETE FROM member_usage WHERE member_id = %s", (member,))
            conn.execute("UPDATE members SET expires_at = NULL WHERE member_id = %s", (member,))
            conn.commit()
        from app.auth.deps import forget_active

        forget_active(member)
    reset()
    yield member
    reset()


def _limits(client, member, **body):
    r = client.put(f"/api/people/{member}/limits", json=body, headers=as_member(ADMIN))
    assert r.status_code == 200, r.text
    return r.json()


def test_ai_requests_stop_at_the_daily_limit_with_a_clear_message(client, person):
    _limits(client, person, daily_ai_requests=2)
    codes = [client.post("/api/answers", json={}, headers=as_member(person)).status_code for _ in range(3)]
    assert codes[:2] != [429, 429] and codes[2] == 429
    third = client.post("/api/answers", json={}, headers=as_member(person))
    assert third.status_code == 429 and "today's limit for AI requests (2)" in third.json()["detail"] and int(third.headers["retry-after"]) > 0
    assert client.get("/api/matters?limit=1", headers=as_member(person)).status_code == 200      # the rest of the product still works


def test_reading_does_not_count_and_others_are_not_limited(client, person):
    _limits(client, person, daily_ai_requests=1)
    for _ in range(3):
        client.get("/api/answers/health", headers=as_member(person))
    with connect() as conn:
        assert usage.used_today(conn, person)["ai_requests"] == 0
    assert client.post("/api/answers", json={}, headers=as_member(ADMIN)).status_code != 429


def test_uploads_count_files(client, person):
    _limits(client, person, daily_uploads=1)
    files = [("files", (f"note{i}.txt", io.BytesIO(b"hello"), "text/plain")) for i in range(2)]
    r = client.post("/api/uploads/batches", data={"container_kind": "library"}, files=files, headers=as_member(person))
    assert r.status_code == 429 and "file uploads" in r.json()["detail"]


def test_requests_from_ai_tools_count_against_the_person(client, person):
    _limits(client, person, daily_agent_calls=2)
    made = client.post("/api/keys", json={"label": "limit test", "scopes": ["context"], "expires_in_days": 1}, headers=as_member(person))
    assert made.status_code in (200, 201), made.text
    secret = made.json()["secret"]
    with _signed_in() as web:
        codes = [web.get("/api/context/health", headers={"X-Api-Key": secret}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    client.delete(f"/api/keys/{made.json()['key_id']}", headers=as_member(person))


def test_model_tokens_are_recorded_and_stop_the_next_ai_request(client, person):
    _limits(client, person, daily_ai_tokens=100)
    usage.set_member(person)
    with connect() as conn:
        conn.execute("SELECT set_config('app.firm_id', (SELECT firm_id FROM members WHERE member_id = %s), false)", (person,))
    from app.db.firm_context import use_firm
    from app.auth.deps import firm_of

    with use_firm(firm_of(person)):
        usage.record_tokens(150)
    usage.set_member(None)
    r = client.post("/api/answers", json={}, headers=as_member(person))
    assert r.status_code == 429 and "model tokens" in r.json()["detail"]


def test_an_expired_account_is_refused_and_restored(client, person):
    _limits(client, person, expires_at="2020-01-01T00:00:00Z")
    r = client.get("/api/matters?limit=1", headers=as_member(person))
    assert r.status_code == 403 and "access period has ended" in r.json()["detail"]
    _limits(client, person, expires_at=None)
    assert client.get("/api/matters?limit=1", headers=as_member(person)).status_code == 200


def test_a_person_sees_their_own_use_and_only_admins_set_limits(client, person):
    _limits(client, person, daily_ai_requests=5, expires_at="2099-01-01T00:00:00Z")
    me = client.get("/api/me/usage", headers=as_member(person)).json()
    ai = next(k for k in me["kinds"] if k["kind"] == "ai_requests")
    assert ai["limit"] == 5 and ai["used"] == 0 and me["expires_at"].startswith("2099")
    assert client.put(f"/api/people/{person}/limits", json={"daily_ai_requests": 99}, headers=as_member(person)).status_code == 403
    assert client.put(f"/api/people/{person}/limits", json={"daily_ai_requests": -1}, headers=as_member(ADMIN)).status_code == 422
    assert client.put(f"/api/people/{person}/limits", json={"expires_at": "tomorrow"}, headers=as_member(ADMIN)).status_code == 422


def test_the_firm_setting_is_the_default_and_a_persons_own_limit_wins(client, person):
    with connect() as conn:
        conn.execute("""INSERT INTO firm_settings (key, value) VALUES ('limits.daily_ai_requests', '1'::jsonb)
                        ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value""")
        conn.commit()
    try:
        with connect() as conn:
            assert usage.limit_for(conn, person, "ai_requests") == 1
        _limits(client, person, daily_ai_requests=10)
        with connect() as conn:
            assert usage.limit_for(conn, person, "ai_requests") == 10
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM firm_settings WHERE key = 'limits.daily_ai_requests'")
            conn.commit()
