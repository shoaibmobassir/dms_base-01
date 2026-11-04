"""Browser sessions: opaque random tokens in an HttpOnly cookie, hashes in Postgres.

A session has an absolute lifetime and an idle timeout, and can be revoked (sign-out
or an administrator deprovisioning a member). State-changing requests must echo the
session's CSRF token in ``X-CSRF-Token``; the token is readable by the SPA from a
separate, non-HttpOnly cookie (double submit), and verified against the stored hash.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Response

from app.config import settings
from app.db.connection import connect

SESSION_COOKIE = "precentis_session"
CSRF_COOKIE = "precentis_csrf"
_TOUCH_EVERY = timedelta(minutes=1)


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass
class Session:
    member_id: str
    csrf_hash: str
    kind: str = "browser"  # "browser" (cookie and CSRF token) or "addin" (bearer token from an Office add-in)


def issue(member_id: str, *, subject: str | None, ip: str | None, user_agent: str | None, amr: str = "sso",
          kind: str = "browser", hours: int | None = None) -> tuple[str, str]:
    """Start a session and return its (token, csrf token). Only their hashes are stored. ``amr`` says how the
    person signed in: sso, pwd (password alone), pwd+otp (password and authenticator code) or ticket (an add-in's
    one-time ticket). ``kind`` is browser (a cookie) or addin (a bearer token that reaches the add-in routes only)."""
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    with connect("auth") as conn:
        conn.execute(
            """
            INSERT INTO auth_sessions (session_hash, member_id, csrf_hash, idp_subject, expires_at, ip, user_agent, firm_id, amr, kind,
                                       verified_at, verified_how)
            SELECT %s, member_id, %s, %s, now() + make_interval(hours => %s), %s, %s, firm_id, %s, %s,
                   CASE WHEN %s THEN now() END, %s FROM members WHERE member_id = %s
            """,
            # Times come from the database's clock, the one every later check reads (never mix two clocks).
            # Signing in is a proof of who you are; an add-in's ticket is not (it never reaches sensitive routes).
            (_sha(token), _sha(csrf), subject, hours or settings.session_ttl_hours,
             ip, (user_agent or "")[:300], amr, kind, kind == "browser", amr if kind == "browser" else None, member_id),
        )
        conn.commit()
    return token, csrf


def create_token(member_id: str, *, kind: str, hours: int, ip: str | None = None, user_agent: str | None = None) -> tuple[str, datetime]:
    """A session carried as a bearer token rather than a cookie (an Office add-in). Returns the token once."""
    token, _csrf = issue(member_id, subject=None, ip=ip, user_agent=user_agent, amr="ticket", kind=kind, hours=hours)
    return token, datetime.now(UTC) + timedelta(hours=hours)


def create(response: Response, member_id: str, *, subject: str | None, ip: str | None, user_agent: str | None,
           amr: str = "sso") -> None:
    token, csrf = issue(member_id, subject=subject, ip=ip, user_agent=user_agent, amr=amr)
    set_cookies(response, token, csrf)


def set_cookies(response: Response, token: str, csrf: str) -> None:
    max_age = settings.session_ttl_hours * 3600
    secure = settings.cookies_secure
    # Lax (not Strict): the IdP redirect back to /api/auth/callback is a cross-site
    # top-level navigation and must carry the cookie on the following SPA load.
    response.set_cookie(SESSION_COOKIE, token, max_age=max_age, httponly=True, secure=secure, samesite="lax", path="/")
    response.set_cookie(CSRF_COOKIE, csrf, max_age=max_age, httponly=False, secure=secure, samesite="lax", path="/")


def load(token: str | None) -> Session | None:
    """The live session for a cookie value, or None (unknown, expired, idle, revoked)."""
    if not token:
        return None
    with connect("auth") as conn:
        # Idle time is the firm's choice (Admin -> Sign-in), else the deployment's SESSION_IDLE_MINUTES. Every time here is
        # the database's: last_seen_at is written by it, so it is compared with its clock, never this process's.
        row = conn.execute(
            """
            SELECT s.member_id, s.csrf_hash, s.kind, now() - s.last_seen_at > %s AS stale_touch FROM auth_sessions s
            LEFT JOIN firm_settings fs ON fs.firm_id = s.firm_id AND fs.key = 'session.idle_minutes'
            WHERE s.session_hash = %s AND s.revoked_at IS NULL AND s.expires_at > now()
              AND s.last_seen_at > now() - make_interval(mins => coalesce((fs.value #>> '{}')::int, %s))
            """,
            (_TOUCH_EVERY, _sha(token), settings.session_idle_minutes),
        ).fetchone()
        if row is None:
            return None
        if row["stale_touch"]:
            conn.execute("UPDATE auth_sessions SET last_seen_at = now() WHERE session_hash = %s", (_sha(token),))
            conn.commit()
    return Session(member_id=row["member_id"], csrf_hash=row["csrf_hash"], kind=row["kind"])


def csrf_ok(session: Session, header_value: str | None) -> bool:
    return bool(header_value) and hmac.compare_digest(_sha(header_value), session.csrf_hash)


def revoke(token: str | None) -> str | None:
    if not token:
        return None
    with connect("auth") as conn:
        row = conn.execute(
            "UPDATE auth_sessions SET revoked_at = now() WHERE session_hash = %s AND revoked_at IS NULL RETURNING member_id",
            (_sha(token),),
        ).fetchone()
        conn.commit()
    return row["member_id"] if row else None


def revoke_others(member_id: str, keep_token: str | None) -> int:
    """End every session of a person except the one in use (after they change their password)."""
    with connect("auth") as conn:
        n = conn.execute("UPDATE auth_sessions SET revoked_at = now() WHERE member_id = %s AND revoked_at IS NULL"
                         " AND session_hash IS DISTINCT FROM %s", (member_id, _sha(keep_token) if keep_token else None)).rowcount
        conn.commit()
    _end_desktop_sign_ins(member_id, "password_changed")
    return n


def revoke_all(member_id: str) -> int:
    """Every session of a person (a lost device, a leaver, a password reset) — and their desktop agents' sign-ins."""
    with connect("auth") as conn:
        n = conn.execute(
            "UPDATE auth_sessions SET revoked_at = now() WHERE member_id = %s AND revoked_at IS NULL", (member_id,)
        ).rowcount
        conn.commit()
    _end_desktop_sign_ins(member_id, "sessions_revoked")
    return n


def _end_desktop_sign_ins(member_id: str, reason: str) -> None:
    """The desktop-client door's refresh chains end with the person's sessions (plan 35 F1, §R S5)."""
    from app.agents import oauth_door

    oauth_door.kill_families_for_member(member_id, reason)


def clear_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def list_for(member_id: str) -> list[dict]:
    """A person's live sessions, newest first, for the screen that lets them (or an administrator) end one."""
    with connect("auth") as conn:
        rows = conn.execute(
            """SELECT left(session_hash, 12) AS session_ref, amr, kind, created_at, last_seen_at, expires_at, ip, user_agent
               FROM auth_sessions WHERE member_id = %s AND revoked_at IS NULL AND expires_at > now()
               ORDER BY last_seen_at DESC""", (member_id,)).fetchall()
    return [dict(r) for r in rows]


def revoke_ref(member_id: str, session_ref: str) -> bool:
    """End one of a person's sessions, named by the start of its hash (the token itself is never shown)."""
    if not session_ref or len(session_ref) < 12:
        return False
    with connect("auth") as conn:
        n = conn.execute("UPDATE auth_sessions SET revoked_at = now() WHERE member_id = %s AND left(session_hash, 12) = %s"
                         " AND revoked_at IS NULL", (member_id, session_ref[:12])).rowcount
        conn.commit()
    return n > 0


def proof_age(token: str | None) -> tuple[datetime | None, float | None]:
    """When the person last proved who they are in this live session (sign-in or a step-up) and how many seconds ago,
    both on the database's clock; (None, None) when there is no proof or no such session."""
    if not token:
        return None, None
    with connect("auth") as conn:
        row = conn.execute("SELECT verified_at, extract(epoch FROM now() - verified_at) AS age FROM auth_sessions"
                           " WHERE session_hash = %s AND revoked_at IS NULL AND expires_at > now()", (_sha(token),)).fetchone()
    if not row or row["verified_at"] is None:
        return None, None
    return row["verified_at"], float(row["age"])


def mark_verified(token_hash: str, member_id: str, how: str) -> bool:
    """Record a fresh proof on a live session of ``member_id`` (named by its hash). False if there is no such session."""
    with connect("auth") as conn:
        n = conn.execute(
            "UPDATE auth_sessions SET verified_at = now(), verified_how = %s WHERE session_hash = %s AND member_id = %s"
            " AND revoked_at IS NULL AND expires_at > now() AND kind = 'browser'", (how, token_hash, member_id)).rowcount
        conn.commit()
    return n > 0


def hash_of(token: str | None) -> str | None:
    return _sha(token) if token else None
