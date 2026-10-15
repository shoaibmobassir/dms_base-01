from __future__ import annotations

import hashlib
import logging
import time

from fastapi import Header, HTTPException, Request, status

from app.config import settings

logger = logging.getLogger(__name__)


def _hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


# What each kind of key may reach. A key given to an outside AI client is an "mcp" key: it can search and fetch
# through /api/mcp under its owner's access and nothing else, so a leaked one cannot change or delete anything.
KEY_SCOPES = ("full", "read", "mcp", "addin")
_SCOPE_PATHS = {"mcp": ("/api/mcp",), "addin": ("/api/addin/",)}
_TOUCH_KEY_EVERY = 60.0
_key_touched: dict[str, float] = {}


def _key_row(raw_key: str) -> dict | None:
    """The key's row (owner, scope, end), or None if the key is unknown, revoked or expired.

    Database failures propagate as 503: an outage must not look like a bad key.
    """
    from app.db.connection import connect

    try:
        with connect() as conn:
            row = conn.execute(
                "SELECT key_hash, member_id, scope, expires_at, revoked_at, expires_at <= now() AS expired "
                "FROM api_keys WHERE key_hash = %s",
                (_hash_key(raw_key),),
            ).fetchone()
            if row and not row["revoked_at"] and not row["expired"]:
                now = time.monotonic()
                if now - _key_touched.get(row["key_hash"], 0.0) > _TOUCH_KEY_EVERY:
                    _key_touched[row["key_hash"]] = now
                    conn.execute("UPDATE api_keys SET last_used_at = now() WHERE key_hash = %s", (row["key_hash"],))
                    conn.commit()
    except Exception as exc:
        logger.error("API key lookup failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication backend unavailable",
        ) from exc
    if row is None:
        return None
    if row["revoked_at"] or row["expired"]:
        _audit_denied("revoked api key" if row["revoked_at"] else "expired api key", member_id=row["member_id"])
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="This API key has been revoked" if row["revoked_at"] else "This API key has expired")
    return row


def _member_for_key(raw_key: str) -> str | None:
    row = _key_row(raw_key)
    return row["member_id"] if row else None


def _confine_key_scope(request: Request, row: dict) -> None:
    """A key that is not "full" reaches only what its scope allows."""
    scope = row.get("scope") or "full"
    if scope == "full":
        return
    path = request.url.path
    if scope == "read":
        allowed = request.method in SAFE_METHODS or path.startswith("/api/mcp")
    else:
        allowed = path.startswith(_SCOPE_PATHS.get(scope, ("/nowhere/",)))
    if not allowed:
        _audit_denied(f"{scope} key used outside its scope", member_id=row["member_id"])
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"This key is limited to {scope} use")


_ANON_WINDOW = 300.0        # seconds between audit entries for the same anonymous refusal
_ANON_MAX_KEYS = 10_000
_anon_seen: dict[tuple[str, str], list[float]] = {}  # (client address, reason) -> [last written, refused since]


def _audit_denied(reason: str, member_id: str | None = None) -> None:
    """Record a refused request.

    A refusal tied to a person always goes into the audit trail. A refusal with no identity (no session, a bad key)
    is anyone on the internet: writing each one into the hash-chained trail would let anonymous traffic queue up
    every audited action in the firm behind the chain's lock and grow a table that can never be pruned. Those are
    logged, and written to the trail at most once per address and reason every five minutes, with a count.
    """
    from app.audit import events as audit
    from app.observability.request_id import current_client_ip

    if member_id:
        audit.record("auth.request", member_id=member_id, outcome="denied", detail={"reason": reason})
        return
    key = (current_client_ip() or "", reason)
    now = time.monotonic()
    logger.warning("refused anonymous request: %s (client %s)", reason, key[0] or "unknown")
    seen = _anon_seen.get(key)
    if seen and now - seen[0] < _ANON_WINDOW:
        seen[1] += 1
        return
    if len(_anon_seen) >= _ANON_MAX_KEYS:
        _anon_seen.clear()  # bounded memory; at worst one extra entry per address
    suppressed = seen[1] if seen else 0
    _anon_seen[key] = [now, 0]
    audit.record("auth.request", member_id=None, outcome="denied",
                 detail={"reason": reason, "refused_since_last_entry": suppressed, "window_seconds": int(_ANON_WINDOW)})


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
    except Exception as exc:
        # Unknown is not "active": a database outage must not let a deactivated person back in.
        logger.error("active-member check failed: %s", exc)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Authentication backend unavailable") from exc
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
    except Exception as exc:
        logger.error("service-account check failed: %s", exc)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Authentication backend unavailable") from exc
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


ADDIN_PATHS = ("/api/addin/",)


def _bearer(authorization: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip() or None
    return None


def resolve_member(
    request: Request,
    x_api_key: str | None = Header(default=None),
    x_member_id: str | None = Header(default=None),
    x_csrf_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> str | None:
    """
    Resolve the calling member.

    AUTH_ENABLED=false (development): trusts X-Member-Id; no header = anonymous admin.
    AUTH_ENABLED=true:
      1. Browser session cookie (firm OIDC sign-in). Writes must carry X-CSRF-Token.
      2. X-Api-Key (service callers).
      X-Member-Id is never an identity; if sent, it must match the resolved member.
    """
    if not settings.auth_enabled and _bearer(authorization):
        # An add-in's session means the same with sign-in off: never fall back to "anonymous administrator".
        from app.auth import sessions

        session = sessions.load(_bearer(authorization))
        if session is None or session.kind != "addin" or not request.url.path.startswith(ADDIN_PATHS):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Add-in session expired — sign in again")
        _refuse_inactive(session.member_id)
        return session.member_id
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

    bearer = _bearer(authorization)
    token = request.cookies.get(sessions.SESSION_COOKIE)
    if bearer and not x_api_key:
        # An Office add-in's own session (from a one-time ticket). Not ambient like a cookie, so no CSRF token,
        # but it reaches the add-in's routes only.
        session = sessions.load(bearer)
        if session is None or session.kind != "addin":
            _audit_denied("expired, revoked or unknown add-in session")
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Add-in session expired — sign in again")
        if not request.url.path.startswith(ADDIN_PATHS):
            _audit_denied("add-in session outside the add-in routes", member_id=session.member_id)
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This sign-in is for the Office add-in only")
        member_id = session.member_id
    elif token and not x_api_key:
        session = sessions.load(token)
        if session is None or session.kind != "browser":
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
        key = _key_row(x_api_key)
        if key is None:
            _audit_denied("invalid api key")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid API key",
            )
        member_id = key["member_id"]
        _confine_key_scope(request, key)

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
