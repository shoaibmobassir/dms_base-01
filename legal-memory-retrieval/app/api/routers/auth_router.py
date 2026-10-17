"""Signing in and out (plan 25 S4): single sign-on, email and password with an authenticator code, links to set
a password, the person's own sessions and authenticator, and an administrator ending someone's sessions.

Mounted without the router-wide ``resolve_member`` dependency (these endpoints create identity); the endpoints
for a signed-in person resolve the caller themselves.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.audit import events as audit
from app.auth import handoff, local, oidc, public_firm, sessions
from app.auth.deps import resolve_member
from app.config import settings
from app.db.connection import connect
from app.db.firm_context import use_firm
from app.observability.request_id import current_client_ip

log = logging.getLogger(__name__)
router = APIRouter(tags=["auth"])


def _local(fn, *args, **kwargs):
    from app import access

    try:
        return fn(*args, **kwargs)
    except (local.SignInError, access.AccessError) as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


class PasswordSignIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)
    firm: str | None = Field(default=None, max_length=41)
    next: str | None = Field(default=None, max_length=500)


class CodeStep(BaseModel):
    challenge: str = Field(min_length=10, max_length=100)
    code: str = Field(min_length=6, max_length=32)  # six digits, or a recovery code (xxxxxxxxxx-xxxxxxxxxx)


class Forgot(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    firm: str | None = Field(default=None, max_length=41)


class SetPassword(BaseModel):
    token: str = Field(min_length=10, max_length=100)
    password: str = Field(min_length=1, max_length=256)


class ChangePassword(BaseModel):
    current: str = Field(min_length=1, max_length=256)
    new: str = Field(min_length=1, max_length=256)


def same_origin(request: Request) -> None:
    """A sign-in form may only be posted from this site. A browser always says where a cross-site POST came from;
    without this check another site could sign a visitor into an account of the attacker's (login CSRF).
    Programs that send no Origin are not browsers, and are let through."""
    origin = request.headers.get("origin")
    if not origin:
        return
    own = {f"{request.url.scheme}://{request.url.netloc}", settings.public_base_url.rstrip("/"), *settings.cors_origin_list}
    if origin.rstrip("/") not in own:
        audit.record("auth.request", member_id=None, outcome="denied", detail={"reason": f"cross-site sign-in post from {origin}"})
        raise HTTPException(status_code=403, detail="Sign in from Precentis itself")


def _signed_in(outcome: local.Outcome, extra: dict | None = None) -> JSONResponse:
    response = JSONResponse({"signed_in": True, "member_id": outcome.member_id, "next": outcome.next_path,
                             "recovery_codes": outcome.recovery_codes, **(extra or {})})
    sessions.set_cookies(response, outcome.token, outcome.csrf)
    return response


@router.get("/config")
def auth_config(firm: str | None = Query(default=None, max_length=41), email: str | None = Query(default=None, max_length=254)) -> dict:
    """What the sign-in screen should offer, for the firm the email or address points to. Says nothing about
    whether a particular person exists: only which firm the address belongs to, and how that firm signs in."""
    firm_id = public_firm.firm_for_sign_in(email, firm)
    base = {"auth_enabled": settings.auth_enabled, "api_key_login": settings.auth_enabled and settings.allow_api_key_browser_login,
            # The deployment's own provider can be offered before anyone types an email (it belongs to the default firm).
            "deployment_sso": settings.oidc_enabled}
    if firm_id is None:
        return {**base, "known": False, "firm": None, "oidc_enabled": False, "password_enabled": False, "mfa_required": False}
    with connect("auth") as conn:
        password = bool(local.firm_setting(conn, firm_id, "auth.password_enabled"))
        mfa = bool(local.firm_setting(conn, firm_id, "auth.require_mfa"))
        name = conn.execute("SELECT name, slug FROM firms WHERE firm_id = %s", (firm_id,)).fetchone()
    return {
        **base,
        "known": True,
        "oidc_enabled": oidc.config_for(firm_id) is not None,
        "password_enabled": password,
        "mfa_required": mfa,
        "firm": {"name": name["name"], "slug": name["slug"]} if name else None,
    }


@router.get("/login")
def login(next: str | None = Query(default=None), firm: str | None = Query(default=None, max_length=41),
          email: str | None = Query(default=None, max_length=254)) -> RedirectResponse:
    firm_id = public_firm.firm_for_sign_in(email, firm)
    if firm_id is None and not email and settings.oidc_enabled:
        # No email and no firm in the address: the deployment's own provider, which belongs to the default firm.
        firm_id = settings.default_firm_id
    if firm_id is None:
        raise HTTPException(status_code=404, detail="No organization signs in with that email address")
    if oidc.config_for(firm_id) is None:
        raise HTTPException(status_code=404, detail="Firm sign-in is not configured")
    return RedirectResponse(oidc.begin_login(next, firm_id=firm_id, login_hint=email), status_code=302)


@router.get("/callback")
def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
    if error or not code or not state:
        audit.record("auth.sign_in", member_id=None, outcome="denied", detail={"reason": error or "missing code/state"})
        return RedirectResponse("/ui/?signin=failed", status_code=302)
    try:
        who = oidc.complete_login(code, state)
    except oidc.OIDCError as exc:
        log.warning("sign-in failed: %s", exc)
        audit.record("auth.sign_in", member_id=None, outcome="denied", detail={"reason": str(exc)})
        return RedirectResponse("/ui/?signin=failed", status_code=302)
    response = RedirectResponse(who.next_path, status_code=302)
    sessions.create(response, who.member_id, subject=who.subject, ip=current_client_ip() or None,
                    user_agent=request.headers.get("user-agent"), amr="sso")
    with use_firm(who.firm_id):
        audit.record("auth.sign_in", member_id=who.member_id, detail={"method": "oidc", "email": who.email, "created": who.created})
    return response


# ── email and password ───────────────────────────────────────────────────────

@router.post("/password", dependencies=[Depends(same_origin)])
def password_sign_in(body: PasswordSignIn, request: Request):
    """A correct password either signs in, or (when a code is needed) answers with the step that asks for it,
    with a new authenticator's details if the person has none yet."""
    out = _local(local.password_sign_in, body.email, body.password, firm_slug=body.firm, next_path=body.next or "/ui/",
                 ip=current_client_ip() or None, user_agent=request.headers.get("user-agent"))
    if out.challenge:
        return {"signed_in": False, "code_required": True, "challenge": out.challenge, "enroll": out.enroll}
    return _signed_in(out)


@router.post("/password/code", dependencies=[Depends(same_origin)])
def password_code(body: CodeStep, request: Request):
    out = _local(local.complete_code, body.challenge, body.code, ip=current_client_ip() or None,
                 user_agent=request.headers.get("user-agent"))
    return _signed_in(out)


@router.post("/password/forgot", status_code=202, dependencies=[Depends(same_origin)])
def password_forgot(body: Forgot) -> dict:
    """Always the same answer, whether or not the address has an account."""
    local.forgot(body.email, firm_slug=body.firm, ip=current_client_ip() or None)
    return {"sent": "If that address can sign in with a password, a link to reset it is on its way."}


@router.post("/password/set", dependencies=[Depends(same_origin)])
def password_set(body: SetPassword) -> dict:
    """Spend an invitation or reset link on a new password; then sign in with it."""
    return _local(local.set_with_link, body.token, body.password)


@router.post("/password/change", status_code=204)
def password_change(body: ChangePassword, request: Request, member_id: str | None = Depends(resolve_member)) -> Response:
    _local(local.change_password, member_id, body.current, body.new, keep_session=request.cookies.get(sessions.SESSION_COOKIE))
    return Response(status_code=204)


# ── the signed-in person ─────────────────────────────────────────────────────

@router.get("/session")
def session(request: Request) -> dict:
    """The signed-in member for the current browser session (401 if none)."""
    current = sessions.load(request.cookies.get(sessions.SESSION_COOKIE))
    if current is None:
        raise HTTPException(status_code=401, detail="Not signed in")
    with connect("auth") as conn:  # before the firm is known: the session names the person, and so the firm
        person = conn.execute(
            "SELECT member_id, name, role, practice_areas, specializations, office, joined_year, is_lawyer "
            "FROM members WHERE member_id = %s",
            (current.member_id,),
        ).fetchone()
    return {"person": person}


@router.get("/sessions")
def my_sessions(request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    this = sessions.hash_of(request.cookies.get(sessions.SESSION_COOKIE))
    items = sessions.list_for(member_id)
    for s in items:
        s["current"] = bool(this and this.startswith(s["session_ref"]))
    return {"items": items}


@router.delete("/sessions/{session_ref}", status_code=204)
def end_my_session(session_ref: str, member_id: str | None = Depends(resolve_member)) -> Response:
    if not sessions.revoke_ref(member_id, session_ref):
        raise HTTPException(status_code=404, detail="Session not found")
    audit.record("auth.session_ended", member_id=member_id, detail={"session": session_ref[:12]})
    return Response(status_code=204)


@router.get("/mfa")
def my_mfa(member_id: str | None = Depends(resolve_member)) -> dict:
    return local.mfa_status(member_id)


@router.post("/mfa/recovery-codes")
def my_recovery_codes(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"recovery_codes": _local(local.new_recovery_codes, member_id)}


@router.post("/logout", status_code=204)
def logout(request: Request) -> Response:
    token = request.cookies.get(sessions.SESSION_COOKIE)
    current = sessions.load(token)
    # Sign-out is state-changing: require the CSRF token so a third-party page can't log users out.
    if current is not None and not sessions.csrf_ok(current, request.headers.get("x-csrf-token")):
        raise HTTPException(status_code=403, detail="CSRF token missing or invalid")
    member = sessions.revoke(token)
    response = Response(status_code=204)
    sessions.clear_cookies(response)
    if member:
        from app.auth.deps import firm_of

        with use_firm(firm_of(member)):
            audit.record("auth.sign_out", member_id=member)
    return response


# ── Office add-ins: a one-time ticket from the browser, spent once for a session of the add-in's own ────────

class ExchangeBody(BaseModel):
    ticket: str = Field(min_length=10, max_length=200)


def browser_only(request: Request) -> None:
    """Tickets are asked for by a person in the browser. Neither a key nor an add-in's own session may ask for one,
    so a leaked key or add-in token cannot keep making itself new sessions."""
    if getattr(request.state, "key_id", None) or getattr(request.state, "session_kind", None) == "addin":
        raise HTTPException(status_code=403, detail="Ask for a sign-in ticket from Precentis in the browser")


@router.post("/handoff/ticket")
def handoff_ticket(request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    """The signed-in browser asks for a one-time ticket to hand to an Office add-in (five minutes, one use)."""
    if not member_id:
        raise HTTPException(status_code=401, detail="Sign in first")
    browser_only(request)
    ticket, expires = handoff.create_ticket(member_id)
    audit.record("auth.handoff_ticket", member_id=member_id, detail={"purpose": "addin"})
    return {"ticket": ticket, "expires_at": expires.isoformat(), "expires_in_seconds": handoff.TICKET_TTL_SECONDS}


@router.post("/handoff/exchange")
def handoff_exchange(body: ExchangeBody, request: Request) -> dict:
    """An add-in spends its ticket for a session of its own, sent afterwards as ``Authorization: Bearer``."""
    from app.auth import throttle

    if not throttle.hit(f"handoff:{current_client_ip() or '-'}", limit=20, window_seconds=300):
        raise HTTPException(status_code=429, detail="Too many attempts; wait a few minutes")
    session = handoff.exchange_ticket(body.ticket, ip=current_client_ip() or None, user_agent=request.headers.get("user-agent"))
    if session is None:
        audit.record("auth.handoff_exchange", member_id=None, outcome="denied", detail={"reason": "unknown, used or expired ticket"})
        raise HTTPException(status_code=401, detail="This sign-in link has expired or was already used. Sign in again.")
    with use_firm(session["firm_id"]):
        audit.record("auth.handoff_exchange", member_id=session["member_id"], detail={"kind": "addin"})
    return session


@router.post("/addin/logout", status_code=204)
def addin_logout(request: Request) -> Response:
    """Sign the add-in out: its bearer session ends at once."""
    header = request.headers.get("authorization") or ""
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    member = sessions.revoke(token) if token else None
    if member:
        from app.auth.deps import firm_of

        with use_firm(firm_of(member)):
            audit.record("auth.sign_out", member_id=member, detail={"kind": "addin"})
    return Response(status_code=204)


# ── administrators ───────────────────────────────────────────────────────────

def _in_my_firm(target: str) -> bool:
    with connect() as conn:  # the caller's firm login: someone in another firm is simply not there
        return conn.execute("SELECT 1 FROM members WHERE member_id = %s", (target,)).fetchone() is not None


@router.post("/members/{target}/revoke-sessions")
def revoke_member_sessions(target: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """End every session of a member (leaver, lost device, deprovisioning). Needs users.manage."""
    if not audit.has_permission(member_id, "users.manage"):
        audit.record("admin.revoke_sessions", member_id=member_id, outcome="denied", object_type="member", object_id=target)
        raise HTTPException(status_code=403, detail="Requires the 'users.manage' permission")
    if not _in_my_firm(target):
        raise HTTPException(status_code=404, detail="Person not found")
    n = sessions.revoke_all(target)
    audit.record("admin.revoke_sessions", member_id=member_id, object_type="member", object_id=target, detail={"sessions": n})
    return {"revoked": n}


@router.post("/members/{target}/password-invite")
def invite_to_set_password(target: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Send someone a link to set their password. The link is also in the answer, to pass on by hand when the
    server has no mail set up."""
    with connect() as conn:
        return _local(local.invite, conn, member_id, target)


@router.delete("/members/{target}/mfa")
def reset_member_mfa(target: str, member_id: str | None = Depends(resolve_member)) -> dict:
    with connect() as conn:
        return _local(local.reset_mfa, conn, member_id, target)
