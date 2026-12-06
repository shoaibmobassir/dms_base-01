"""Email and password sign-in with an authenticator code (plan 25 S4)."""
from __future__ import annotations

import time
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.auth import local, mailer, throttle, totp
from app.config import settings
from app.db.connection import connect

ADMIN = "MEM-00011"
GOOD = "a long walk to the harbour at dawn"


@pytest.fixture
def person(seeded, client, monkeypatch):
    """Someone in the seeded firm, invited to set a password; passwords switched on for the firm."""
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(settings, "session_cookie_secure", False)  # the test client speaks plain http
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: sent.append((to, subject, body)) or True)
    monkeypatch.setattr(throttle, "_client", lambda: None)  # count in this process, starting from nothing
    throttle._local.clear()
    with connect() as conn:
        row = conn.execute("SELECT member_id, email FROM members WHERE active AND email IS NOT NULL AND NOT is_service"
                           " AND firm_id = 'FIRM-00001' AND member_id <> %s ORDER BY member_id LIMIT 1", (ADMIN,)).fetchone()
        # With more than one firm on the server (tests/test_firms_rls.py makes one), sign-in finds the firm by the
        # address's domain: register it for the seeded firm, as a firm administrator would.
        domain = row["email"].lower().rsplit("@", 1)[1]
    with connect("system") as conn:
        added = conn.execute("INSERT INTO firm_domains (domain, firm_id, verified_at) VALUES (%s, 'FIRM-00001', now()) "
                             "ON CONFLICT (domain) DO NOTHING RETURNING domain", (domain,)).fetchone()
        conn.commit()
    _clear(row["member_id"])  # whatever an earlier run (or the browser tests) left
    for key, value in (("auth.password_enabled", True), ("auth.require_mfa", True)):
        assert client.put(f"/api/settings/{key}", json={"value": value}, headers={"X-Member-Id": ADMIN}).status_code == 200
    yield {"member_id": row["member_id"], "email": row["email"].lower(), "sent": sent}
    for key in ("auth.password_enabled", "auth.require_mfa"):
        client.delete(f"/api/settings/{key}", headers={"X-Member-Id": ADMIN})
    _clear(row["member_id"])
    throttle._local.clear()
    if added:
        with connect("system") as conn:
            conn.execute("DELETE FROM firm_domains WHERE domain = %s", (domain,))
            conn.commit()


def _clear(member_id: str) -> None:
    with connect() as conn:
        for t in ("member_credentials", "member_totp", "member_recovery_codes", "password_tokens", "auth_mfa_challenges"):
            conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (member_id,))
        conn.commit()


def _token(link: str) -> str:
    return parse_qs(urlparse(link).query)["token"][0]


def _emailed_link(person) -> str:
    """The set-password link from the last email sent to the person."""
    body = person["sent"][-1][2]
    return next(word for word in body.split() if "set-password?token=" in word)


def _browser() -> TestClient:
    return TestClient(app)


def _set_password(client, person, password=GOOD):
    r = client.post(f"/api/auth/members/{person['member_id']}/password-invite", headers={"X-Member-Id": ADMIN})
    assert r.status_code == 200, r.text
    assert person["sent"] and person["sent"][-1][0] == person["email"]
    assert "link" not in r.json()  # emailed, so not shown to the administrator
    return _browser().post("/api/auth/password/set", json={"token": _token(_emailed_link(person)), "password": password})


def test_an_invite_link_sets_a_password_once(client, person):
    client.post(f"/api/auth/members/{person['member_id']}/password-invite", headers={"X-Member-Id": ADMIN})
    token = _token(_emailed_link(person))
    web = _browser()
    assert web.post("/api/auth/password/set", json={"token": token, "password": "short"}).status_code == 422
    assert web.post("/api/auth/password/set", json={"token": token, "password": GOOD}).status_code == 200
    assert web.post("/api/auth/password/set", json={"token": token, "password": GOOD + "!"}).status_code == 410


def test_only_people_managers_can_invite(client, person):
    r = client.post(f"/api/auth/members/{person['member_id']}/password-invite", headers={"X-Member-Id": "MEM-00002"})
    assert r.status_code == 403


def test_first_sign_in_sets_up_the_authenticator_and_gives_recovery_codes(client, person, monkeypatch):
    assert _set_password(client, person).status_code == 200
    monkeypatch.setattr(settings, "auth_enabled", True)
    web = _browser()
    step = web.post("/api/auth/password", json={"email": person["email"], "password": GOOD}).json()
    assert step["code_required"] and step["enroll"]["uri"].startswith("otpauth://totp/")
    assert "precentis_session" not in web.cookies  # nothing until the code
    code = totp.code_at(step["enroll"]["secret"])
    done = web.post("/api/auth/password/code", json={"challenge": step["challenge"], "code": code})
    assert done.status_code == 200 and len(done.json()["recovery_codes"]) == 10
    assert web.get("/api/auth/session").json()["person"]["member_id"] == person["member_id"]
    with connect() as conn:
        amr = conn.execute("SELECT amr FROM auth_sessions WHERE member_id = %s ORDER BY created_at DESC LIMIT 1",
                           (person["member_id"],)).fetchone()["amr"]
    assert amr == "pwd+otp"
    # The same code cannot be used twice.
    again = web.post("/api/auth/password", json={"email": person["email"], "password": GOOD}).json()
    assert web.post("/api/auth/password/code", json={"challenge": again["challenge"], "code": code}).status_code == 401
    # A recovery code works once.
    rc = done.json()["recovery_codes"][0]
    third = web.post("/api/auth/password", json={"email": person["email"], "password": GOOD}).json()
    assert web.post("/api/auth/password/code", json={"challenge": third["challenge"], "code": rc}).status_code == 200
    fourth = web.post("/api/auth/password", json={"email": person["email"], "password": GOOD}).json()
    assert web.post("/api/auth/password/code", json={"challenge": fourth["challenge"], "code": rc}).status_code == 401


def test_a_wrong_password_says_the_same_as_an_unknown_email(client, person):
    _set_password(client, person)
    web = _browser()
    wrong = web.post("/api/auth/password", json={"email": person["email"], "password": "not the password at all"})
    nobody = web.post("/api/auth/password", json={"email": "nobody@nowhere.example", "password": "not the password at all"})
    assert wrong.status_code == nobody.status_code == 401
    assert wrong.json()["detail"] == nobody.json()["detail"]


def test_repeated_wrong_passwords_lock_the_account(client, person):
    _set_password(client, person)
    web = _browser()
    for _ in range(local.LOCK_AFTER):
        web.post("/api/auth/password", json={"email": person["email"], "password": "wrong wrong wrong"})
    locked = web.post("/api/auth/password", json={"email": person["email"], "password": GOOD})
    # Even the right password is refused while locked, with the answer any failure gets (no "locked": that
    # would tell a stranger the account exists).
    assert locked.status_code == 401 and locked.json()["detail"] == local.FAILED


def test_passwords_are_off_unless_the_firm_switches_them_on(client, person):
    _set_password(client, person)
    client.put("/api/settings/auth.password_enabled", json={"value": False}, headers={"X-Member-Id": ADMIN})
    r = _browser().post("/api/auth/password", json={"email": person["email"], "password": GOOD})
    assert r.status_code == 403


def test_without_a_required_code_a_password_signs_in_directly(client, person):
    _set_password(client, person)
    client.put("/api/settings/auth.require_mfa", json={"value": False}, headers={"X-Member-Id": ADMIN})
    r = _browser().post("/api/auth/password", json={"email": person["email"], "password": GOOD})
    assert r.status_code == 200 and r.json()["signed_in"] and "precentis_session" in r.cookies


def test_forgot_password_answers_the_same_and_resets_once(client, person):
    _set_password(client, person)
    web = _browser()
    a = web.post("/api/auth/password/forgot", json={"email": person["email"]})
    b = web.post("/api/auth/password/forgot", json={"email": "nobody@nowhere.example"})
    assert a.status_code == b.status_code == 202 and a.json() == b.json()
    link = next(body for to, subject, body in person["sent"] if subject.startswith("Reset"))
    token = link.split("token=")[1].split()[0]
    assert web.post("/api/auth/password/set", json={"token": token, "password": GOOD + " again"}).json()["purpose"] == "reset"
    client.put("/api/settings/auth.require_mfa", json={"value": False}, headers={"X-Member-Id": ADMIN})
    assert web.post("/api/auth/password", json={"email": person["email"], "password": GOOD}).status_code == 401
    assert web.post("/api/auth/password", json={"email": person["email"], "password": GOOD + " again"}).status_code == 200


def test_an_administrator_can_clear_a_lost_authenticator(client, person, monkeypatch):
    _set_password(client, person)
    web = _browser()
    step = web.post("/api/auth/password", json={"email": person["email"], "password": GOOD}).json()
    web.post("/api/auth/password/code", json={"challenge": step["challenge"], "code": totp.code_at(step["enroll"]["secret"])})
    assert client.delete(f"/api/auth/members/{person['member_id']}/mfa", headers={"X-Member-Id": "MEM-00002"}).status_code == 403
    assert client.delete(f"/api/auth/members/{person['member_id']}/mfa", headers={"X-Member-Id": ADMIN}).json()["authenticator"] is False
    again = web.post("/api/auth/password", json={"email": person["email"], "password": GOOD}).json()
    assert again["enroll"] is not None  # sets up a new one


def test_sign_in_config_reports_the_firm_methods(client, person):
    cfg = _browser().get("/api/auth/config", params={"email": person["email"]}).json()
    assert cfg["password_enabled"] and cfg["mfa_required"] and cfg["firm"]["slug"]


def test_totp_matches_the_rfc_vectors():
    import base64

    secret = base64.b32encode(b"12345678901234567890").decode()
    for moment, code in ((59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")):
        assert totp.code_at(secret, moment) == code
    now = time.time()
    assert totp.matching_step(secret, totp.code_at(secret, now - 30), moment=now) is not None
    assert totp.matching_step(secret, totp.code_at(secret, now - 90), moment=now) is None


def test_guessing_is_slowed_down(client, person):
    web = _browser()
    codes = [web.post("/api/auth/password", json={"email": person["email"], "password": f"guess number {i} here"}).status_code
             for i in range(12)]
    assert 429 in codes


def test_a_sign_in_posted_from_another_site_is_refused(client, person):
    _set_password(client, person)
    r = _browser().post("/api/auth/password", json={"email": person["email"], "password": GOOD},
                        headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    same = _browser().post("/api/auth/password", json={"email": person["email"], "password": GOOD},
                           headers={"Origin": "http://testserver"})
    assert same.status_code == 200


def test_changing_a_password_ends_the_other_sessions(client, person, monkeypatch):
    _set_password(client, person)
    client.put("/api/settings/auth.require_mfa", json={"value": False}, headers={"X-Member-Id": ADMIN})
    monkeypatch.setattr(settings, "auth_enabled", True)
    here, elsewhere = _browser(), _browser()
    for b in (here, elsewhere):
        assert b.post("/api/auth/password", json={"email": person["email"], "password": GOOD}).status_code == 200
    csrf = here.cookies.get("precentis_csrf")
    r = here.post("/api/auth/password/change", json={"current": GOOD, "new": GOOD + " changed"}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 204, r.text
    assert here.get("/api/auth/session").status_code == 200
    assert elsewhere.get("/api/auth/session").status_code == 401


def test_the_firm_chooses_how_long_an_idle_session_lasts(client, person, monkeypatch):
    _set_password(client, person)
    client.put("/api/settings/auth.require_mfa", json={"value": False}, headers={"X-Member-Id": ADMIN})
    web = _browser()
    assert web.post("/api/auth/password", json={"email": person["email"], "password": GOOD}).status_code == 200
    def idle_for_20_minutes():
        with connect() as conn:
            conn.execute("UPDATE auth_sessions SET last_seen_at = now() - interval '20 minutes' WHERE member_id = %s AND revoked_at IS NULL",
                         (person["member_id"],))
            conn.commit()

    idle_for_20_minutes()
    assert web.get("/api/auth/session").status_code == 200  # the deployment default (60) still covers it
    try:
        assert client.put("/api/settings/session.idle_minutes", json={"value": 10}, headers={"X-Member-Id": ADMIN}).status_code == 200
        idle_for_20_minutes()  # the check above counted as use
        assert web.get("/api/auth/session").status_code == 401
    finally:
        client.delete("/api/settings/session.idle_minutes", headers={"X-Member-Id": ADMIN})


def test_an_administrator_cannot_set_a_password_on_an_account_that_has_one(client, person, monkeypatch):
    _set_password(client, person)
    again = client.post(f"/api/auth/members/{person['member_id']}/password-invite", headers={"X-Member-Id": ADMIN})
    assert again.status_code == 409


def test_without_mail_the_administrator_is_given_the_link_to_pass_on(client, person, monkeypatch):
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: False)
    r = client.post(f"/api/auth/members/{person['member_id']}/password-invite", headers={"X-Member-Id": ADMIN})
    assert r.status_code == 200 and r.json()["emailed"] is False and "set-password?token=" in r.json()["link"]


@pytest.fixture
def fake_supabase(monkeypatch):
    """Supabase Auth stood in for: what it was asked to send, and the code it would have emailed."""
    from app.auth import email_code

    monkeypatch.setattr(settings, "supabase_url", "https://sb.test")
    monkeypatch.setattr(settings, "supabase_secret_key", "sb-secret")
    box = {"sent": [], "code": "424242"}
    monkeypatch.setattr(email_code, "send", lambda email, origin=None: box["sent"].append(email))
    monkeypatch.setattr(email_code, "verify", lambda email, code: code == box["code"] and email in box["sent"])
    monkeypatch.setattr(email_code, "email_of_access_token", lambda token: box["sent"][-1] if token == "good-token-" + "x" * 20 else None)
    return box


def test_a_firm_on_email_codes_signs_in_with_the_emailed_code(client, person, fake_supabase):
    _set_password(client, person)
    assert client.put("/api/settings/auth.second_factor", json={"value": "email"}, headers={"X-Member-Id": ADMIN}).status_code == 200
    try:
        web = _browser()
        step = web.post("/api/auth/password", json={"email": person["email"], "password": GOOD}).json()
        assert step["code_required"] and step["method"] == "email" and step["enroll"] is None
        assert fake_supabase["sent"] == [person["email"]] and step["sent_to"].endswith(person["email"].split("@")[1])
        assert web.post("/api/auth/password/code", json={"challenge": step["challenge"], "code": "000000"}).status_code == 401
        done = web.post("/api/auth/password/code", json={"challenge": step["challenge"], "code": "424 242"})
        assert done.status_code == 200 and done.json()["signed_in"] and "precentis_session" in done.cookies
        # the link in the email works too, once
        step2 = _browser().post("/api/auth/password", json={"email": person["email"], "password": GOOD}).json()
        assert _browser().post("/api/auth/password/email-link", json={"challenge": step2["challenge"], "access_token": "bad-token-" + "x" * 20}).status_code == 401
        ok = _browser().post("/api/auth/password/email-link", json={"challenge": step2["challenge"], "access_token": "good-token-" + "x" * 20})
        assert ok.status_code == 200 and ok.json()["signed_in"]
        again = _browser().post("/api/auth/password/email-link", json={"challenge": step2["challenge"], "access_token": "good-token-" + "x" * 20})
        assert again.status_code == 401
    finally:
        client.delete("/api/settings/auth.second_factor", headers={"X-Member-Id": ADMIN})


def test_forgot_password_with_an_emailed_code_sets_a_new_one(client, person, fake_supabase):
    _set_password(client, person)
    web = _browser()
    a = web.post("/api/auth/password/forgot", json={"email": person["email"]}).json()
    b = web.post("/api/auth/password/forgot", json={"email": "nobody@nowhere.example"}).json()
    assert a["method"] == b["method"] == "code" and a["sent"] == b["sent"] and a["challenge"] and b["challenge"]
    assert fake_supabase["sent"] == [person["email"]]  # nothing is sent for an address with no account
    assert web.post("/api/auth/password/reset", json={"challenge": b["challenge"], "code": "424242", "password": GOOD + " anew"}).status_code == 401
    assert web.post("/api/auth/password/reset", json={"challenge": a["challenge"], "code": "111111", "password": GOOD + " anew"}).status_code == 401
    assert web.post("/api/auth/password/reset", json={"challenge": a["challenge"], "code": "424242", "password": "short"}).status_code == 422
    assert web.post("/api/auth/password/reset", json={"challenge": a["challenge"], "code": "424242", "password": GOOD + " anew"}).json()["purpose"] == "reset"
    client.put("/api/settings/auth.require_mfa", json={"value": False}, headers={"X-Member-Id": ADMIN})
    assert web.post("/api/auth/password", json={"email": person["email"], "password": GOOD}).status_code == 401
    assert web.post("/api/auth/password", json={"email": person["email"], "password": GOOD + " anew"}).status_code == 200
    # the step is spent
    assert web.post("/api/auth/password/reset", json={"challenge": a["challenge"], "code": "424242", "password": GOOD + " third"}).status_code == 401


def test_email_code_helpers_mask_and_refuse_odd_codes():
    from app.auth import email_code

    assert email_code.masked("ali@precentis.com") == "a••@precentis.com"
    assert email_code.verify("ali@precentis.com", "abc") is False


def test_when_the_email_code_cannot_be_sent_the_authenticator_is_asked_for(client, person, fake_supabase, monkeypatch):
    from app.auth import email_code

    def refuse(email, origin=None):
        raise email_code.EmailCodeError("the email service has reached its sending limit for now")

    _set_password(client, person)
    client.put("/api/settings/auth.second_factor", json={"value": "email"}, headers={"X-Member-Id": ADMIN})
    client.put("/api/settings/auth.require_mfa", json={"value": False}, headers={"X-Member-Id": ADMIN})
    monkeypatch.setattr(email_code, "send", refuse)
    try:
        step = _browser().post("/api/auth/password", json={"email": person["email"], "password": GOOD}).json()
        assert step["code_required"] and step["method"] == "totp" and step["enroll"] and "authenticator" in step["notice"]
    finally:
        client.delete("/api/settings/auth.second_factor", headers={"X-Member-Id": ADMIN})
