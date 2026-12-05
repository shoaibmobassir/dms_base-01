"""The desktop-client door (plan 35 F1, owner decision R5; design docs/designs/agent-desktop-door.md, review record §R).

Desktop MCP clients speak authorization code + PKCE. This is a second way to mint the token token exchange already
issues; the firm's identity provider stays the sign-in server. Precentis never asks for a password, never creates an
account and never signs anyone in on this path:

1. ``/api/oauth/authorize`` checks the client and its exact redirect (an error page otherwise — never a redirect), keeps
   the request for ten minutes tied to this browser by a cookie, and sends the browser to the firm's IdP;
2. the IdP returns to the existing callback; a door login is completed lookup-only (an identity already linked), the
   browser cookie checked first, then every condition re-checked — no Allow grant: a page saying so, no code;
3. the lawyer confirms this sign-in on a page naming the client and where it sends them (§R S1);
4. a code (60 s, once, bound to client, redirect, PKCE challenge and lawyer) goes to the redirect;
5. the token endpoint redeems it for the usual 15-minute token plus a refresh token that rotates on every use; reusing
   an old one, withdrawing Allow, revoking the client, switching the agent off or deactivating the lawyer kills the
   whole chain (``agent_oauth_families``); the chain ends 12 hours after the sign-in at most.

Standards implemented from their public texts (no code copied): RFC 6749 §4.1/§5.2, RFC 7636, RFC 8252 (loopback
redirects; exact port by the owner's rule, a departure from §7.3), RFC 9207 (``iss``), RFC 9700 (refresh rotation,
reuse detection, open redirectors), RFC 8707 (resource), RFC 7009 (revocation).
"""
from __future__ import annotations

import base64
import hashlib
import html
import ipaddress
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit

from app.agents import AgentError
from app.agents.oauth import SCOPE, OAuthError, _canonical, _sha, base, resources
from app.audit import events as audit
from app.config import settings

REQUEST_TTL = timedelta(minutes=10)
CODE_TTL = timedelta(seconds=60)
MAX_PENDING = 50
COOKIE_PREFIX = "precentis_oauth_"
AUTH_CODE = "authorization_code"
REFRESH = "refresh_token"
_PAGE_CSP = "default-src 'none'; style-src 'unsafe-inline'; form-action {form}; frame-ancestors 'none'"


def enabled() -> bool:
    return bool(settings.feature_agent_oauth and settings.feature_agent_oauth_desktop)


# ── redirect addresses (I4) ───────────────────────────────────────────────────

def clean_redirect(uri: Any) -> str:
    """A redirect address a client may register: https, or http on a loopback address (``localhost`` only when the firm's
    server allows it, owner question O1). No custom schemes, no fragment, no user info. Returned in canonical form."""
    if not isinstance(uri, str) or not uri.strip() or len(uri) > 500:
        raise AgentError(422, "payload_invalid", "A redirect address is an absolute URL", field="redirect_uris")
    p = urlsplit(uri.strip())
    if p.fragment or p.username or p.password:
        raise AgentError(422, "payload_invalid", "A redirect address has no fragment and no user name or password", field="redirect_uris")
    scheme, host = p.scheme.lower(), (p.hostname or "").lower()
    if scheme == "https" and host:
        pass
    elif scheme == "http":
        loopback = False
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost" and settings.agent_oauth_allow_localhost
        if not loopback:
            raise AgentError(422, "payload_invalid", "Plain http is allowed only on a loopback address (127.0.0.1 or [::1])", field="redirect_uris")
    else:
        raise AgentError(422, "payload_invalid", "A redirect address uses https, or http on a loopback address; custom schemes are not allowed",
                         field="redirect_uris")
    netloc = (f"[{host}]" if ":" in host else host) + (f":{p.port}" if p.port else "")
    return urlunsplit((scheme, netloc, p.path or "/", p.query, ""))


def _matches(registered: list[str], given: str | None) -> bool:
    """Exact match of parsed parts (scheme, host, port, path, query) — the owner's rule; no prefix, no port freedom."""
    if not given:
        return False
    try:
        g = clean_redirect(given)
    except AgentError:
        return False
    return any(g == r for r in registered)


# ── pages ─────────────────────────────────────────────────────────────────────

def page(title: str, body: str, status: int = 200, *, send_to: str | None = None) -> tuple[int, str, dict[str, str]]:
    """A server-rendered page. ``send_to``: the registered return address the confirmation form ends at — browsers apply
    form-action to the redirect that follows a form, so its origin must be allowed too (found by the browser check)."""
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title><style>body{{font:15px/1.5 -apple-system,Segoe UI,sans-serif;max-width:34rem;margin:3rem auto;padding:0 1rem;color:#1d1d1f}}
h1{{font-size:1.3rem}}.box{{border:1px solid #ddd;border-radius:8px;padding:1rem;margin:1rem 0}}button{{font:inherit;padding:.5rem 1rem;border-radius:6px;
border:1px solid #6b1730;background:#6b1730;color:#fff;cursor:pointer}}button.secondary{{background:#fff;color:#1d1d1f;border-color:#bbb}}
small{{color:#666}}</style></head><body><h1>{html.escape(title)}</h1>{body}</body></html>"""
    form = "'self'"
    if send_to:
        t = urlsplit(send_to)
        form += f" {t.scheme}://{t.netloc}"
    return status, doc, {"Content-Security-Policy": _PAGE_CSP.format(form=form), "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
                         "Referrer-Policy": "no-referrer"}


def _generic_error() -> tuple[int, str, dict[str, str]]:
    return page("This sign-in cannot continue",
                "<p>The application that sent you here is not set up to sign in to this firm, or its return address is not one the "
                "firm registered. Nothing was shared.</p><p><small>Ask the firm's administrator to check the application's "
                "registration (Admin → AI agents → Sign-in clients).</small></p>", 400)


def _stop(reason: str) -> tuple[int, str, dict[str, str]]:
    return page("Sign-in stopped", f"<p>{html.escape(reason)}</p><p><small>No access was given to the application.</small></p>", 403)


def _redirect_with(uri: str, params: dict[str, str | None]) -> str:
    p = urlsplit(uri)
    query = "&".join(x for x in (p.query, urlencode({k: v for k, v in params.items() if v is not None})) if x)
    return urlunsplit((p.scheme, p.netloc, p.path, query, ""))


def cookie_name(request_hash: str) -> str:
    return COOKIE_PREFIX + request_hash[:12]


# ── the conditions every step re-checks (step 6, §R S5) ──────────────────────

def idp_app(conn, client_id: str, issuer: str) -> str | None:
    """The client's own app at the firm's IdP (owner decision F16). With several, the first by name; none: the door stops
    (no fallback to Precentis's own sign-in app)."""
    row = conn.execute("""SELECT idp_client_id FROM agent_oauth_idp_apps WHERE client_id = %s AND rtrim(issuer, '/') = rtrim(%s, '/')
                          ORDER BY idp_client_id LIMIT 1""", (client_id, issuer)).fetchone()
    return row["idp_client_id"] if row else None


def _client(conn, client_id: str) -> dict | None:
    return conn.execute("""SELECT c.*, a.name AS agent_name, a.status AS agent_status FROM agent_oauth_clients c
                             JOIN agents a ON a.agent_id = c.agent_id AND a.firm_id = c.firm_id
                            WHERE c.client_id = %s AND c.firm_id = current_firm_id()""", (client_id,)).fetchone()


def _refusal(conn, client: dict | None, member_id: str | None, firm_id: str) -> str | None:
    """Why the lawyer may not use this client now, in words they can act on; None when everything holds."""
    from app.auth import keys, oidc

    if not enabled():
        return "Signing in desktop applications is switched off on this server."
    if client is None or client["revoked_at"] is not None:
        return "This application's registration was withdrawn by the firm."
    if client["agent_status"] != "active":
        return f"The firm has switched off the agent behind this application ({client['agent_name']})."
    from app.db.connection import connect as _connect

    with _connect("auth") as aconn:
        firm = aconn.execute("SELECT status FROM firms WHERE firm_id = %s", (firm_id,)).fetchone()
    if not firm or firm["status"] != "active":
        return "This firm's account is suspended."
    cfg = oidc.config_for(firm_id)
    if cfg is None:
        return "The firm no longer signs in through an identity provider."
    if not idp_app(conn, client["client_id"], cfg.issuer):
        return ("This application has no app registered at the firm's identity provider, so it cannot sign you in. Ask the firm's "
                "administrator to add its app id (Admin → AI agents → Sign-in clients → Apps…).")
    if member_id is None:
        return None
    who = conn.execute("SELECT active, coalesce(is_service, false) AS is_service FROM members WHERE member_id = %s", (member_id,)).fetchone()
    if not who or not who["active"] or who["is_service"]:
        return "This account cannot use AI agents."
    if not keys._personal_keys_allowed(conn):
        return "The firm does not allow personal keys or agent sign-ins."
    with _connect("auth") as aconn:
        linked = aconn.execute("SELECT 1 FROM member_identities WHERE member_id = %s AND firm_id = %s AND rtrim(issuer, '/') = rtrim(%s, '/')",
                               (member_id, firm_id, str(cfg.issuer))).fetchone()
    if not linked:
        return "Your account is no longer linked to the firm's identity provider."
    if not conn.execute("SELECT 1 FROM agent_oauth_grants WHERE client_id = %s AND member_id = %s AND revoked_at IS NULL",
                        (client["client_id"], member_id)).fetchone():
        return (f"You have not allowed “{client['label']}” to act for you. Allow it under Settings → AI agents acting for you, "
                "then start the sign-in again from the application.")
    return None


# ── 1. authorize ──────────────────────────────────────────────────────────────

def authorize(params: dict[str, str], address: str) -> dict[str, Any]:
    """The answer to GET /api/oauth/authorize: {"redirect": url, "cookie": (name, value)} or {"page": (status, html, headers)}."""
    from app.auth import oidc, throttle
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    if not throttle.hit(f"oauth-authz:ip:{address}", limit=60, window_seconds=60):
        return {"page": page("Too many sign-in attempts", "<p>Wait a minute and try again.</p>", 429)}
    client_id, redirect = params.get("client_id"), params.get("redirect_uri")
    if not enabled() or not client_id or len(client_id) > 100:
        return {"page": _generic_error()}
    with connect("auth") as aconn:
        row = aconn.execute("SELECT client_id, firm_id, revoked_at, public, redirect_uris FROM agent_oauth_clients WHERE client_id = %s",
                            (client_id,)).fetchone()
    # Unknown, withdrawn, or a return address not registered exactly: one generic page, never a redirect (no open redirector).
    if row is None or row["revoked_at"] is not None or not _matches(list(row["redirect_uris"] or []), redirect):
        return {"page": _generic_error()}
    redirect = clean_redirect(redirect)
    state = params.get("state")
    iss = base()

    def back(error: str, description: str) -> dict[str, Any]:
        return {"redirect": _redirect_with(redirect, {"error": error, "error_description": description, "state": state, "iss": iss})}

    if not throttle.hit(f"oauth-authz:client:{client_id}", limit=120, window_seconds=60):
        return back("temporarily_unavailable", "Too many sign-in attempts for this application")
    if params.get("response_type") != "code":
        return back("unsupported_response_type", "Only response_type=code is supported")
    challenge, method = params.get("code_challenge") or "", params.get("code_challenge_method")
    if method != "S256" or not (43 <= len(challenge) <= 128) or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~" for c in challenge):
        return back("invalid_request", "PKCE with code_challenge_method=S256 is required")
    try:
        resource = _resource(params.get("resource"))
    except OAuthError as exc:
        return back(exc.error, exc.description)
    requested = set((params.get("scope") or "").split())
    if requested and not (requested & {SCOPE, "offline_access"}):
        return back("invalid_scope", f"The only scope is {SCOPE}")
    if state is not None and len(state) > 500:
        return back("invalid_request", "state is too long")
    request_key, binding = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    request_hash = _sha(request_key)
    with use_firm(row["firm_id"]):
        with connect() as conn:
            live = conn.execute("SELECT count(*) AS n FROM agent_oauth_authz_requests WHERE client_id = %s AND expires_at > now() AND used_at IS NULL",
                                (client_id,)).fetchone()["n"]
            if live >= MAX_PENDING:
                return back("temporarily_unavailable", "Too many sign-ins are waiting for this application")
            refusal = _refusal(conn, _client(conn, client_id), None, row["firm_id"])
            if refusal:
                return {"page": _stop(refusal)}
            conn.execute("""INSERT INTO agent_oauth_authz_requests (request_hash, client_id, redirect_uri, code_challenge, state, resource,
                                                                  binding_hash, expires_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                         (request_hash, client_id, redirect, challenge, state, resource, _sha(binding), datetime.now(UTC) + REQUEST_TTL))
            conn.commit()
        try:
            with connect() as conn:
                app = idp_app(conn, client_id, oidc.config_for(row["firm_id"]).issuer)
            to_idp = oidc.begin_login(None, firm_id=row["firm_id"], oauth_request=request_hash, idp_client_id=app)
        except oidc.OIDCError:
            return {"page": _stop("The firm's identity provider could not be reached.")}
    return {"redirect": to_idp, "cookie": (cookie_name(request_hash), binding)}


def _resource(value: str | None) -> str:
    """The protected resource the token is for (RFC 8707): this server's MCP endpoint unless the client names the server."""
    if not value:
        return _canonical(resources()[1])
    target = _canonical(value)
    if target not in {_canonical(r) for r in resources()}:
        raise OAuthError("invalid_target", f"{value} is not this server")
    return target


# ── 2–3. back from the IdP: check, then ask the lawyer to confirm ────────────

def _pending(conn, request_hash: str) -> dict | None:
    return conn.execute("""SELECT * FROM agent_oauth_authz_requests WHERE request_hash = %s AND firm_id = current_firm_id()
                             AND expires_at > now() AND used_at IS NULL""", (request_hash,)).fetchone()


def callback(code: str | None, state: str | None, door: dict, cookies: dict[str, str]) -> dict[str, Any]:
    """The IdP came back for a door login. Returns {"page": …} or {"redirect": …}."""
    from app.auth import oidc
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    request_hash, firm_id = door["oauth_request"], door["firm_id"]
    with use_firm(firm_id):
        with connect() as conn:
            pending = _pending(conn, request_hash)
            # The browser that started the sign-in, checked before anything is spent (§R S9).
            given = cookies.get(cookie_name(request_hash)) or ""
            if pending is None or not secrets.compare_digest(_sha(given), pending["binding_hash"]):
                return {"page": page("Sign-in could not be matched to this browser",
                                     "<p>Start the sign-in again from the application, in the same browser.</p>", 400)}
            if not code or not state:
                return {"page": _stop("The identity provider did not complete the sign-in.")}
        try:
            member_id, _row, _iss = oidc.complete_door_login(code, state)
        except oidc.OIDCError as exc:
            audit.record("agent.oauth.door_refused", member_id=None, detail={"client_id": pending["client_id"], "reason": str(exc)[:200]})
            return {"page": _stop("Your sign-in at the firm's identity provider could not be used here. Sign in to Precentis in the browser "
                                  "once, then try again.")}
        with connect() as conn:
            client = _client(conn, pending["client_id"])
            refusal = _refusal(conn, client, member_id, firm_id)
            if refusal:
                conn.execute("UPDATE agent_oauth_authz_requests SET used_at = now() WHERE request_hash = %s", (request_hash,))
                conn.commit()
                audit.record("agent.oauth.door_refused", member_id=member_id, detail={"client_id": pending["client_id"], "reason": refusal[:200]})
                return {"page": _stop(refusal)}
            confirm = secrets.token_urlsafe(32)
            # The app's clock, not the database's: the chain's end is computed from it and checked against this clock.
            conn.execute("""UPDATE agent_oauth_authz_requests SET member_id = %s, confirm_hash = %s, signed_in_at = %s
                             WHERE request_hash = %s AND used_at IS NULL""",
                         (member_id, _sha(confirm), datetime.now(UTC), request_hash))
            conn.commit()
            name = conn.execute("SELECT name FROM members WHERE member_id = %s", (member_id,)).fetchone()["name"]
    target = urlsplit(pending["redirect_uri"])
    where = f"{target.hostname}{':' + str(target.port) if target.port else ''}"
    body = (f"<p>Signed in as <strong>{html.escape(name)}</strong>.</p>"
            f"<div class='box'><p><strong>{html.escape(client['label'])}</strong> wants to act for you as the AI agent "
            f"<strong>{html.escape(client['agent_name'])}</strong>.</p><p>It will be sent to <strong>{html.escape(where)}</strong>. It can read what "
            f"you may read and propose changes for a person to approve; it can never do more than you. Access lasts up to "
            f"{settings.agent_refresh_hours} hours, or until you stop it.</p></div>"
            f"<form method='post' action='/api/oauth/authorize/confirm'>"
            f"<input type='hidden' name='request' value='{html.escape(request_hash)}'>"
            f"<input type='hidden' name='confirm' value='{html.escape(confirm)}'>"
            f"<button type='submit' name='decision' value='allow'>Allow this sign-in</button> "
            f"<button type='submit' name='decision' value='deny' class='secondary'>Cancel</button></form>"
            f"<p><small>If you did not start this from {html.escape(client['label'])}, press Cancel.</small></p>")
    return {"page": page("Allow this sign-in?", body, send_to=pending["redirect_uri"])}


# ── 4. the lawyer confirms: a code goes back to the application ──────────────

def confirm(form: dict[str, str], cookies: dict[str, str], firm_lookup) -> dict[str, Any]:
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    request_hash, token, decision = form.get("request") or "", form.get("confirm") or "", form.get("decision")
    firm_id = firm_lookup(request_hash)
    if not firm_id:
        return {"page": page("This sign-in has expired", "<p>Start again from the application.</p>", 400)}
    with use_firm(firm_id), connect() as conn:
        pending = conn.execute("""SELECT * FROM agent_oauth_authz_requests WHERE request_hash = %s AND firm_id = current_firm_id()
                                    AND expires_at > now() AND used_at IS NULL AND confirm_hash IS NOT NULL FOR UPDATE""",
                               (request_hash,)).fetchone()
        given = cookies.get(cookie_name(request_hash)) or ""
        if pending is None or not secrets.compare_digest(_sha(given), pending["binding_hash"]) \
                or not secrets.compare_digest(_sha(token), pending["confirm_hash"]):
            conn.rollback()
            return {"page": page("This sign-in has expired", "<p>Start again from the application.</p>", 400)}
        conn.execute("UPDATE agent_oauth_authz_requests SET used_at = now() WHERE request_hash = %s", (request_hash,))
        iss = base()
        if decision != "allow":
            conn.commit()
            audit.record("agent.oauth.door_cancelled", member_id=pending["member_id"], detail={"client_id": pending["client_id"]})
            return {"redirect": _redirect_with(pending["redirect_uri"], {"error": "access_denied", "state": pending["state"], "iss": iss})}
        client = _client(conn, pending["client_id"])
        refusal = _refusal(conn, client, pending["member_id"], firm_id)
        if refusal:
            conn.commit()
            return {"page": _stop(refusal)}
        family = "fam_" + secrets.token_hex(12)
        code = secrets.token_urlsafe(32)
        signed_in = pending["signed_in_at"] or datetime.now(UTC)
        conn.execute("""INSERT INTO agent_oauth_families (family_id, client_id, member_id, resource, expires_at)
                        VALUES (%s, %s, %s, %s, %s)""",
                     (family, pending["client_id"], pending["member_id"], pending["resource"], signed_in + timedelta(hours=settings.agent_refresh_hours)))
        conn.execute("""INSERT INTO agent_oauth_codes (code_hash, client_id, member_id, redirect_uri, code_challenge, resource, family_id, expires_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                     (_sha(code), pending["client_id"], pending["member_id"], pending["redirect_uri"], pending["code_challenge"],
                      pending["resource"], family, datetime.now(UTC) + CODE_TTL))
        conn.commit()
        audit.record("agent.oauth.door_signed_in", member_id=pending["member_id"], object_type="agent", object_id=client["agent_id"],
                     detail={"client_id": pending["client_id"], "family_id": family, "redirect_host": urlsplit(pending["redirect_uri"]).hostname})
    return {"redirect": _redirect_with(pending["redirect_uri"], {"code": code, "state": pending["state"], "iss": iss})}


def firm_of_request(request_hash: str) -> str | None:
    """The firm a pending request belongs to, read before the firm is known (the sign-in login: a hash lookup only)."""
    from app.db.connection import connect

    if not request_hash or len(request_hash) != 64:
        return None
    with connect("auth") as conn:
        row = conn.execute("SELECT firm_id FROM agent_oauth_authz_requests WHERE request_hash = %s AND expires_at > now() AND used_at IS NULL",
                           (request_hash,)).fetchone()
    return row["firm_id"] if row else None


# ── 5. the token endpoint: code and refresh grants ────────────────────────────

def kill_family(conn, family_id: str, reason: str) -> int:
    """Revoke a chain and every live access token it issued, in the caller's transaction (the family row is locked)."""
    conn.execute("SELECT family_id FROM agent_oauth_families WHERE family_id = %s FOR UPDATE", (family_id,))
    conn.execute("UPDATE agent_oauth_families SET revoked_at = coalesce(revoked_at, now()), revoked_reason = coalesce(revoked_reason, %s) WHERE family_id = %s",
                 (reason, family_id))
    return conn.execute("UPDATE api_keys SET revoked_at = now() WHERE oauth_family = %s AND revoked_at IS NULL", (family_id,)).rowcount


def kill_families(conn, reason: str, *, member_id: str | None = None, client_id: str | None = None, agent_id: str | None = None) -> int:
    """Every live chain for a lawyer, a client, an agent's clients, or a lawyer's use of one client (the kill switches, I7)."""
    where, args = ["revoked_at IS NULL"], []
    if member_id:
        where.append("member_id = %s")
        args.append(member_id)
    if client_id:
        where.append("client_id = %s")
        args.append(client_id)
    if agent_id:
        where.append("client_id IN (SELECT client_id FROM agent_oauth_clients WHERE agent_id = %s)")
        args.append(agent_id)
    if len(where) == 1:
        raise ValueError("say whose chains")
    rows = conn.execute(f"SELECT family_id FROM agent_oauth_families WHERE {' AND '.join(where)}", args).fetchall()
    for r in rows:
        kill_family(conn, r["family_id"], reason)
    return len(rows)


def kill_families_for_member(member_id: str, reason: str) -> int:
    """For paths outside the agent code (deactivation, lost device, password change): the member's firm, its own login."""
    from app.auth.deps import firm_of
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    firm = firm_of(member_id)
    if not firm:
        return 0
    try:
        with use_firm(firm), connect() as conn:
            n = kill_families(conn, reason, member_id=member_id)
            conn.commit()
            return n
    except Exception:  # noqa: BLE001 — a database without the door's tables (older migration) has no chains to kill
        return 0


def _pkce_ok(verifier: str | None, challenge: str) -> bool:
    if not verifier or not (43 <= len(verifier) <= 128):
        return False
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return secrets.compare_digest(digest, challenge)


def _issue(conn, client: dict, member_id: str, family_id: str) -> dict[str, Any]:
    from app.auth import keys

    minutes = max(5, min(60, settings.agent_token_minutes))
    expires = datetime.now(UTC) + timedelta(minutes=minutes)
    made = keys._insert(conn, member_id=member_id, label=f"{client['agent_name']} (OAuth)"[:100], kind="oauth", scopes=["agent"],
                        expires_at=expires, created_by=member_id, agent_id=client["agent_id"], oauth_client_id=client["client_id"])
    conn.execute("UPDATE api_keys SET oauth_family = %s WHERE key_id = %s", (family_id, made["key_id"]))
    refresh = "prr_" + secrets.token_urlsafe(40)
    conn.execute("INSERT INTO agent_oauth_refresh (token_hash, family_id, client_id) VALUES (%s, %s, %s)", (_sha(refresh), family_id, client["client_id"]))
    return {"access_token": made["secret"], "token_type": "Bearer", "expires_in": minutes * 60, "refresh_token": refresh, "scope": SCOPE,
            "key_id": made["key_id"]}


def _locked_family(conn, family_id: str) -> dict:
    fam = conn.execute("SELECT * FROM agent_oauth_families WHERE family_id = %s AND firm_id = current_firm_id() FOR UPDATE", (family_id,)).fetchone()
    if fam is None or fam["revoked_at"] is not None or fam["expires_at"] <= datetime.now(UTC):
        raise OAuthError("invalid_grant", "This sign-in has ended; sign in again")
    return fam


def token(grant: str, form: dict[str, list[str]], client_id: str, firm_id: str) -> dict[str, Any]:
    """The authorization_code and refresh_token grants for an authenticated client."""
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    def one(name: str) -> str | None:
        v = form.get(name) or []
        if len(v) > 1:
            raise OAuthError("invalid_request", f"{name} is given more than once")
        return v[0] if v else None

    if not enabled():
        raise OAuthError("unsupported_grant_type", "This server does not sign in desktop applications")
    scope = one("scope")
    if scope and not (set(scope.split()) & {SCOPE, "offline_access"}):
        raise OAuthError("invalid_scope", f"The only scope is {SCOPE}")
    with use_firm(firm_id), connect() as conn:
        client = _client(conn, client_id)
        if grant == AUTH_CODE:
            code = one("code") or ""
            row = conn.execute("""UPDATE agent_oauth_codes SET used_at = now()
                                   WHERE code_hash = %s AND firm_id = current_firm_id() AND used_at IS NULL AND expires_at > now()
                               RETURNING *""", (_sha(code),)).fetchone()
            if row is None:
                replay = conn.execute("SELECT family_id FROM agent_oauth_codes WHERE code_hash = %s AND firm_id = current_firm_id() AND used_at IS NOT NULL",
                                      (_sha(code),)).fetchone()
                if replay:     # a used code shown again: everything it issued dies (RFC 6749 §4.1.2)
                    kill_family(conn, replay["family_id"], "code_replayed")
                    conn.commit()
                    audit.record("agent.oauth.code_replayed", member_id=None, detail={"client_id": client_id, "family_id": replay["family_id"]})
                raise OAuthError("invalid_grant", "The code is unknown, expired or already used")
            if row["client_id"] != client_id or one("redirect_uri") != row["redirect_uri"] and clean_or_none(one("redirect_uri")) != row["redirect_uri"]:
                conn.commit()
                raise OAuthError("invalid_grant", "The code was issued to another client or return address")
            if not _pkce_ok(one("code_verifier"), row["code_challenge"]):
                conn.commit()
                raise OAuthError("invalid_grant", "The code verifier does not match")
            if one("resource") and _resource(one("resource")) != row["resource"]:
                conn.commit()
                raise OAuthError("invalid_target", "The resource differs from the one signed in for")
            fam = _locked_family(conn, row["family_id"])
            member_id = row["member_id"]
        elif grant == REFRESH:
            presented = one("refresh_token") or ""
            r = conn.execute("SELECT * FROM agent_oauth_refresh WHERE token_hash = %s AND firm_id = current_firm_id()", (_sha(presented),)).fetchone()
            if r is None or r["client_id"] != client_id:
                raise OAuthError("invalid_grant", "The refresh token is unknown")
            fam = _locked_family(conn, r["family_id"])
            if r["used_at"] is not None and r["grace_until"] and r["grace_until"] > datetime.now(UTC) and r["successor_enc"]:
                # The same client re-presenting a token it rotated moments ago (two windows, a lost response): it gets the
                # successor already issued, nothing new is minted (owner decision F17). Kill switches still apply: the family
                # was locked and checked above, and the conditions are re-checked here.
                refusal = _refusal(conn, client, fam["member_id"], firm_id)
                if refusal:
                    kill_family(conn, fam["family_id"], "conditions_changed")
                    conn.commit()
                    raise OAuthError("invalid_grant", refusal)
                from app.auth.key_vault import unseal

                successor = json.loads(unseal(r["successor_enc"]))
                conn.commit()
                audit.record("agent.oauth.refresh_replayed", member_id=fam["member_id"], object_type="agent", object_id=client["agent_id"],
                             detail={"client_id": client_id, "family_id": fam["family_id"], "within_seconds": settings.agent_refresh_grace_seconds})
                return successor
            if r["used_at"] is not None:   # an old refresh token shown again after the grace: the whole chain dies (R5, F17)
                kill_family(conn, fam["family_id"], "refresh_reused")
                conn.commit()
                audit.record("agent.oauth.refresh_reused", member_id=fam["member_id"], detail={"client_id": client_id, "family_id": fam["family_id"]})
                raise OAuthError("invalid_grant", "This refresh token was already used; sign in again")
            if one("resource") and _resource(one("resource")) != fam["resource"]:
                raise OAuthError("invalid_target", "The resource differs from the one signed in for")
            conn.execute("UPDATE agent_oauth_refresh SET used_at = now() WHERE token_hash = %s", (_sha(presented),))
            member_id = fam["member_id"]
        else:
            raise OAuthError("unsupported_grant_type", "Unsupported grant type")
        refusal = _refusal(conn, client, member_id, firm_id)
        if refusal:
            kill_family(conn, fam["family_id"], "conditions_changed")
            conn.commit()
            raise OAuthError("invalid_grant", refusal)
        issued = _issue(conn, client, member_id, fam["family_id"])
        if grant == REFRESH and settings.agent_refresh_grace_seconds > 0:
            from app.auth.key_vault import seal

            answer = {k: v for k, v in issued.items() if k != "key_id"}
            # The grace window is checked against the app's clock (above), so it starts from that clock too.
            conn.execute("UPDATE agent_oauth_refresh SET successor_enc = %s, grace_until = %s WHERE token_hash = %s",
                         (seal(json.dumps(answer)), datetime.now(UTC) + timedelta(seconds=settings.agent_refresh_grace_seconds),
                          _sha(presented)))
        conn.commit()
        audit.record("agent.token.issue", member_id=member_id, object_type="agent", object_id=client["agent_id"],
                     detail={"sub": member_id, "act": {"sub": client["agent_id"]}, "client_id": client_id, "key_id": issued.pop("key_id"),
                             "grant": grant, "family_id": fam["family_id"]})
    return issued


def clean_or_none(uri: str | None) -> str | None:
    try:
        return clean_redirect(uri) if uri else None
    except AgentError:
        return None


def revoke_refresh(conn, presented: str, client_id: str) -> bool:
    """RFC 7009 for a refresh token: its chain and live access tokens die. True when it was one of this client's."""
    r = conn.execute("SELECT family_id, client_id FROM agent_oauth_refresh WHERE token_hash = %s AND firm_id = current_firm_id()",
                     (_sha(presented),)).fetchone()
    if r is None or r["client_id"] != client_id:
        return False
    kill_family(conn, r["family_id"], "revoked_by_client")
    return True


def metadata_additions() -> dict[str, Any]:
    if not enabled():
        return {}
    return {"authorization_endpoint": base() + "/api/oauth/authorize", "response_types_supported": ["code"],
            "grant_types_supported": ["urn:ietf:params:oauth:grant-type:token-exchange", AUTH_CODE, REFRESH],
            "code_challenge_methods_supported": ["S256"], "authorization_response_iss_parameter_supported": True,
            "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post", "none"],
            "revocation_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post", "none"]}



# ── a person's own live sign-ins (Settings → AI tools signed in as you) ──────

def my_sign_ins(conn, me: str | None) -> list[dict[str, Any]]:
    if not me:
        return []
    rows = conn.execute("""SELECT f.family_id, f.created_at, f.expires_at, c.label, c.client_id, a.name AS agent_name,
                                  (SELECT max(k.last_used_at) FROM api_keys k WHERE k.oauth_family = f.family_id) AS last_used_at
                             FROM agent_oauth_families f JOIN agent_oauth_clients c USING (client_id)
                             JOIN agents a ON a.agent_id = c.agent_id AND a.firm_id = c.firm_id
                            WHERE f.member_id = %s AND f.revoked_at IS NULL AND f.expires_at > now() AND f.firm_id = current_firm_id()
                            ORDER BY f.created_at DESC""", (me,)).fetchall()
    return [dict(r) for r in rows]


def end_sign_in(conn, me: str | None, family_id: str) -> dict[str, Any]:
    """The person ends one of their own desktop sign-ins: its refresh chain and live tokens stop at once."""
    row = conn.execute("SELECT member_id FROM agent_oauth_families WHERE family_id = %s AND firm_id = current_firm_id()", (family_id,)).fetchone()
    if row is None or row["member_id"] != me:
        raise AgentError(404, "not_found", "No such sign-in")
    kill_family(conn, family_id, "ended_by_person")
    conn.commit()
    audit.record("agent.oauth.sign_in_ended", member_id=me, detail={"family_id": family_id})
    return {"family_id": family_id, "ended": True}
