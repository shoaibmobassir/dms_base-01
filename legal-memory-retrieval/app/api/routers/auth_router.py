"""Signing in and out (plan 25 S4): single sign-on, email and password with an authenticator code, links to set
a password, the person's own sessions and authenticator, and an administrator ending someone's sessions.

Mounted without the router-wide ``resolve_member`` dependency (these endpoints create identity); the endpoints
for a signed-in person resolve the caller themselves.
"""
from __future__ import annotations

import secrets

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.audit import events as audit
from app.auth import local, oidc, public_firm, sessions, step_up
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


class EmailLink(BaseModel):
    challenge: str = Field(min_length=10, max_length=100)
    access_token: str = Field(min_length=20, max_length=4000)


class ResetWithCode(BaseModel):
    challenge: str = Field(min_length=10, max_length=100)
    code: str = Field(min_length=6, max_length=12)
    password: str = Field(min_length=1, max_length=256)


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


@router.get("/dev-directory")
def dev_directory(request: Request, firm: str | None = Query(default=None, max_length=41)) -> dict:
    """Members the local persona switcher can offer before anyone is signed in.

    Sign-in is off in development, and the directory otherwise requires a named member. This list is only
    the names and roles, only on this machine, and only while sign-in is off.
    """
    if settings.auth_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    host = request.client.host if request.client else ""
    if host not in {"127.0.0.1", "::1", "localhost", "testclient"} and not settings.dev_auth_any_host:
        raise HTTPException(status_code=401, detail="Sign-in is disabled on this server; it only accepts local requests")
    # A caller who names themselves (the persona already chosen) sees their own firm's people, never another firm's.
    named = request.headers.get("x-member-id")
    from app.auth.deps import firm_of

    firm_id = (firm_of(named) if named else None) or public_firm.firm_for_sign_in(None, firm) or settings.default_firm_id
    with use_firm(firm_id):
        with connect() as conn:
            rows = conn.execute(
                """
                SELECT member_id, name, role, practice_areas, specializations,
                       office, joined_year, is_lawyer
                FROM members
                WHERE active AND NOT coalesce(is_service, false)
                  AND coalesce(email, '') NOT ILIKE 'test.%%'
                ORDER BY is_lawyer DESC, role, name
                """
            ).fetchall()
    return {"items": list(rows)}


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
    # Tie the sign-in to this browser (plan 35 F13, login CSRF): only the browser holding this cookie can finish it.
    binding = secrets.token_urlsafe(32)
    response = RedirectResponse(oidc.begin_login(next, firm_id=firm_id, login_hint=email, binding=binding), status_code=302)
    response.set_cookie(oidc.LOGIN_COOKIE, binding, max_age=int(oidc.LOGIN_TTL.total_seconds()), httponly=True,
                        secure=settings.cookies_secure, samesite="lax", path="/api/auth")
    return response


@router.get("/callback")
def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
    door = oidc.door_request(state)
    if door is not None:
        # A sign-in through the desktop-client door (plan 35 F1): never a Precentis session, never a new person.
        from app.agents import oauth_door
        from app.api.routers.agent_oauth import _page

        return _page(oauth_door.callback(None if error else code, state, door, dict(request.cookies)))
    if oidc.step_up_request(state):
        return _step_up_callback(request, None if error else code, state)
    if error or not code or not state:
        audit.record("auth.sign_in", member_id=None, outcome="denied", detail={"reason": error or "missing code/state"})
        return RedirectResponse("/ui/?signin=failed", status_code=302)
    try:
        who = oidc.complete_login(code, state, request.cookies.get(oidc.LOGIN_COOKIE))
    except oidc.OIDCError as exc:
        log.warning("sign-in failed: %s", exc)
        audit.record("auth.sign_in", member_id=None, outcome="denied", detail={"reason": str(exc)})
        return RedirectResponse("/ui/?signin=failed", status_code=302)
    response = RedirectResponse(who.next_path, status_code=302)
    response.delete_cookie(oidc.LOGIN_COOKIE, path="/api/auth")
    sessions.create(response, who.member_id, subject=who.subject, ip=current_client_ip() or None,
                    user_agent=request.headers.get("user-agent"), amr="sso")
    with use_firm(who.firm_id):
        audit.record("auth.sign_in", member_id=who.member_id, detail={"method": "oidc", "email": who.email, "created": who.created})
    return response


# ── confirm it is you before a sensitive action (plan 38 R8.3) ────────────────

class StepUp(BaseModel):
    code: str | None = Field(default=None, min_length=6, max_length=32)
    password: str | None = Field(default=None, min_length=1, max_length=256)


def _browser_member(request: Request, member_id: str | None) -> str:
    if getattr(request.state, "session_kind", None) != "browser" or not member_id:
        raise HTTPException(status_code=400, detail="Confirming is for a signed-in browser")
    return member_id


@router.get("/step-up")
def step_up_status(request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    """Whether this session confirmed recently, until when, and the ways the person can confirm."""
    if getattr(request.state, "session_kind", None) != "browser":
        return {"fresh": True, "fresh_until": None, "minutes": None, "methods": [], "applies": False}
    return {**step_up.status(request.cookies.get(sessions.SESSION_COOKIE), member_id), "applies": True}


@router.post("/step-up")
def step_up_confirm(body: StepUp, request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    who = _browser_member(request, member_id)
    try:
        how = step_up.confirm(request.cookies.get(sessions.SESSION_COOKIE), who, code=body.code, password=body.password)
    except step_up.StepUpError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    return {"confirmed": True, "method": how, **step_up.status(request.cookies.get(sessions.SESSION_COOKIE), who)}


@router.get("/step-up/sso")
def step_up_sso(request: Request) -> RedirectResponse:
    """Open in a small window: the firm's identity provider asks the person to sign in again, then the window closes.
    A plain navigation (no CSRF token), so the session is read from its cookie here."""
    token = request.cookies.get(sessions.SESSION_COOKIE)
    current = sessions.load(token)
    if current is None or current.kind != "browser":
        raise HTTPException(status_code=401, detail="Not signed in")
    from app.auth.deps import firm_of

    firm_id = firm_of(current.member_id)
    if "sso" not in step_up.methods(current.member_id) or oidc.config_for(firm_id) is None:
        raise HTTPException(status_code=409, detail="Single sign-on is not set up for you")
    with connect("auth") as conn:
        email = (conn.execute("SELECT email FROM members WHERE member_id = %s", (current.member_id,)).fetchone() or {}).get("email")
    binding = secrets.token_urlsafe(32)
    url = oidc.begin_login("/ui/", firm_id=firm_id, login_hint=email, binding=binding, step_up_session_hash=sessions.hash_of(token))
    response = RedirectResponse(url, status_code=302)
    response.set_cookie(oidc.LOGIN_COOKIE, binding, max_age=int(oidc.LOGIN_TTL.total_seconds()), httponly=True,
                        secure=settings.cookies_secure, samesite="lax", path="/api/auth")
    return response


_STEP_UP_DONE = """<!doctype html><meta charset="utf-8"><title>Precentis</title>
<body style="font:15px system-ui;margin:40px;color:#3b1f2b"><p>{message}</p>
<script>try{{window.opener&&window.opener.postMessage({{type:"precentis:step-up",ok:{ok}}},location.origin)}}catch(e){{}}
setTimeout(function(){{window.close()}},{delay})</script></body>"""


def _step_up_callback(request: Request, code: str | None, state: str) -> HTMLResponse:
    """The end of a confirming round trip: refresh the session that asked; never start a new one."""
    ok = False
    try:
        if not code:
            raise oidc.OIDCError("the identity provider did not confirm")
        member_id, session_hash = oidc.complete_step_up(code, state, request.cookies.get(oidc.LOGIN_COOKIE))
        ok = sessions.mark_verified(session_hash, member_id, "sso")
        with use_firm(oidc_firm(member_id)):
            audit.record("auth.step_up", member_id=member_id, outcome="success" if ok else "denied", detail={"method": "sso"})
    except oidc.OIDCError as exc:
        log.warning("step-up sign-in failed: %s", exc)
        audit.record("auth.step_up", member_id=None, outcome="denied", detail={"method": "sso", "reason": str(exc)})
    page = _STEP_UP_DONE.format(message="Confirmed. You can close this window." if ok else "That did not work. Close this window and try again.",
                                ok="true" if ok else "false", delay=600 if ok else 4000)
    response = HTMLResponse(page)
    response.delete_cookie(oidc.LOGIN_COOKIE, path="/api/auth")
    return response


def oidc_firm(member_id: str) -> str | None:
    from app.auth.deps import firm_of

    return firm_of(member_id)


# ── email and password ───────────────────────────────────────────────────────

@router.post("/password", dependencies=[Depends(same_origin)])
def password_sign_in(body: PasswordSignIn, request: Request):
    """A correct password either signs in, or (when a code is needed) answers with the step that asks for it,
    with a new authenticator's details if the person has none yet."""
    out = _local(local.password_sign_in, body.email, body.password, firm_slug=body.firm, next_path=body.next or "/ui/",
                 ip=current_client_ip() or None, user_agent=request.headers.get("user-agent"), origin=request.headers.get("origin"))
    if out.challenge:
        return {"signed_in": False, "code_required": True, "challenge": out.challenge, "enroll": out.enroll,
                "method": out.method, "sent_to": out.sent_to, "notice": out.notice}
    return _signed_in(out)


@router.post("/password/email-link", dependencies=[Depends(same_origin)])
def password_email_link(body: EmailLink, request: Request):
    """The link in the emailed code's message: Supabase sent the browser back with an access token for the address."""
    out = _local(local.complete_email_link, body.challenge, body.access_token, ip=current_client_ip() or None,
                 user_agent=request.headers.get("user-agent"))
    return _signed_in(out)


@router.post("/password/code", dependencies=[Depends(same_origin)])
def password_code(body: CodeStep, request: Request):
    out = _local(local.complete_code, body.challenge, body.code, ip=current_client_ip() or None,
                 user_agent=request.headers.get("user-agent"))
    return _signed_in(out)


@router.post("/password/forgot", status_code=202, dependencies=[Depends(same_origin)])
def password_forgot(body: Forgot, request: Request) -> dict:
    """Always the same answer, whether or not the address has an account. With Supabase Auth set up the email holds a
    one-time code (answered at /password/reset with this step's id); otherwise a link."""
    from app.auth import email_code

    if email_code.configured():
        challenge = _local(local.forgot_with_code, body.email, firm_slug=body.firm, ip=current_client_ip() or None,
                           origin=request.headers.get("origin"))
        return {"sent": "If that address can sign in with a password, a code to reset it is on its way.",
                "method": "code", "challenge": challenge}
    local.forgot(body.email, firm_slug=body.firm, ip=current_client_ip() or None)
    return {"sent": "If that address can sign in with a password, a link to reset it is on its way.", "method": "link"}


@router.post("/password/reset", dependencies=[Depends(same_origin)])
def password_reset(body: ResetWithCode) -> dict:
    """Spend the emailed code on a new password; then sign in with it."""
    return _local(local.reset_with_code, body.challenge, body.code, body.password)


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


@router.delete("/members/{target}/mfa", dependencies=[Depends(step_up.required)])
def reset_member_mfa(target: str, member_id: str | None = Depends(resolve_member)) -> dict:
    with connect() as conn:
        return _local(local.reset_mfa, conn, member_id, target)
