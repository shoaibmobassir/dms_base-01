"""Precentis as an OAuth resource server for agents (plan 35 C5, owner decision R3; design docs/designs/agent-standards.md
§C5 and the review record §R).

Browser sign-in stays with the firm's identity provider. An agent's client, registered in advance by the firm (no
self-registration), exchanges a lawyer's ID token from that provider for a short-lived Precentis token whose subject is
the lawyer and whose actor is the agent — OAuth 2.0 Token Exchange, RFC 8693. The token is an agent key with an end
(``api_keys.kind = 'oauth'``), so every check an agent key gets applies to it unchanged. Headless agents keep keys made
by Connect.

Nothing happens without the lawyer: an exchange needs the lawyer's own grant to that client (``agent_oauth_grants``),
which only the lawyer gives and can withdraw. The subject token must come from the firm's provider, for an IdP app
registered to *this* client, be under five minutes old and never redeemed before.

Standards, implemented from their public texts (no code copied): RFC 6749 §5 (token responses and errors), RFC 8693
(token exchange), RFC 8707 (resource indicators), RFC 7662 (introspection), RFC 7009 (revocation), RFC 8414
(authorisation server metadata), RFC 9728 (protected resource metadata), and the MCP 2025-11-25 authorization rules.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from app import access
from app.agents import AgentError
from app.audit import events as audit
from app.config import settings

log = logging.getLogger(__name__)

SCOPE = "agent"
EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS_TOKEN = "urn:ietf:params:oauth:token-type:access_token"
SUBJECT_TYPES = ("urn:ietf:params:oauth:token-type:id_token", "urn:ietf:params:oauth:token-type:jwt")
MAX_SUBJECT_AGE = 300            # seconds: a subject token older than this is refused (§R S3)
CLOCK_SKEW = 60
ALGORITHMS = {"RS256": "RSA", "RS384": "RSA", "RS512": "RSA", "PS256": "RSA", "PS384": "RSA", "PS512": "RSA",
              "ES256": "EC", "ES384": "EC", "ES512": "EC"}
REFRESH_EVERY = 60.0             # seconds between forced fetches of an issuer's keys (§R S4)
_forced: dict[str, float] = {}


class OAuthError(Exception):
    """An RFC 6749 §5.2 error: ``error`` code, a description, and the HTTP status."""

    def __init__(self, error: str, description: str, status: int = 400):
        super().__init__(description)
        self.error, self.description, self.status = error, description, status

    def body(self) -> dict[str, str]:
        return {"error": self.error, "error_description": self.description}


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# ── where a client finds out how to get a token (RFC 9728, RFC 8414) ─────────

def base() -> str:
    return settings.public_base_url.rstrip("/")


def resources() -> tuple[str, str]:
    """This server's resource identifiers: the server itself (the agent routes) and the MCP endpoint."""
    return base(), base() + "/api/mcp"


def challenged(path: str) -> bool:
    """A 401 on these paths names the protected-resource metadata, when the token service is switched on."""
    return settings.feature_agent_oauth and (path in ("/api/mcp", "/api/agent") or path.startswith(("/api/mcp/", "/api/agent/")))


def metadata_url(path: str) -> str:
    """RFC 9728 §3.1: the well-known URI with the resource's path inserted. The MCP endpoint is its own resource; the
    agent routes are the server's root resource (§R D8)."""
    return base() + ("/.well-known/oauth-protected-resource/api/mcp" if path.startswith("/api/mcp") else "/.well-known/oauth-protected-resource")


def challenge(path: str = "/api/mcp") -> str:
    return f'Bearer resource_metadata="{metadata_url(path)}", scope="{SCOPE}"'


def resource_metadata(resource: str) -> dict[str, Any]:
    return {"resource": resource, "authorization_servers": [base()], "scopes_supported": [SCOPE], "bearer_methods_supported": ["header"],
            "resource_name": "Precentis agent protocol" if resource == base() else "Precentis MCP endpoint",
            "resource_documentation": base() + "/api/agent/problems"}


def server_metadata() -> dict[str, Any]:
    from app.agents import oauth_door

    methods = ["client_secret_basic", "client_secret_post"]
    out = {"issuer": base(), "token_endpoint": base() + "/api/oauth/token", "introspection_endpoint": base() + "/api/oauth/introspect",
            "revocation_endpoint": base() + "/api/oauth/revoke", "grant_types_supported": [EXCHANGE], "response_types_supported": [],
            "token_endpoint_auth_methods_supported": methods, "introspection_endpoint_auth_methods_supported": methods,
            "revocation_endpoint_auth_methods_supported": methods, "scopes_supported": [SCOPE]}
    return {**out, **oauth_door.metadata_additions()}       # the desktop-client door, only when it is switched on (F1)


# ── the firm's side: clients, their IdP apps, and each lawyer's grant ────────

def _client_row(conn, client_id: str) -> dict | None:
    return conn.execute("""SELECT c.*, a.name AS agent_name, a.status AS agent_status FROM agent_oauth_clients c
                             JOIN agents a ON a.agent_id = c.agent_id AND a.firm_id = c.firm_id
                            WHERE c.client_id = %s AND c.firm_id = current_firm_id()""", (client_id,)).fetchone()


def _apps(conn, client_id: str) -> list[str]:
    return [r["idp_client_id"] for r in conn.execute(
        "SELECT idp_client_id FROM agent_oauth_idp_apps WHERE client_id = %s ORDER BY idp_client_id", (client_id,)).fetchall()]


def _view(conn, row: dict, *, me: str | None = None, manager: bool = False) -> dict[str, Any]:
    out = {"client_id": row["client_id"], "agent_id": row["agent_id"], "agent_name": row["agent_name"], "label": row["label"],
           "created_at": row["created_at"], "revoked_at": row["revoked_at"], "public": bool(row.get("public")),
           "redirect_uris": list(row.get("redirect_uris") or [])}
    if manager:
        out["idp_client_ids"] = _apps(conn, row["client_id"])
        out["grants"] = conn.execute("SELECT count(*) AS n FROM agent_oauth_grants WHERE client_id = %s AND revoked_at IS NULL",
                                     (row["client_id"],)).fetchone()["n"]
    if me:
        g = conn.execute("SELECT granted_at FROM agent_oauth_grants WHERE client_id = %s AND member_id = %s AND revoked_at IS NULL",
                         (row["client_id"], me)).fetchone()
        out["granted_by_me"] = bool(g)
    return out


def _manager(conn, actor: str | None) -> None:
    if actor is None or not access.has_permission(conn, actor, "agents.manage"):
        raise AgentError(403, "not_allowed", "Registering an agent's OAuth client needs the 'Manage agents' permission")


def create_client(conn, actor: str | None, agent_id: str, label: str | None, *, public: bool = False,
                  redirect_uris: Any = None) -> dict[str, Any]:
    """Register an OAuth client for an agent. The secret is in the reply once and never again. A **public** client (a
    desktop app that cannot keep a secret) has none, may only use the desktop-client door (authorization code + PKCE and
    refresh), never token exchange, and stays public for its life (§R S8)."""
    _manager(conn, actor)
    if not settings.feature_agent_oauth:
        raise AgentError(409, "not_allowed", "The token service is off on this server (FEATURE_AGENT_OAUTH)")
    agent = conn.execute("SELECT agent_id, name, status FROM agents WHERE agent_id = %s AND firm_id = current_firm_id()", (agent_id,)).fetchone()
    if agent is None or agent["status"] == "retired":
        raise AgentError(404, "agent_not_found", "No such agent")
    from app.agents import oauth_door

    client_id = "agc_" + secrets.token_hex(10)
    secret = None if public else "acs_" + secrets.token_urlsafe(32)
    clean = " ".join(str(label or f"{agent['name']} client").split())[:120]
    uris = _clean_redirects(redirect_uris) if redirect_uris is not None else []
    if public and not oauth_door.enabled():
        raise AgentError(409, "not_allowed", "A public client signs in through the desktop-client door, which is off on this server")
    conn.execute("""INSERT INTO agent_oauth_clients (client_id, agent_id, secret_hash, label, created_by, public, redirect_uris)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                 (client_id, agent_id, _sha(secret) if secret else None, clean, actor, bool(public), uris))
    conn.commit()
    audit.record("agent.oauth_client.create", member_id=actor, object_type="agent", object_id=agent_id,
                 detail={"client_id": client_id, "label": clean, "public": bool(public), "redirect_uris": uris})
    out = _view(conn, _client_row(conn, client_id), manager=True)
    return {**out, "client_secret": secret} if secret else out


def _clean_redirects(value: Any) -> list[str]:
    from app.agents import oauth_door

    if not isinstance(value, list) or len(value) > 10:
        raise AgentError(422, "payload_invalid", "redirect_uris is a list of up to 10 addresses", field="redirect_uris")
    return sorted({oauth_door.clean_redirect(u) for u in value})


def set_redirects(conn, actor: str | None, client_id: str, uris: Any) -> dict[str, Any]:
    """The exact return addresses a client may use at the desktop-client door (R5: exact match, loopback allowed, no custom
    schemes). Registered by the firm, never by the client."""
    _manager(conn, actor)
    row = _client_row(conn, client_id)
    if row is None or row["revoked_at"] is not None:
        raise AgentError(404, "not_found", "No such client")
    clean = _clean_redirects(uris)
    conn.execute("UPDATE agent_oauth_clients SET redirect_uris = %s WHERE client_id = %s", (clean, client_id))
    conn.commit()
    audit.record("agent.oauth_client.redirects", member_id=actor, object_type="agent", object_id=row["agent_id"],
                 detail={"client_id": client_id, "redirect_uris": clean})
    return _view(conn, _client_row(conn, client_id), manager=True)


def list_clients(conn, actor: str | None, agent_id: str) -> list[dict[str, Any]]:
    """Managers see every client of the agent; anyone else sees the live ones, and whether they granted each."""
    manager = actor is not None and access.has_permission(conn, actor, "agents.manage")
    rows = conn.execute("""SELECT c.*, a.name AS agent_name, a.status AS agent_status FROM agent_oauth_clients c
                             JOIN agents a ON a.agent_id = c.agent_id AND a.firm_id = c.firm_id
                            WHERE c.agent_id = %s AND c.firm_id = current_firm_id() ORDER BY c.created_at""", (agent_id,)).fetchall()
    return [_view(conn, r, me=actor, manager=manager) for r in rows if manager or (r["revoked_at"] is None and r["agent_status"] == "active")]


def set_idp_apps(conn, actor: str | None, client_id: str, ids: Any) -> dict[str, Any]:
    """Which apps at the firm's identity provider this client presents tokens from. Sign-in configuration, so it needs
    'Manage sign-in'. An app belongs to one client, across every firm on this server; the firm's own Precentis sign-in
    app is never one."""
    from app.auth import oidc
    from app.db.firm_context import get_firm as current_firm

    if actor is None or not access.has_permission(conn, actor, "auth.manage"):
        raise AgentError(403, "not_allowed", "Which identity-provider apps a client may use is sign-in configuration: it needs 'Manage sign-in'")
    row = _client_row(conn, client_id)
    if row is None or row["revoked_at"] is not None:
        raise AgentError(404, "not_found", "No such client")
    if not isinstance(ids, list) or not all(isinstance(i, str) and 1 <= len(i.strip()) <= 200 for i in ids) or len(ids) > 10:
        raise AgentError(422, "payload_invalid", "idp_client_ids is a list of up to 10 app ids", field="idp_client_ids")
    cfg = oidc.config_for(current_firm())
    if cfg is None:
        raise AgentError(409, "not_allowed", "The firm has no identity provider set up (Admin → Sign-in)")
    clean = sorted({i.strip() for i in ids})
    if cfg.client_id in clean:
        raise AgentError(422, "payload_invalid", "That is Precentis's own sign-in app; a client cannot use it", field="idp_client_ids")
    import psycopg

    before = sorted(r["idp_client_id"] for r in conn.execute("SELECT idp_client_id FROM agent_oauth_idp_apps WHERE client_id = %s",
                                                                 (client_id,)).fetchall())
    ended = 0
    try:
        conn.execute("DELETE FROM agent_oauth_idp_apps WHERE client_id = %s", (client_id,))
        for i in clean:
            conn.execute("INSERT INTO agent_oauth_idp_apps (issuer, idp_client_id, client_id, created_by) VALUES (%s, %s, %s, %s)",
                         (cfg.issuer.rstrip("/"), i, client_id, actor))
        if clean != before:
            # The app the lawyer signed in through is what the firm's conditional access was attached to: a change to the
            # list ends the client's live desktop sign-ins and their access tokens at once (owner, 29 Oct; F16).
            from app.agents import oauth_door

            ended = oauth_door.kill_families(conn, "idp_apps_changed", client_id=client_id)
        conn.commit()
    except psycopg.errors.UniqueViolation:
        conn.rollback()
        raise AgentError(409, "name_taken", "One of those apps is already registered to another client") from None
    audit.record("agent.oauth_client.idp_apps", member_id=actor, object_type="agent", object_id=row["agent_id"],
                 detail={"client_id": client_id, "idp_client_ids": clean, "issuer": cfg.issuer, "sign_ins_ended": ended})
    return _view(conn, _client_row(conn, client_id), manager=True)


def revoke_client(conn, actor: str | None, client_id: str) -> dict[str, Any]:
    _manager(conn, actor)
    row = _client_row(conn, client_id)
    if row is None:
        raise AgentError(404, "not_found", "No such client")
    n = _revoke_client_rows(conn, actor, client_id)
    conn.commit()
    audit.record("agent.oauth_client.revoke", member_id=actor, object_type="agent", object_id=row["agent_id"], detail={"client_id": client_id, "tokens_revoked": n})
    return _view(conn, _client_row(conn, client_id), manager=True)


def _revoke_client_rows(conn, actor: str | None, client_id: str) -> int:
    """Revoke a client and its tokens, and free its IdP apps so a replacement client can be registered for them."""
    conn.execute("UPDATE agent_oauth_clients SET revoked_at = now(), revoked_by = %s WHERE client_id = %s AND revoked_at IS NULL", (actor, client_id))
    conn.execute("DELETE FROM agent_oauth_idp_apps WHERE client_id = %s", (client_id,))
    from app.agents import oauth_door

    oauth_door.kill_families(conn, "client_revoked", client_id=client_id)
    from app.agents import oauth_door

    oauth_door.kill_families(conn, "client_revoked", client_id=client_id)
    return conn.execute("UPDATE api_keys SET revoked_at = now(), revoked_by = %s WHERE oauth_client_id = %s AND revoked_at IS NULL",
                        (actor, client_id)).rowcount


def revoke_clients_of(conn, actor: str | None, agent_id: str) -> int:
    """An agent retired: its clients and their tokens stop (called inside the retiring transaction)."""
    n = 0
    for r in conn.execute("SELECT client_id FROM agent_oauth_clients WHERE agent_id = %s AND revoked_at IS NULL", (agent_id,)).fetchall():
        n += _revoke_client_rows(conn, actor, r["client_id"])
    return n


def grant(conn, me: str | None, client_id: str) -> dict[str, Any]:
    """The lawyer lets this client act for them. Only the person themselves, and only as Connect would allow."""
    from app.auth import keys

    who = conn.execute("SELECT active, coalesce(is_service, false) AS is_service FROM members WHERE member_id = %s", (me,)).fetchone() if me else None
    if not who or not who["active"] or who["is_service"]:
        raise AgentError(403, "not_allowed", "Only a person can let an agent act for them")
    if not keys._personal_keys_allowed(conn):
        raise AgentError(403, "not_allowed", "This firm does not allow personal keys; ask its administrator")
    row = _client_row(conn, client_id)
    if row is None or row["revoked_at"] is not None or row["agent_status"] == "retired":
        raise AgentError(404, "not_found", "No such client")
    if row["agent_status"] != "active":
        raise AgentError(409, "agent_suspended", "This agent is suspended")
    conn.execute("""INSERT INTO agent_oauth_grants (client_id, member_id) VALUES (%s, %s)
                    ON CONFLICT (client_id, member_id) DO UPDATE SET granted_at = now(), revoked_at = NULL""", (client_id, me))
    conn.commit()
    audit.record("agent.oauth_grant.create", member_id=me, object_type="agent", object_id=row["agent_id"], detail={"client_id": client_id})
    return _view(conn, row, me=me)


def withdraw_grant(conn, me: str | None, client_id: str) -> dict[str, Any]:
    row = _client_row(conn, client_id)
    if row is None or me is None:
        raise AgentError(404, "not_found", "No such client")
    conn.execute("UPDATE agent_oauth_grants SET revoked_at = now() WHERE client_id = %s AND member_id = %s AND revoked_at IS NULL", (client_id, me))
    n = conn.execute("""UPDATE api_keys SET revoked_at = now(), revoked_by = %s
                         WHERE oauth_client_id = %s AND member_id = %s AND revoked_at IS NULL""", (me, client_id, me)).rowcount
    from app.agents import oauth_door

    oauth_door.kill_families(conn, "allow_withdrawn", client_id=client_id, member_id=me)
    conn.commit()
    audit.record("agent.oauth_grant.revoke", member_id=me, object_type="agent", object_id=row["agent_id"], detail={"client_id": client_id, "tokens_revoked": n})
    return _view(conn, row, me=me)


# ── the token endpoint ───────────────────────────────────────────────────────

def authenticate(client_id: str | None, client_secret: str | None, address: str, *, public_ok: bool = False) -> tuple[str, str]:
    """(client_id, firm_id) for a live client whose secret matches; else ``invalid_client`` (401). Checked first, before
    any subject token is read, and throttled per address and per client. ``public_ok``: the grant is one a public client
    may use (code, refresh, revocation); a public client then presents its id alone and PKCE or the refresh token is the
    proof. A confidential client always presents its secret (§R S8)."""
    from app.auth import throttle
    from app.db.connection import connect

    if not throttle.hit(f"oauth:ip:{address}", limit=60, window_seconds=60):
        raise OAuthError("invalid_client", "Too many attempts; wait a minute", 401)
    if not client_id or len(client_id) > 100 or (client_secret is not None and len(client_secret) > 200):
        raise OAuthError("invalid_client", "Client authentication failed", 401)
    if not throttle.hit(f"oauth:client:{client_id}", limit=30, window_seconds=60):
        raise OAuthError("invalid_client", "Too many attempts; wait a minute", 401)
    with connect("auth") as conn:
        row = conn.execute("SELECT client_id, firm_id, secret_hash, revoked_at, public FROM agent_oauth_clients WHERE client_id = %s",
                           (client_id,)).fetchone()
    given = _sha(client_secret or "")
    if row is None or row["revoked_at"] is not None:
        hmac.compare_digest(given, given)       # same work either way
        raise OAuthError("invalid_client", "Client authentication failed", 401)
    if row["public"]:
        if client_secret or not public_ok:      # a public client never presents a secret, and never uses token exchange
            raise OAuthError("unauthorized_client" if not public_ok else "invalid_client",
                             "This client may only sign in through the desktop-client door" if not public_ok else "A public client has no secret",
                             400 if not public_ok else 401)
        return row["client_id"], row["firm_id"]
    if not client_secret or not row["secret_hash"] or not hmac.compare_digest(given, row["secret_hash"]):
        raise OAuthError("invalid_client", "Client authentication failed", 401)
    return row["client_id"], row["firm_id"]


def _jwk(cfg, kid: str | None) -> dict | None:
    from app.auth import oidc

    found = next((k for k in oidc._jwks(cfg=cfg).get("keys", []) if k.get("kid") == kid), None)
    if found is None:
        last = _forced.get(cfg.issuer, 0.0)
        if time.monotonic() - last >= REFRESH_EVERY:      # an unknown kid fetches the provider's keys at most once a minute
            _forced[cfg.issuer] = time.monotonic()
            found = next((k for k in oidc._jwks(force=True, cfg=cfg).get("keys", []) if k.get("kid") == kid), None)
    return found


def verify_subject(token: str, cfg) -> dict[str, Any]:
    """The claims of a subject token from the firm's provider: asymmetric signature from its keys, its issuer, not
    expired, at most five minutes old."""
    from jose import jwt
    from jose.exceptions import JWTError

    from app.auth import oidc

    try:
        header = jwt.get_unverified_header(token)
    except JWTError:
        raise OAuthError("invalid_grant", "The subject token is not a JWT") from None
    alg = header.get("alg")
    if alg not in ALGORITHMS:
        raise OAuthError("invalid_grant", "The subject token must be signed with an asymmetric key")
    key = _jwk(cfg, header.get("kid"))
    if key is None:
        raise OAuthError("invalid_grant", "The subject token is signed with a key the firm's provider does not publish")
    if key.get("kty") != ALGORITHMS[alg] or (key.get("alg") and key["alg"] != alg):
        raise OAuthError("invalid_grant", "The subject token's algorithm does not match the provider's key")
    try:
        claims = jwt.decode(token, key, algorithms=[alg], issuer=oidc.discovery(cfg).get("issuer", cfg.issuer),
                            options={"verify_aud": False, "verify_at_hash": False})
    except JWTError as exc:
        raise OAuthError("invalid_grant", f"The subject token was refused: {exc}") from None
    now = time.time()
    issued = claims.get("auth_time") or claims.get("iat")
    if not isinstance(issued, (int, float)) or issued > now + CLOCK_SKEW:
        raise OAuthError("invalid_grant", "The subject token has no usable issue time")
    if now - issued > MAX_SUBJECT_AGE:
        raise OAuthError("invalid_grant", "The subject token is more than five minutes old; sign in again")
    if not claims.get("sub") or not isinstance(claims.get("exp"), (int, float)):
        raise OAuthError("invalid_grant", "The subject token has no subject or expiry")
    return claims


def _party(claims: dict) -> str:
    """The provider app the token was issued to: azp (OIDC Core §2), Entra's appid, else a single audience."""
    party = claims.get("azp") or claims.get("appid")
    if party:
        return str(party)
    aud = claims.get("aud")
    if isinstance(aud, str):
        return aud
    if isinstance(aud, list) and len(aud) == 1 and isinstance(aud[0], str):
        return aud[0]
    raise OAuthError("invalid_grant", "The subject token names several audiences and no authorised party")


def _canonical(uri: str) -> str:
    from urllib.parse import urlsplit, urlunsplit

    p = urlsplit(uri.strip())
    if not p.scheme or not p.netloc or p.fragment:
        raise OAuthError("invalid_target", "A resource is an absolute URI without a fragment")
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), p.query, ""))


def exchange(form: dict[str, list[str]], client_id: str, firm_id: str) -> dict[str, Any]:
    """RFC 8693 token exchange for an authenticated client. Returns the token response."""
    from app.auth import keys, oidc
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    def one(name: str, required: bool = False) -> str | None:
        values = form.get(name) or []
        if len(values) > 1:
            raise OAuthError("invalid_request", f"{name} is given more than once")
        if required and not (values and values[0]):
            raise OAuthError("invalid_request", f"{name} is required")
        return values[0] if values else None

    if one("grant_type", True) != EXCHANGE:
        raise OAuthError("unsupported_grant_type", "Only token exchange (RFC 8693) is supported")
    if form.get("actor_token") or form.get("actor_token_type"):
        raise OAuthError("invalid_request", "actor_token is not accepted: the authenticated client is the actor")
    if one("subject_token_type", True) not in SUBJECT_TYPES:
        raise OAuthError("invalid_request", "subject_token_type is an ID token or a JWT from the firm's identity provider")
    requested = one("requested_token_type")
    if requested not in (None, ACCESS_TOKEN):
        raise OAuthError("invalid_request", "Only an access token can be issued")
    scope = one("scope")
    if scope not in (None, "", SCOPE):
        raise OAuthError("invalid_scope", f"The only scope is {SCOPE}")
    ours = {_canonical(r) for r in resources()}
    for name in ("resource", "audience"):
        for value in form.get(name) or []:
            target = _canonical(value) if name == "resource" else value.strip().rstrip("/")
            if target not in ours:
                raise OAuthError("invalid_target", f"{value} is not this server")
    subject = one("subject_token", True)
    if len(subject) > 16_000:
        raise OAuthError("invalid_request", "subject_token is too long")

    with use_firm(firm_id):
        with connect("auth") as aconn:
            firm = aconn.execute("SELECT status FROM firms WHERE firm_id = %s", (firm_id,)).fetchone()
        if not firm or firm["status"] != "active":
            raise OAuthError("invalid_grant", "This firm's account is suspended")
        cfg = oidc.config_for(firm_id)
        if cfg is None:
            raise OAuthError("invalid_grant", "The firm has no identity provider set up")
        claims = verify_subject(subject, cfg)
        issuer = str(claims["iss"]).rstrip("/")
        party = _party(claims)
        if party == cfg.client_id:
            raise OAuthError("invalid_grant", "A token issued to Precentis's own sign-in cannot be exchanged")
        with connect() as conn:
            client = _client_row(conn, client_id)
            if client is None or client["revoked_at"] is not None:
                raise OAuthError("invalid_client", "Client authentication failed", 401)
            if client["agent_status"] != "active":
                raise OAuthError("invalid_grant", f"The agent is {client['agent_status']}")
            app = conn.execute("SELECT 1 FROM agent_oauth_idp_apps WHERE issuer = %s AND idp_client_id = %s AND client_id = %s",
                               (issuer, party, client_id)).fetchone()
            if app is None:
                raise OAuthError("invalid_grant", "The subject token was issued to an app not registered to this client")
            with connect("auth") as aconn:
                linked = aconn.execute("""SELECT i.member_id FROM member_identities i JOIN members m USING (member_id)
                                           WHERE i.issuer = %s AND i.subject = %s AND m.firm_id = %s""",
                                       (str(claims["iss"]), str(claims["sub"]), firm_id)).fetchone()
            if linked is None:
                raise OAuthError("invalid_grant", "This person has not signed in to Precentis yet; they sign in once in the browser first")
            member = linked["member_id"]
            who = conn.execute("SELECT active, coalesce(is_service, false) AS is_service FROM members WHERE member_id = %s", (member,)).fetchone()
            if not who or not who["active"] or who["is_service"]:
                raise OAuthError("invalid_grant", "This account cannot use agents")
            if not keys._personal_keys_allowed(conn):
                raise OAuthError("invalid_grant", "This firm does not allow personal keys")
            if not conn.execute("SELECT 1 FROM agent_oauth_grants WHERE client_id = %s AND member_id = %s AND revoked_at IS NULL",
                                (client_id, member)).fetchone():
                raise OAuthError("invalid_grant", "This person has not allowed this agent to act for them (Settings → Agents)")
            redeemed = conn.execute("""INSERT INTO agent_oauth_redeemed (token_hash, expires_at) VALUES (%s, to_timestamp(%s))
                                       ON CONFLICT (token_hash) DO NOTHING RETURNING token_hash""", (_sha(subject), claims["exp"])).fetchone()
            if redeemed is None:
                conn.rollback()
                raise OAuthError("invalid_grant", "This subject token was already exchanged")
            minutes = max(5, min(60, settings.agent_token_minutes))
            expires = datetime.now(UTC) + timedelta(minutes=minutes)
            made = keys._insert(conn, member_id=member, label=f"{client['agent_name']} (OAuth)"[:100], kind="oauth", scopes=["agent"],
                                expires_at=expires, created_by=member, agent_id=client["agent_id"], oauth_client_id=client_id)
            conn.commit()
        audit.record("agent.token.issue", member_id=member, object_type="agent", object_id=client["agent_id"],
                     detail={"sub": member, "act": {"sub": client["agent_id"]}, "client_id": client_id, "key_id": made["key_id"],
                             "expires_at": expires.isoformat(), "subject_issuer": issuer})
    return {"access_token": made["secret"], "issued_token_type": ACCESS_TOKEN, "token_type": "Bearer", "expires_in": minutes * 60, "scope": SCOPE}


def _token_row(conn, token: str, client_id: str) -> dict | None:
    return conn.execute("""SELECT k.*, a.status AS agent_status FROM api_keys k LEFT JOIN agents a ON a.agent_id = k.agent_id AND a.firm_id = k.firm_id
                            WHERE k.key_hash = %s AND k.kind = 'oauth' AND k.oauth_client_id = %s""", (_sha(token), client_id)).fetchone()


def introspect(token: str | None, client_id: str, firm_id: str) -> dict[str, Any]:
    """RFC 7662: the token's state, for the client it was issued to; anything else is simply inactive."""
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    if not token:
        return {"active": False}
    with use_firm(firm_id), connect() as conn:
        row = _token_row(conn, token, client_id)
    now = datetime.now(UTC)
    if row is None or row["revoked_at"] is not None or row["expires_at"] <= now or row["agent_status"] != "active":
        return {"active": False}
    return {"active": True, "sub": row["member_id"], "act": {"sub": row["agent_id"]}, "client_id": client_id, "scope": SCOPE,
            "token_type": "Bearer", "exp": int(row["expires_at"].timestamp()), "iat": int(row["created_at"].timestamp()),
            "aud": list(resources()), "iss": base()}


def revoke(token: str | None, client_id: str, firm_id: str) -> None:
    """RFC 7009: revoke the token if it was issued to this client; say nothing either way."""
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    if not token:
        return
    from app.agents import oauth_door

    with use_firm(firm_id), connect() as conn:
        if token.startswith("prr_"):
            if oauth_door.revoke_refresh(conn, token, client_id):
                conn.commit()
                audit.record("agent.token.revoke", member_id=None, detail={"client_id": client_id, "refresh": True})
            return
        row = _token_row(conn, token, client_id)
        if row is None or row["revoked_at"] is not None:
            return
        conn.execute("UPDATE api_keys SET revoked_at = now() WHERE key_id = %s AND revoked_at IS NULL", (row["key_id"],))
        conn.commit()
        audit.record("agent.token.revoke", member_id=row["member_id"], object_type="agent", object_id=row["agent_id"],
                     detail={"client_id": client_id, "key_id": row["key_id"]})
