"""Signing in with an email and password, and an authenticator code (plan 25 S4).

Off unless the firm switches it on (auth.password_enabled). When the firm requires a code (auth.require_mfa, on
by default) or the person has set one up, a correct password only opens a short step in which the code is asked
for; a person without an authenticator yet sets one up in that step. Every answer to a failed attempt is the same
whatever went wrong, so nobody learns who has an account. Attempts are limited per address and per email, and an
account locks for a while after repeated wrong passwords.

All of this runs before the firm is known from a session, with the sign-in login; every query names its firm.
"""
from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.audit import events as audit
from app.auth import email_code, mailer, passwords, sessions, throttle, totp
from app.auth.key_vault import get_key_vault
from app.config import settings
from app.db.connection import connect
from app.db.firm_context import use_firm

FAILED = "Wrong email, password or code. After several wrong tries the account waits a few minutes."
LOCK_AFTER = 5
LOCK_FOR = timedelta(minutes=15)
CHALLENGE_TTL = timedelta(minutes=5)
# An emailed code needs time to arrive and be read.
EMAIL_CHALLENGE_TTL = timedelta(minutes=15)
CHALLENGE_TRIES = 5
LINK_TTL = {"invite": timedelta(days=7), "reset": timedelta(hours=1)}
RECOVERY_CODES = 10


class SignInError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def firm_setting(conn, firm_id: str, key: str) -> Any:
    """A firm setting read with the sign-in login, which sees every firm, so the firm is named in the query."""
    from app.firm.settings import BY_KEY

    row = conn.execute("SELECT value FROM firm_settings WHERE firm_id = %s AND key = %s", (firm_id, key)).fetchone()
    return row["value"] if row else BY_KEY[key].default


@dataclass
class Outcome:
    """Either a session (token, csrf) or the next step: a code is needed (``challenge``), maybe with set-up."""
    member_id: str
    token: str | None = None
    csrf: str | None = None
    challenge: str | None = None
    enroll: dict[str, str] | None = None
    recovery_codes: list[str] = field(default_factory=list)
    next_path: str = "/ui/"
    method: str = "totp"         # how the code step is answered: "totp" (authenticator) or "email"
    sent_to: str | None = None   # the masked address an emailed code went to
    notice: str | None = None    # why the step is not the firm's usual one (the email code could not be sent)


def _person(conn, firm_id: str, email: str) -> dict | None:
    return conn.execute(
        """SELECT m.member_id, m.name, m.email, m.active, m.is_service, c.password_hash, c.failed_count, c.locked_until,
                  t.confirmed_at AS totp_confirmed
           FROM members m LEFT JOIN member_credentials c USING (member_id) LEFT JOIN member_totp t USING (member_id)
           WHERE m.firm_id = %s AND lower(m.email) = %s""", (firm_id, email)).fetchone()


def _throttled(ip: str | None, email: str) -> bool:
    ok_ip = throttle.hit(f"pwd-ip:{ip or '-'}", limit=30, window_seconds=300)
    ok_email = throttle.hit(f"pwd-email:{email}", limit=10, window_seconds=300)
    return not (ok_ip and ok_email)


def _start_challenge(conn, member: dict, firm_id: str, next_path: str) -> tuple[str, dict | None]:
    challenge = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM auth_mfa_challenges WHERE expires_at < now()")
    conn.execute("""INSERT INTO auth_mfa_challenges (challenge_hash, member_id, firm_id, next_path, expires_at)
                    VALUES (%s, %s, %s, %s, %s)""",
                 (_sha(challenge), member["member_id"], firm_id, next_path, datetime.now(UTC) + CHALLENGE_TTL))
    enroll = None
    if not member["totp_confirmed"]:
        # First time: a new secret, kept unconfirmed until the person proves their app has it.
        secret = totp.new_secret()
        conn.execute("""INSERT INTO member_totp (member_id, firm_id, secret_enc) VALUES (%s, %s, %s)
                        ON CONFLICT (member_id) DO UPDATE SET secret_enc = EXCLUDED.secret_enc, confirmed_at = NULL, last_step = 0
                        WHERE member_totp.confirmed_at IS NULL""",
                     (member["member_id"], firm_id, get_key_vault().encrypt_key(secret)))
        firm_name = conn.execute("SELECT name FROM firms WHERE firm_id = %s", (firm_id,)).fetchone()["name"]
        enroll = {"secret": secret, "uri": totp.provisioning_uri(secret, account=member["email"], issuer=f"Precentis ({firm_name})")}
    conn.commit()
    return challenge, enroll


def password_sign_in(email: str, password: str, *, firm_slug: str | None = None, next_path: str = "/ui/",
                     ip: str | None = None, user_agent: str | None = None, origin: str | None = None) -> Outcome:
    from app.auth import public_firm

    email = (email or "").strip().lower()
    if _throttled(ip, email):
        audit.record("auth.sign_in", member_id=None, outcome="denied", detail={"method": "password", "reason": "throttled"})
        raise SignInError(429, "Too many attempts; wait a few minutes and try again")
    firm_id = public_firm.firm_for_sign_in(email, firm_slug)
    if firm_id is None:  # no organization uses this address: the answer any failure gets
        passwords.verify(password, None)
        audit.record("auth.sign_in", member_id=None, outcome="denied", detail={"method": "password", "reason": "no organization"})
        raise SignInError(401, FAILED)
    with use_firm(firm_id), connect("auth") as conn:
        if not firm_setting(conn, firm_id, "auth.password_enabled"):
            raise SignInError(403, "This firm signs in with single sign-on")
        person = _person(conn, firm_id, email)
        now = datetime.now(UTC)
        if person is None or not person["active"] or person["is_service"]:
            passwords.verify(password, None)  # same time as a real check
            audit.record("auth.sign_in", member_id=None, outcome="denied", detail={"method": "password", "reason": "unknown"})
            raise SignInError(401, FAILED)
        if person["locked_until"] and person["locked_until"] > now:
            passwords.verify(password, None)  # same time as a real check
            audit.record("auth.sign_in", member_id=person["member_id"], outcome="denied", detail={"method": "password", "reason": "locked"})
            # The same answer as any failure: saying "locked" would tell a stranger the account exists.
            raise SignInError(401, FAILED)
        if not passwords.verify(password, person["password_hash"]):
            if person["password_hash"]:
                fails = (person["failed_count"] or 0) + 1
                conn.execute("UPDATE member_credentials SET failed_count = %s, locked_until = %s WHERE member_id = %s",
                             (0 if fails >= LOCK_AFTER else fails, now + LOCK_FOR if fails >= LOCK_AFTER else None, person["member_id"]))
                conn.commit()
            audit.record("auth.sign_in", member_id=person["member_id"], outcome="denied", detail={"method": "password", "reason": "wrong password"})
            raise SignInError(401, FAILED)
        conn.execute("UPDATE member_credentials SET failed_count = 0, locked_until = NULL WHERE member_id = %s", (person["member_id"],))
        if passwords.needs_rehash(person["password_hash"]):
            conn.execute("UPDATE member_credentials SET password_hash = %s WHERE member_id = %s",
                         (passwords.hash_password(password), person["member_id"]))
        conn.commit()
        throttle.clear(f"pwd-email:{email}")
        notice = None
        if firm_setting(conn, firm_id, "auth.second_factor") == "email" and email_code.configured():
            try:
                email_code.send(person["email"], origin)
            except email_code.EmailCodeError as exc:
                # Never a way round the second step: when the email cannot go, the authenticator app is asked for.
                notice = f"The sign-in code could not be emailed ({exc}), so use an authenticator app this time."
                with use_firm(firm_id):
                    audit.record("auth.email_code_unsent", member_id=person["member_id"], outcome="error", detail={"reason": str(exc)})
            else:
                challenge = _start_email_challenge(conn, person["member_id"], firm_id, person["email"], "email", sessions_safe_next(next_path))
                return Outcome(member_id=person["member_id"], challenge=challenge, method="email", sent_to=email_code.masked(person["email"]))
        needs_code = notice is not None or bool(firm_setting(conn, firm_id, "auth.require_mfa")) or bool(person["totp_confirmed"])
        if needs_code:
            challenge, enroll = _start_challenge(conn, person, firm_id, sessions_safe_next(next_path))
            return Outcome(member_id=person["member_id"], challenge=challenge, enroll=enroll, notice=notice)
    token, csrf = sessions.issue(person["member_id"], subject=None, ip=ip, user_agent=user_agent, amr="pwd")
    with use_firm(firm_id):
        audit.record("auth.sign_in", member_id=person["member_id"], detail={"method": "password"})
    return Outcome(member_id=person["member_id"], token=token, csrf=csrf, next_path=sessions_safe_next(next_path))


def _start_email_challenge(conn, member_id: str, firm_id: str, email: str, method: str, next_path: str = "/ui/") -> str:
    challenge = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM auth_mfa_challenges WHERE expires_at < now()")
    conn.execute("""INSERT INTO auth_mfa_challenges (challenge_hash, member_id, firm_id, next_path, expires_at, method, email)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                 (_sha(challenge), member_id, firm_id, next_path, datetime.now(UTC) + EMAIL_CHALLENGE_TTL, method, email.lower()))
    conn.commit()
    return challenge


def _claim_email_challenge(conn, challenge: str, method: str) -> dict:
    row = conn.execute("""UPDATE auth_mfa_challenges SET attempts = attempts + 1
                          WHERE challenge_hash = %s AND expires_at > now() AND attempts < %s AND method = %s
                          RETURNING member_id, firm_id, next_path, email""",
                       (_sha(challenge or ""), CHALLENGE_TRIES, method)).fetchone()
    conn.commit()
    if row is None:
        raise SignInError(401, "That code has expired or was tried too often; start again")
    return row


def _signed_in_by_email(conn, row: dict, challenge: str, how: str, ip: str | None, user_agent: str | None) -> Outcome:
    conn.execute("DELETE FROM auth_mfa_challenges WHERE challenge_hash = %s", (_sha(challenge),))
    conn.commit()
    token, csrf = sessions.issue(row["member_id"], subject=None, ip=ip, user_agent=user_agent, amr="pwd+email")
    with use_firm(row["firm_id"]):
        audit.record("auth.sign_in", member_id=row["member_id"], detail={"method": f"password+email {how}"})
    return Outcome(member_id=row["member_id"], token=token, csrf=csrf, next_path=row["next_path"])


def complete_email_link(challenge: str, access_token: str, *, ip: str | None = None, user_agent: str | None = None) -> Outcome:
    """The second step answered by the link in the emailed code's message (a Supabase access token for the address)."""
    if not throttle.hit(f"mfa-ip:{ip or '-'}", limit=30, window_seconds=300):
        raise SignInError(429, "Too many attempts; wait a few minutes and try again")
    with connect("auth") as conn:
        row = _claim_email_challenge(conn, challenge, "email")
        try:
            email = email_code.email_of_access_token(access_token)
        except email_code.EmailCodeError as exc:
            raise SignInError(503, str(exc)) from exc
        if not email or email != row["email"]:
            raise SignInError(401, FAILED)
        return _signed_in_by_email(conn, row, challenge, "link", ip, user_agent)


def forgot_with_code(email: str, *, firm_slug: str | None = None, ip: str | None = None, origin: str | None = None) -> str:
    """Email a one-time code for a new password (through Supabase Auth). Returns a step id whether or not the
    address has an account, so the answer says nothing about who does."""
    from app.auth import public_firm

    email = (email or "").strip().lower()
    decoy = secrets.token_urlsafe(32)
    if not throttle.hit(f"forgot:{ip or '-'}", limit=10, window_seconds=900) or not throttle.hit(f"forgot:{email}", limit=3, window_seconds=900):
        return decoy
    firm_id = public_firm.firm_for_sign_in(email, firm_slug)
    if firm_id is None:
        return decoy
    with use_firm(firm_id), connect("auth") as conn:
        if not firm_setting(conn, firm_id, "auth.password_enabled"):
            return decoy
        person = _person(conn, firm_id, email)
        if person is None or not person["active"] or person["is_service"]:
            return decoy
        challenge = _start_email_challenge(conn, person["member_id"], firm_id, email, "reset")
        audit.record("auth.password_reset_requested", member_id=person["member_id"], detail={"via": "email code"})
    try:
        email_code.send(email, origin)
    except email_code.EmailCodeError as exc:
        raise SignInError(503, f"The code could not be sent: {exc}") from exc
    return challenge


def reset_with_code(challenge: str, code: str, password: str) -> dict[str, Any]:
    """Spend an emailed code on a new password. Every session the person had ends; then they sign in with it."""
    with connect("auth") as conn:
        row = _claim_email_challenge(conn, challenge, "reset")
        try:
            ok = email_code.verify(row["email"], "".join((code or "").split()))
        except email_code.EmailCodeError as exc:
            raise SignInError(503, str(exc)) from exc
        if not ok:
            raise SignInError(401, "That code is not right; check the latest email, or ask for a new code")
        person = conn.execute("SELECT name, email FROM members WHERE member_id = %s AND active", (row["member_id"],)).fetchone()
        if person is None:
            raise SignInError(401, "That code has expired or was tried too often; start again")
        problems = passwords.problems(password, min_length=int(firm_setting(conn, row["firm_id"], "auth.password_min_length")),
                                      email=person["email"] or "", name=person["name"] or "")
        if problems:
            raise SignInError(422, "; ".join(problems))
        conn.execute("""INSERT INTO member_credentials (member_id, firm_id, password_hash) VALUES (%s, %s, %s)
                        ON CONFLICT (member_id) DO UPDATE SET password_hash = EXCLUDED.password_hash, password_set_at = now(),
                                                              failed_count = 0, locked_until = NULL""",
                     (row["member_id"], row["firm_id"], passwords.hash_password(password)))
        conn.execute("DELETE FROM auth_mfa_challenges WHERE challenge_hash = %s", (_sha(challenge),))
        conn.commit()
    sessions.revoke_all(row["member_id"])
    with use_firm(row["firm_id"]):
        audit.record("auth.password_set", member_id=row["member_id"], detail={"via": "email code"})
    return {"member_id": row["member_id"], "purpose": "reset"}


def sessions_safe_next(next_path: str | None) -> str:
    from app.auth.oidc import _safe_next

    return _safe_next(next_path)


def _new_recovery_codes(conn, member_id: str, firm_id: str) -> list[str]:
    # 80 bits each: only their hashes are kept, and they must stay unguessable even if those leak.
    codes = ["-".join(secrets.token_hex(5) for _ in range(2)) for _ in range(RECOVERY_CODES)]
    conn.execute("DELETE FROM member_recovery_codes WHERE member_id = %s", (member_id,))
    for c in codes:
        conn.execute("INSERT INTO member_recovery_codes (code_hash, member_id, firm_id) VALUES (%s, %s, %s)",
                     (_sha(c.replace("-", "")), member_id, firm_id))
    return codes


def complete_code(challenge: str, code: str, *, ip: str | None = None, user_agent: str | None = None) -> Outcome:
    """The second step: an authenticator code (or a recovery code). Confirms a new authenticator on first use."""
    if not throttle.hit(f"mfa-ip:{ip or '-'}", limit=30, window_seconds=300):
        raise SignInError(429, "Too many attempts; wait a few minutes and try again")
    with connect("auth") as conn:
        row = conn.execute("""UPDATE auth_mfa_challenges SET attempts = attempts + 1
                              WHERE challenge_hash = %s AND expires_at > now() AND attempts < %s AND method <> 'reset'
                              RETURNING member_id, firm_id, next_path, method, email""", (_sha(challenge or ""), CHALLENGE_TRIES)).fetchone()
        conn.commit()
        if row is None:
            raise SignInError(401, "That step has expired; sign in again")
        if row["method"] == "email":
            try:
                ok = email_code.verify(row["email"], "".join((code or "").split()))
            except email_code.EmailCodeError as exc:
                raise SignInError(503, str(exc)) from exc
            if not ok:
                with use_firm(row["firm_id"]):
                    audit.record("auth.sign_in", member_id=row["member_id"], outcome="denied", detail={"method": "password+email code", "reason": "wrong code"})
                raise SignInError(401, FAILED)
            return _signed_in_by_email(conn, row, challenge, "code", ip, user_agent)
        member_id, firm_id = row["member_id"], row["firm_id"]
        t = conn.execute("SELECT secret_enc, confirmed_at, last_step FROM member_totp WHERE member_id = %s", (member_id,)).fetchone()
        used_recovery = False
        step = totp.matching_step(get_key_vault().decrypt_key(t["secret_enc"]), code, after_step=t["last_step"]) if t else None
        if step is None and t and t["confirmed_at"]:
            hit = conn.execute("UPDATE member_recovery_codes SET used_at = now() WHERE member_id = %s AND code_hash = %s AND used_at IS NULL"
                               " RETURNING 1", (member_id, _sha("".join((code or "").split()).replace("-", "").lower()))).fetchone()
            used_recovery = hit is not None
        if step is None and not used_recovery:
            conn.commit()
            with use_firm(firm_id):
                audit.record("auth.sign_in", member_id=member_id, outcome="denied", detail={"method": "password+code", "reason": "wrong code"})
            raise SignInError(401, FAILED)
        recovery: list[str] = []
        if step is not None:
            first = t["confirmed_at"] is None
            conn.execute("UPDATE member_totp SET last_step = %s, confirmed_at = coalesce(confirmed_at, now()) WHERE member_id = %s",
                         (step, member_id))
            if first:
                recovery = _new_recovery_codes(conn, member_id, firm_id)
        conn.execute("DELETE FROM auth_mfa_challenges WHERE challenge_hash = %s", (_sha(challenge),))
        conn.commit()
    token, csrf = sessions.issue(member_id, subject=None, ip=ip, user_agent=user_agent, amr="pwd+otp")
    with use_firm(firm_id):
        audit.record("auth.sign_in", member_id=member_id,
                     detail={"method": "password+code", "recovery_code": used_recovery, "authenticator_set_up": bool(recovery)})
    return Outcome(member_id=member_id, token=token, csrf=csrf, recovery_codes=recovery, next_path=row["next_path"])


# ── links to set a password ──────────────────────────────────────────────────

def _link(token: str) -> str:
    return f"{settings.public_base_url.rstrip('/')}/ui/set-password?token={token}"


def _make_link(conn, member_id: str, firm_id: str, purpose: str, created_by: str | None) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute("UPDATE password_tokens SET used_at = now() WHERE member_id = %s AND purpose = %s AND used_at IS NULL",
                 (member_id, purpose))  # one live link of each kind
    conn.execute("""INSERT INTO password_tokens (token_hash, member_id, firm_id, purpose, created_by, expires_at)
                    VALUES (%s, %s, %s, %s, %s, %s)""",
                 (_sha(token), member_id, firm_id, purpose, created_by, datetime.now(UTC) + LINK_TTL[purpose]))
    return token


def invite(conn, actor: str | None, member_id: str) -> dict[str, Any]:
    """An administrator sends someone a link to set their first password. ``conn`` is the request's (firm) login.

    Only for someone who has no password yet: an administrator must not be able to give an established account
    a password of their choosing (and then set up their own authenticator on it). The link goes by email; it is
    shown to the administrator only when the server cannot send mail, so it can be passed on by hand.
    """
    from app import access

    access.require_permission(conn, actor, "users.manage")
    person = conn.execute("SELECT member_id, name, email, active, is_service, firm_id FROM members WHERE member_id = %s",
                          (member_id,)).fetchone()
    if person is None:
        raise SignInError(404, "Person not found")
    if not person["active"] or person["is_service"] or not person["email"]:
        raise SignInError(409, "Only an active person with an email address can be given a password")
    if not firm_setting(conn, person["firm_id"], "auth.password_enabled"):
        raise SignInError(409, "Passwords are switched off for the firm (Admin, Sign-in)")
    if conn.execute("SELECT 1 FROM member_credentials WHERE member_id = %s", (member_id,)).fetchone():
        raise SignInError(409, "They already have a password; they can reset it themselves from the sign-in screen")
    token = _make_link(conn, member_id, person["firm_id"], "invite", actor)
    conn.commit()
    sent = mailer.send(person["email"], "Set your Precentis password",
                       f"Hello {person['name']},\n\nSet your password here (the link works once, for 7 days):\n{_link(token)}\n")
    audit.record("auth.password_invite", member_id=actor, object_type="member", object_id=member_id, detail={"emailed": sent})
    out: dict[str, Any] = {"member_id": member_id, "emailed": sent, "expires_in_days": LINK_TTL["invite"].days}
    if not sent:
        out["link"] = _link(token)
    return out


def forgot(email: str, *, firm_slug: str | None = None, ip: str | None = None) -> None:
    """Email a reset link if the person exists and may use a password. Answers the same either way."""
    from app.auth import public_firm

    email = (email or "").strip().lower()
    if not throttle.hit(f"forgot:{ip or '-'}", limit=10, window_seconds=900) or not throttle.hit(f"forgot:{email}", limit=3, window_seconds=900):
        return
    firm_id = public_firm.firm_for_sign_in(email, firm_slug)
    if firm_id is None:
        return
    with use_firm(firm_id), connect("auth") as conn:
        if not firm_setting(conn, firm_id, "auth.password_enabled"):
            return
        person = _person(conn, firm_id, email)
        if person is None or not person["active"] or person["is_service"]:
            return
        token = _make_link(conn, person["member_id"], firm_id, "reset", None)
        conn.commit()
        audit.record("auth.password_reset_requested", member_id=person["member_id"])
    mailer.send(email, "Reset your Precentis password",
                f"Someone asked to reset the password for this address. If it was you, choose a new one here (the link "
                f"works once, for an hour):\n{_link(token)}\n\nIf it was not you, ignore this email.\n")


def set_with_link(token: str, password: str) -> dict[str, Any]:
    """Spend an invite or reset link on a new password. Every session the person had ends."""
    with connect("auth") as conn:
        row = conn.execute("""SELECT t.member_id, t.firm_id, t.purpose, m.email, m.name FROM password_tokens t
                              JOIN members m USING (member_id)
                              WHERE t.token_hash = %s AND t.used_at IS NULL AND t.expires_at > now() AND m.active""",
                           (_sha(token or ""),)).fetchone()
        if row is None:
            raise SignInError(410, "This link has expired or has already been used")
        problems = passwords.problems(password, min_length=int(firm_setting(conn, row["firm_id"], "auth.password_min_length")),
                                      email=row["email"] or "", name=row["name"] or "")
        if problems:
            raise SignInError(422, "; ".join(problems))
        conn.execute("UPDATE password_tokens SET used_at = now() WHERE token_hash = %s", (_sha(token),))
        conn.execute("""INSERT INTO member_credentials (member_id, firm_id, password_hash) VALUES (%s, %s, %s)
                        ON CONFLICT (member_id) DO UPDATE SET password_hash = EXCLUDED.password_hash, password_set_at = now(),
                                                              failed_count = 0, locked_until = NULL""",
                     (row["member_id"], row["firm_id"], passwords.hash_password(password)))
        conn.commit()
    sessions.revoke_all(row["member_id"])
    with use_firm(row["firm_id"]):
        audit.record("auth.password_set", member_id=row["member_id"], detail={"via": row["purpose"]})
    return {"member_id": row["member_id"], "purpose": row["purpose"]}


def change_password(member_id: str, current: str, new: str, *, keep_session: str | None = None) -> None:
    """A signed-in person changes their own password; their other sessions end (this one stays)."""
    with connect("auth") as conn:
        row = conn.execute("""SELECT m.email, m.name, m.firm_id, c.password_hash FROM members m
                              LEFT JOIN member_credentials c USING (member_id) WHERE m.member_id = %s""", (member_id,)).fetchone()
        if row is None or not passwords.verify(current, row["password_hash"]):
            raise SignInError(403, "Your current password is not right")
        problems = passwords.problems(new, min_length=int(firm_setting(conn, row["firm_id"], "auth.password_min_length")),
                                      email=row["email"] or "", name=row["name"] or "")
        if problems:
            raise SignInError(422, "; ".join(problems))
        conn.execute("UPDATE member_credentials SET password_hash = %s, password_set_at = now() WHERE member_id = %s",
                     (passwords.hash_password(new), member_id))
        conn.commit()
    ended = sessions.revoke_others(member_id, keep_session)
    audit.record("auth.password_changed", member_id=member_id, detail={"other_sessions_ended": ended})


def mfa_status(member_id: str) -> dict[str, Any]:
    with connect("auth") as conn:
        t = conn.execute("SELECT confirmed_at FROM member_totp WHERE member_id = %s", (member_id,)).fetchone()
        left = conn.execute("SELECT count(*) AS n FROM member_recovery_codes WHERE member_id = %s AND used_at IS NULL",
                            (member_id,)).fetchone()["n"]
        has_password = conn.execute("SELECT 1 FROM member_credentials WHERE member_id = %s", (member_id,)).fetchone() is not None
    return {"authenticator": bool(t and t["confirmed_at"]), "since": t["confirmed_at"] if t else None,
            "recovery_codes_left": left, "has_password": has_password}


def new_recovery_codes(member_id: str) -> list[str]:
    with connect("auth") as conn:
        row = conn.execute("SELECT firm_id FROM member_totp WHERE member_id = %s AND confirmed_at IS NOT NULL", (member_id,)).fetchone()
        if row is None:
            raise SignInError(409, "Set up an authenticator first")
        codes = _new_recovery_codes(conn, member_id, row["firm_id"])
        conn.commit()
    audit.record("auth.recovery_codes_renewed", member_id=member_id)
    return codes


def reset_mfa(conn, actor: str | None, member_id: str) -> dict[str, Any]:
    """An administrator clears someone's authenticator (lost phone); they set up a new one at their next sign-in."""
    from app import access

    access.require_permission(conn, actor, "users.manage")
    if conn.execute("SELECT 1 FROM members WHERE member_id = %s", (member_id,)).fetchone() is None:
        raise SignInError(404, "Person not found")
    conn.execute("DELETE FROM member_totp WHERE member_id = %s", (member_id,))
    conn.execute("DELETE FROM member_recovery_codes WHERE member_id = %s", (member_id,))
    conn.commit()
    sessions.revoke_all(member_id)
    audit.record("auth.mfa_reset", member_id=actor, object_type="member", object_id=member_id)
    return {"member_id": member_id, "authenticator": False}
