"""OAuth for agents (plan 35 C5, owner decision R3): the token, introspection and revocation endpoints (``/api/oauth``)
and the discovery documents (``/.well-known/…``). Off unless FEATURE_AGENT_OAUTH is on; then they answer 404.

No session or key reaches these routes: a client authenticates with its own id and secret (RFC 6749 §2.3.1, HTTP Basic
or the form), and that is checked before anything else in the request is read.
"""
from __future__ import annotations

import base64
from urllib.parse import parse_qs, unquote_plus

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from app.agents import oauth, oauth_door
from app.config import settings

router = APIRouter(tags=["oauth"])
well_known = APIRouter(tags=["oauth"])
_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def _on() -> None:
    if not settings.feature_agent_oauth:
        raise HTTPException(status_code=404, detail="Not Found")


def _error(exc: oauth.OAuthError) -> JSONResponse:
    headers = dict(_NO_STORE)
    if exc.status == 401:
        headers["WWW-Authenticate"] = 'Basic realm="precentis-oauth"'
    return JSONResponse(exc.body(), status_code=exc.status, headers=headers)


async def _form(request: Request) -> dict[str, list[str]]:
    if not (request.headers.get("content-type") or "").lower().startswith("application/x-www-form-urlencoded"):
        raise oauth.OAuthError("invalid_request", "The body is application/x-www-form-urlencoded")
    body = await request.body()
    if len(body) > 32_000:
        raise oauth.OAuthError("invalid_request", "The request is too large")
    return parse_qs(body.decode("utf-8", "replace"), keep_blank_values=False)


def _client(request: Request, form: dict[str, list[str]], *, public_ok: bool = False) -> tuple[str, str]:
    """Authenticate the client: HTTP Basic (id and secret form-encoded, RFC 6749 §2.3.1) or client_id/client_secret in
    the form — not both."""
    header = request.headers.get("authorization") or ""
    in_form = form.pop("client_id", None), form.pop("client_secret", None)
    cid = secret = None
    if header.lower().startswith("basic "):
        if any(in_form):
            raise oauth.OAuthError("invalid_request", "Authenticate the client one way, not two")
        try:
            raw = base64.b64decode(header[6:].strip(), validate=True).decode()
            cid, _, secret = raw.partition(":")
            cid, secret = unquote_plus(cid), unquote_plus(secret)
        except Exception:  # noqa: BLE001
            raise oauth.OAuthError("invalid_client", "Client authentication failed", 401) from None
    elif any(in_form):
        if any(v is not None and len(v) != 1 for v in in_form):
            raise oauth.OAuthError("invalid_request", "client_id and client_secret are given once each")
        cid, secret = (v[0] if v else None for v in in_form)
    address = request.client.host if request.client else ""
    return oauth.authenticate(cid, secret, address, public_ok=public_ok)


@router.post("/token")
async def token(request: Request):
    from starlette.concurrency import run_in_threadpool

    _on()
    try:
        form = await _form(request)
        grant = (form.get("grant_type") or [None])[0]
        door = grant in (oauth_door.AUTH_CODE, oauth_door.REFRESH)
        client_id, firm_id = await run_in_threadpool(lambda: _client(request, form, public_ok=door))
        if door:
            answer = await run_in_threadpool(oauth_door.token, grant, form, client_id, firm_id)
        else:
            answer = await run_in_threadpool(oauth.exchange, form, client_id, firm_id)
    except oauth.OAuthError as exc:
        return _error(exc)
    return JSONResponse(answer, headers=_NO_STORE)


def _page(result: dict) -> HTMLResponse | RedirectResponse:
    if "page" in result:
        status, body, headers = result["page"]
        return HTMLResponse(body, status_code=status, headers=headers)
    response = RedirectResponse(result["redirect"], status_code=302, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    if result.get("cookie"):
        name, value = result["cookie"]
        response.set_cookie(name, value, max_age=int(oauth_door.REQUEST_TTL.total_seconds()), httponly=True, secure=settings.cookies_secure,
                            samesite="lax", path="/api")
    return response


@router.get("/authorize")
async def authorize(request: Request):
    """The desktop-client door's front (plan 35 F1, R5). Off unless FEATURE_AGENT_OAUTH_DESKTOP is on."""
    from starlette.concurrency import run_in_threadpool

    _on()
    items = request.query_params.multi_items()
    keys = [k for k, _ in items]
    if len(keys) != len(set(keys)):                 # RFC 6749 §3.1: a parameter is sent at most once
        return _page({"page": oauth_door._generic_error()})
    address = request.client.host if request.client else ""
    return _page(await run_in_threadpool(oauth_door.authorize, dict(items), address))


@router.post("/authorize/confirm")
async def authorize_confirm(request: Request):
    """The lawyer pressed Allow this sign-in (or Cancel) on the page the door showed after the IdP sign-in."""
    from starlette.concurrency import run_in_threadpool

    _on()
    try:
        form = await _form(request)
    except oauth.OAuthError:
        return _page({"page": oauth_door.page("This sign-in has expired", "<p>Start again from the application.</p>", 400)})
    flat = {k: v[0] for k, v in form.items() if len(v) == 1}
    return _page(await run_in_threadpool(oauth_door.confirm, flat, dict(request.cookies), oauth_door.firm_of_request))


@router.post("/introspect")
async def introspect(request: Request):
    from starlette.concurrency import run_in_threadpool

    _on()
    try:
        form = await _form(request)
        client_id, firm_id = await run_in_threadpool(_client, request, form)
        tokens = form.get("token") or []
        answer = await run_in_threadpool(oauth.introspect, tokens[0] if len(tokens) == 1 else None, client_id, firm_id)
    except oauth.OAuthError as exc:
        return _error(exc)
    return JSONResponse(answer, headers=_NO_STORE)


@router.post("/revoke")
async def revoke(request: Request):
    from starlette.concurrency import run_in_threadpool

    _on()
    try:
        form = await _form(request)
        client_id, firm_id = await run_in_threadpool(lambda: _client(request, form, public_ok=True))
        tokens = form.get("token") or []
        if len(tokens) != 1:
            raise oauth.OAuthError("invalid_request", "token is required")
        await run_in_threadpool(oauth.revoke, tokens[0], client_id, firm_id)
    except oauth.OAuthError as exc:
        return _error(exc)
    return JSONResponse({}, headers=_NO_STORE)


@well_known.get("/oauth-protected-resource")
def protected_resource() -> dict:
    _on()
    return oauth.resource_metadata(oauth.resources()[0])


@well_known.get("/oauth-protected-resource/api/mcp")
def protected_resource_mcp() -> dict:
    _on()
    return oauth.resource_metadata(oauth.resources()[1])


@well_known.get("/oauth-authorization-server")
def authorization_server() -> dict:
    _on()
    return oauth.server_metadata()
