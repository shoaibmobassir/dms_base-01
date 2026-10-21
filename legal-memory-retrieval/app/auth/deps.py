from __future__ import annotations

import hashlib
import logging
import time

from fastapi import Header, HTTPException, Request, status

from app.config import settings

logger = logging.getLogger(__name__)


def _hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


def _member_for_key(raw_key: str) -> str | None:
    """Return the member that owns ``raw_key``, or None if the key is unknown.

    Database failures propagate as 503: an outage must not look like a bad key.
    """
    from app.db.connection import connect

    try:
        with connect() as conn:
            row = conn.execute(
                "SELECT member_id FROM api_keys WHERE key_hash = %s",
                (_hash_key(raw_key),),
            ).fetchone()
    except Exception as exc:
        logger.error("API key lookup failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication backend unavailable",
        ) from exc
    return row["member_id"] if row else None


def _audit_denied(reason: str, member_id: str | None = None) -> None:
    from app.audit import events as audit

    audit.record("auth.request", member_id=member_id, outcome="denied", detail={"reason": reason})


_ACTIVE: dict[str, tuple[float, bool]] = {}
_ACTIVE_TTL = 15.0


def forget_active(member_id: str) -> None:
    """Drop the cached "is this person active" answer (after a deactivation or reactivation)."""
    _ACTIVE.pop(member_id, None)
    _SERVICE.pop(member_id, None)


def _is_active(member_id: str) -> bool:
    """False for a deactivated person. Cached briefly; an unreachable database does not lock everyone out."""
    now = time.monotonic()
    hit = _ACTIVE.get(member_id)
    if hit and now - hit[0] < _ACTIVE_TTL:
        return hit[1]
    from app.db.connection import connect

    try:
        with connect() as conn:
            row = conn.execute("SELECT active FROM members WHERE member_id = %s", (member_id,)).fetchone()
    except Exception:
        return True
    active = True if row is None else bool(row["active"])
    _ACTIVE[member_id] = (now, active)
    return active


def _refuse_inactive(member_id: str | None) -> None:
    if member_id and not _is_active(member_id):
        _audit_denied("deactivated account", member_id=member_id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account has been deactivated")


_SERVICE: dict[str, tuple[float, bool]] = {}
SERVICE_PATHS = ("/api/integrations/practice/",)


def _is_service_account(member_id: str) -> bool:
    """A key for another system, not a person: it may bring records in (integrations.sync) and its roles allow
    nothing to be changed by hand. Cached briefly, like the active check."""
    now = time.monotonic()
    hit = _SERVICE.get(member_id)
    if hit and now - hit[0] < _ACTIVE_TTL:
        return hit[1]
    from app.db.connection import connect

    try:
        with connect() as conn:
            perms = {r["permission"] for r in conn.execute(
                "SELECT DISTINCT rp.permission FROM member_roles mr JOIN role_permissions rp USING (role_key) WHERE mr.member_id = %s", (member_id,)).fetchall()}
    except Exception:
        return False
    service = "integrations.sync" in perms and not ({"*", "content.edit"} & perms)
    _SERVICE[member_id] = (now, service)
    return service


def _confine_service_account(request: Request, member_id: str | None) -> None:
    """A service account reaches the routes made for it and no others: not matters, not documents, not search."""
    if member_id and _is_service_account(member_id) and not request.url.path.startswith(SERVICE_PATHS):
        _audit_denied("service account outside the sync routes", member_id=member_id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This key is for the practice-system sync only")


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}


def resolve_member(
    request: Request,
    x_api_key: str | None = Header(default=None),
    x_member_id: str | None = Header(default=None),
    x_csrf_token: str | None = Header(default=None),
) -> str | None:
    """
    Resolve the calling member.

    AUTH_ENABLED=false (development): trusts X-Member-Id; no header = anonymous admin.
    AUTH_ENABLED=true:
      1. Browser session cookie (firm OIDC sign-in). Writes must carry X-CSRF-Token.
      2. X-Api-Key (service callers).
      X-Member-Id is never an identity; if sent, it must match the resolved member.
    """
    if not settings.auth_enabled:
        # Dev mode trusts X-Member-Id (none = anonymous admin). That is only safe on the
        # developer's own machine, so any other client address is refused.
        host = request.client.host if request.client else ""
        if host not in _LOOPBACK and not settings.dev_auth_any_host:
            _audit_denied(f"auth disabled; non-loopback client {host}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sign-in is disabled on this server; it only accepts local requests",
            )
        _refuse_inactive(x_member_id)
        _confine_service_account(request, x_member_id)
        return x_member_id

    from app.auth import sessions

    token = request.cookies.get(sessions.SESSION_COOKIE)
    if token and not x_api_key:
        session = sessions.load(token)
        if session is None:
            _audit_denied("expired or revoked session")
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired — sign in again")
        if request.method not in SAFE_METHODS and not sessions.csrf_ok(session, x_csrf_token):
            _audit_denied("missing or invalid CSRF token", member_id=session.member_id)
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token missing or invalid")
        member_id = session.member_id
    else:
        if not x_api_key:
            _audit_denied("no session or api key")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sign-in required",
            )
        member_id = _member_for_key(x_api_key)
        if member_id is None:
            _audit_denied("invalid api key")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid API key",
            )

    # If the caller also supplied an explicit member override, it must match.
    if x_member_id and x_member_id != member_id:
        _audit_denied("member header does not match identity", member_id=member_id)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="X-Member-Id does not match the signed-in identity",
        )

    _refuse_inactive(member_id)
    _confine_service_account(request, member_id)
    return member_id
