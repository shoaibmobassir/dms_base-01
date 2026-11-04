"""Confirm it is you before a sensitive action (plan 38, R8.3).

A signed-in browser can be left open, borrowed or hijacked. Exporting a client's whole file, purging a version,
releasing a legal hold, making keys or webhooks and changing how people sign in therefore ask for a fresh proof:
an authenticator code (or a recovery code), the password when the person has no authenticator, or a new single
sign-on at the firm's identity provider. Signing in counts as a proof; it lasts ``auth.step_up_minutes``
(10 by default).

A route asks for it with ``dependencies=[Depends(step_up.required)]``. Without a recent proof the answer is
``403 {"detail": {"code": "step_up_required", ...}}``; the web app's single API client shows the prompt and sends
the same request again, so no screen handles this itself.

Only browser sessions are asked. An API key is already a deliberate credential with a scope and an end date, and
is never able to make another key; development sign-in (``AUTH_ENABLED=false``) has no factor to check.
"""
from __future__ import annotations

from datetime import timedelta

from fastapi import Depends, HTTPException, Request

from app.audit import events as audit
from app.auth import passwords, sessions, throttle, totp
from app.auth.deps import resolve_member
from app.auth.key_vault import get_key_vault
from app.db.connection import connect

CODE = "step_up_required"
SETTING = "auth.step_up_minutes"


def _firm_and_minutes(conn, member_id: str) -> tuple[str | None, int]:
    from app.auth.local import firm_setting

    row = conn.execute("SELECT firm_id FROM members WHERE member_id = %s", (member_id,)).fetchone()
    firm_id = row["firm_id"] if row else None
    minutes = int(firm_setting(conn, firm_id, SETTING)) if firm_id else 10
    return firm_id, max(1, minutes)


def methods(member_id: str) -> list[str]:
    """How this person can confirm it is them, best first."""
    from app.auth import oidc
    from app.auth.local import firm_setting

    with connect("auth") as conn:
        firm_id, _ = _firm_and_minutes(conn, member_id)
        has_totp = conn.execute("SELECT 1 FROM member_totp WHERE member_id = %s AND confirmed_at IS NOT NULL", (member_id,)).fetchone()
        has_password = conn.execute("SELECT 1 FROM member_credentials WHERE member_id = %s", (member_id,)).fetchone()
        has_sso = conn.execute("SELECT 1 FROM member_identities WHERE member_id = %s LIMIT 1", (member_id,)).fetchone()
        password_on = bool(firm_id) and bool(firm_setting(conn, firm_id, "auth.password_enabled"))
    out: list[str] = []
    if has_totp:
        out += ["authenticator", "recovery_code"]
    elif has_password and password_on:
        out.append("password")      # only without an authenticator: a password alone is weaker than the code
    try:
        sso = bool(has_sso) and oidc.config_for(firm_id) is not None
    except Exception:  # noqa: BLE001 - an unreachable IdP must not stop the other methods
        sso = False
    if sso:
        out.append("sso")
    return out


def status(token: str | None, member_id: str) -> dict:
    with connect("auth") as conn:
        _, minutes = _firm_and_minutes(conn, member_id)
    at, age = sessions.proof_age(token)
    fresh = age is not None and age < minutes * 60
    return {"fresh": fresh, "fresh_until": at + timedelta(minutes=minutes) if at else None,
            "seconds_left": max(0, int(minutes * 60 - age)) if fresh else 0, "minutes": minutes, "methods": methods(member_id)}


def required(request: Request, member_id: str | None = Depends(resolve_member)) -> None:
    """Route dependency: refuse with ``step_up_required`` unless this browser session proved who it is recently."""
    if getattr(request.state, "session_kind", None) != "browser" or not member_id:
        return
    token = request.cookies.get(sessions.SESSION_COOKIE)
    with connect("auth") as conn:
        _, minutes = _firm_and_minutes(conn, member_id)
    _, age = sessions.proof_age(token)
    if age is not None and age < minutes * 60:     # both times on the database's clock
        return
    raise HTTPException(status_code=403, detail={
        "code": CODE, "message": "Confirm it is you to continue", "methods": methods(member_id), "minutes": minutes})


class StepUpError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


WRONG = "That is not right. Try again, or use another way to confirm."


def confirm(token: str | None, member_id: str, *, code: str | None = None, password: str | None = None) -> str:
    """Check a code or password for the person in this session and mark the session as freshly confirmed.
    Returns the method used. Attempts are limited per person."""
    if not token:
        raise StepUpError(400, "Confirming is for a signed-in browser")
    if not throttle.hit(f"stepup:{member_id}", limit=10, window_seconds=300):
        raise StepUpError(429, "Too many attempts; wait a few minutes and try again")
    allowed = methods(member_id)
    how: str | None = None
    with connect("auth") as conn:
        if code and "authenticator" in allowed:
            t = conn.execute("SELECT secret_enc, last_step FROM member_totp WHERE member_id = %s AND confirmed_at IS NOT NULL",
                             (member_id,)).fetchone()
            step = totp.matching_step(get_key_vault().decrypt_key(t["secret_enc"]), code, after_step=t["last_step"]) if t else None
            if step is not None:
                conn.execute("UPDATE member_totp SET last_step = %s WHERE member_id = %s", (step, member_id))
                how = "authenticator"
            else:
                import hashlib

                cleaned = "".join(code.split()).replace("-", "").lower()
                hit = conn.execute("UPDATE member_recovery_codes SET used_at = now() WHERE member_id = %s AND code_hash = %s"
                                   " AND used_at IS NULL RETURNING 1",
                                   (member_id, hashlib.sha256(cleaned.encode()).hexdigest())).fetchone()
                how = "recovery_code" if hit else None
        elif password and "password" in allowed:
            row = conn.execute("SELECT password_hash FROM member_credentials WHERE member_id = %s", (member_id,)).fetchone()
            how = "password" if row and passwords.verify(password, row["password_hash"]) else None
        elif not (code or password):
            raise StepUpError(422, "Enter your authenticator code or your password")
        else:
            raise StepUpError(422, "That way of confirming is not available to you")
        conn.commit()
    if how is None:
        audit.record("auth.step_up", member_id=member_id, outcome="denied", detail={"method": "code" if code else "password"})
        raise StepUpError(401, WRONG)
    if not sessions.mark_verified(sessions.hash_of(token) or "", member_id, how):
        raise StepUpError(401, "Session expired — sign in again")
    throttle.clear(f"stepup:{member_id}")
    audit.record("auth.step_up", member_id=member_id, detail={"method": how})
    return how
