from __future__ import annotations

import logging
import time

from fastapi import Header, HTTPException, Request, status
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.auth.principal import set_key
from app.db.firm_context import set_firm

logger = logging.getLogger(__name__)


def _key_holder(raw_key: str):
    """The live key for ``raw_key`` (keys.Holder), or None if it is unknown, revoked or expired.

    Database failures propagate as 503: an outage must not look like a bad key.
    """
    from app.auth import keys

    try:
        return keys.lookup(raw_key)
    except keys.KeyError_ as exc:  # revoked or expired: say which
        _audit_denied(exc.detail.lower())
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    except Exception as exc:
        logger.error("API key lookup failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication backend unavailable",
        ) from exc


def _member_from_key(request: Request, x_api_key: str) -> str:
    """The holder of a key sent with the request, after every check a key gets: it exists, is live, and its scopes
    cover this method and path. Records the key on the request for the audit trail."""
    holder = _key_holder(x_api_key)
    if holder is None:
        _audit_denied("invalid api key")  # unknown, revoked or expired
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")
    from app.auth import keys

    if not keys.permits(holder, request.method, request.url.path):
        _audit_denied(f"api key scope does not cover {request.method} {request.url.path}", member_id=holder.member_id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This key's scope does not allow this request")
    request.state.key_id = holder.key_id
    return holder.member_id


_ANON_WINDOW = 300.0        # seconds between audit entries for the same anonymous refusal
_ANON_MAX_KEYS = 10_000
_anon_seen: dict[tuple[str, str], list[float]] = {}  # (client address, reason) -> [last written, refused since]


def _audit_denied(reason: str, member_id: str | None = None) -> None:
    """Record a refused request.

    A refusal tied to a person always goes into the audit trail. A refusal with no identity (no session, a bad key)
    is anyone on the internet: writing each one into the hash-chained trail would let anonymous traffic queue every
    audited action behind the chain's lock and grow a table that is never pruned. Those are logged, and written to
    the trail at most once per address and reason every five minutes, with a count.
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
    _FIRM.pop(member_id, None)


def is_active(member_id: str) -> bool:
    """False for a deactivated person. Cached briefly. If the check cannot be made the request is refused with
    503 rather than let through: a missing grant must not quietly readmit a deactivated person."""
    now = time.monotonic()
    hit = _ACTIVE.get(member_id)
    if hit and now - hit[0] < _ACTIVE_TTL:
        return hit[1]
    from app.db.connection import connect

    try:
        with connect("auth") as conn:
            row = conn.execute("""SELECT active AND NOT coalesce(expires_at <= now(), false) AS active FROM members WHERE member_id = %s""",
                               (member_id,)).fetchone()
    except Exception as exc:
        logger.exception("active check failed")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Sign-in check unavailable") from exc
    active = True if row is None else bool(row["active"])
    _ACTIVE[member_id] = (now, active)
    return active


def _refuse_inactive(member_id: str | None) -> None:
    if member_id and not is_active(member_id):
        _audit_denied("deactivated account", member_id=member_id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account has been deactivated or its access period has ended")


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
        with connect("auth") as conn:
            perms = {r["permission"] for r in conn.execute(
                "SELECT DISTINCT rp.permission FROM member_roles mr JOIN role_permissions rp USING (firm_id, role_key) WHERE mr.member_id = %s", (member_id,)).fetchall()}
    except Exception as exc:
        # Refuse rather than treat the caller as a person: an unchecked service key would reach every route.
        logger.exception("service-account check failed")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Sign-in check unavailable") from exc
    service = "integrations.sync" in perms and not ({"*", "content.edit"} & perms)
    _SERVICE[member_id] = (now, service)
    return service


def _confine_service_account(request: Request, member_id: str | None) -> None:
    """A service account reaches the routes made for it and no others: not matters, not documents, not search."""
    if member_id and _is_service_account(member_id) and not request.url.path.startswith(SERVICE_PATHS):
        _audit_denied("service account outside the sync routes", member_id=member_id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This key is for the practice-system sync only")


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# What the Word pane's own session (a bearer token from a one-time ticket) may reach: the pane's routes and the
# Assistant it hosts (plan 38, phase 6), nothing else: no matters list, no admin, no keys, no further tickets.
ADDIN_PATHS = ("/api/word/", "/api/chat/", "/api/playbooks", "/api/ai/models")
# A bearer token is an API key when it carries one of these prefixes (prc_ now; pk_ from the earlier key format).
KEY_PREFIXES = ("prc_", "pk_")
_LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}


def _bearer(request: Request) -> str | None:
    value = request.headers.get("authorization", "")
    scheme, _, token = value.partition(" ")
    return token.strip() or None if scheme.lower() == "bearer" else None


_FIRM: dict[str, tuple[float, str | None, bool]] = {}


def _firm_row(member_id: str) -> tuple[str | None, bool]:
    now = time.monotonic()
    hit = _FIRM.get(member_id)
    if hit and now - hit[0] < _ACTIVE_TTL:
        return hit[1], hit[2]
    from app.db.connection import connect

    with connect("auth") as conn:
        row = conn.execute("SELECT m.firm_id, f.status FROM members m JOIN firms f USING (firm_id) WHERE m.member_id = %s",
                           (member_id,)).fetchone()
    firm, active = (row["firm_id"], row["status"] == "active") if row else (None, True)
    _FIRM[member_id] = (now, firm, active)
    return firm, active


def firm_of(member_id: str | None) -> str | None:
    """The firm a member belongs to. Looked up before the firm is known, so it uses the sign-in login."""
    if not member_id:
        return None
    try:
        return _firm_row(member_id)[0]
    except Exception:
        return None


def _firm_for_request(member_id: str | None) -> str | None:
    """The caller's firm, refusing a suspended firm's people. Unknown members act for no firm (and see nothing)."""
    if not member_id:
        return None
    try:
        firm, active = _firm_row(member_id)
    except Exception as exc:
        logger.exception("firm lookup failed")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Sign-in check unavailable") from exc
    if not active:
        _audit_denied("firm suspended", member_id=member_id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This firm's account is suspended")
    return firm


def _addin_session(request: Request, bearer: str, *, refuse: bool = True) -> str:
    """The member of the Word pane's bearer session, which reaches ``ADDIN_PATHS`` only."""
    from app.auth import sessions

    session = sessions.load(bearer)
    if session is None or session.kind != "addin":
        _audit_denied("expired, revoked or unknown add-in session")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Add-in session expired — sign in again")
    if not request.url.path.startswith(ADDIN_PATHS):
        _audit_denied("add-in session outside the add-in routes", member_id=session.member_id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This sign-in is for the Word add-in only")
    request.state.session_kind = "addin"
    if refuse:
        _refuse_inactive(session.member_id)
    return session.member_id


async def resolve_member(
    request: Request,
    x_api_key: str | None = Header(default=None),
    x_member_id: str | None = Header(default=None),
    x_csrf_token: str | None = Header(default=None),
) -> str | None:
    """Resolve the calling member and fix the firm the rest of the request acts for.

    Async so that the firm set here is part of the request's own context: the endpoint, which runs in a worker
    thread, is started from that context and inherits it. The checks themselves are blocking database work
    and run in a worker thread.
    """
    member_id = await run_in_threadpool(_resolve, request, x_api_key, x_member_id, x_csrf_token)
    firm_id = await run_in_threadpool(_firm_for_request, member_id)
    set_firm(firm_id)
    request.state.firm_id = firm_id
    set_key(getattr(request.state, "key_id", None))
    from app import usage

    usage.set_member(member_id)     # daily usage limits count against this person (plan 36)
    return member_id


def _resolve(
    request: Request,
    x_api_key: str | None,
    x_member_id: str | None,
    x_csrf_token: str | None,
) -> str | None:
    """
    Resolve the calling member.

    AUTH_ENABLED=false (development): trusts X-Member-Id; no header is refused (401).
    AUTH_ENABLED=true:
      1. Browser session cookie (firm OIDC sign-in). Writes must carry X-CSRF-Token.
      2. X-Api-Key (service callers).
      X-Member-Id is never an identity; if sent, it must match the resolved member.
    """
    bearer = _bearer(request)
    if bearer and bearer.startswith(KEY_PREFIXES) and not x_api_key:
        # A key sent the standard way (directories, AI clients): treated exactly as X-Api-Key.
        x_api_key, bearer = bearer, None
    if not settings.auth_enabled and bearer:
        # The pane's session means the same with sign-in off: never fall back to the header.
        return _addin_session(request, bearer)
    if not settings.auth_enabled:
        # Dev mode trusts X-Member-Id. That is only safe on the
        # developer's own machine, so any other client address is refused.
        host = request.client.host if request.client else ""
        if host not in _LOOPBACK and not settings.dev_auth_any_host:
            _audit_denied(f"auth disabled; non-loopback client {host}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sign-in is disabled on this server; it only accepts local requests",
            )
        if x_api_key:
            # A key that is actually sent is resolved exactly as in production (hash, expiry, revocation, scope; the
            # agent switch-off follows in the agent routes). A header naming someone else is refused (plan 35, R1).
            member_id = _member_from_key(request, x_api_key)
            if x_member_id and x_member_id != member_id:
                _audit_denied("member header does not match the key's holder", member_id=member_id)
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="X-Member-Id does not match the key's holder")
            _refuse_inactive(member_id)
            _confine_service_account(request, member_id)
            return member_id
        x_member_id = x_member_id or settings.dev_default_member or None
        if not x_member_id:
            # Nobody named means nobody: the "no identity sees everything" reading is kept for the
            # system's own jobs, which call the service layer directly and never come through here.
            _audit_denied("auth disabled; no X-Member-Id")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Name a member with the X-Member-Id header (development sign-in)",
            )
        _refuse_inactive(x_member_id)
        _confine_service_account(request, x_member_id)
        return x_member_id

    from app.auth import sessions

    if bearer and not x_api_key:
        # The Word pane's own session. Not ambient like a cookie, so no CSRF token, but the pane's routes only.
        member_id = _addin_session(request, bearer, refuse=False)
    elif (token := request.cookies.get(sessions.SESSION_COOKIE)) and not x_api_key:
        session = sessions.load(token)
        if session is None or session.kind != "browser":
            _audit_denied("expired or revoked session")
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired — sign in again")
        if request.method not in SAFE_METHODS and not sessions.csrf_ok(session, x_csrf_token):
            _audit_denied("missing or invalid CSRF token", member_id=session.member_id)
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token missing or invalid")
        member_id = session.member_id
        request.state.session_kind = "browser"
    else:
        if not x_api_key:
            _audit_denied("no session or api key")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sign-in required",
            )
        member_id = _member_from_key(request, x_api_key)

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
