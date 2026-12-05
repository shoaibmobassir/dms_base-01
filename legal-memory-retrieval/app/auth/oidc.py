"""Firm sign-in with OpenID Connect (authorization code + PKCE, confidential client).

Works with any standards-compliant IdP (Microsoft Entra ID, Okta, Google Workspace).
The IdP's discovery document and signing keys are fetched and cached; ID tokens are
verified for signature, issuer, audience, expiry and nonce, and the member is matched
by *verified* email. MFA and conditional access are the IdP's job.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
from jose import jwt
from jose.exceptions import JWTError

from app.config import settings
from app.db.connection import connect

LOGIN_TTL = timedelta(minutes=10)
_CACHE_TTL = 3600
_cache: dict[str, tuple[float, Any]] = {}


class OIDCError(Exception):
    """Sign-in failed; the message is safe to log, not to show verbatim to users."""


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# ── HTTP (patched in tests) ───────────────────────────────────────────────────


def _get_json(url: str) -> dict:
    resp = httpx.get(url, timeout=10)
    resp.raise_for_status()
    return resp.json()


def _post_form(url: str, data: dict[str, str]) -> dict:
    resp = httpx.post(url, data=data, timeout=10, headers={"Accept": "application/json"})
    if resp.status_code >= 400:
        raise OIDCError(f"token endpoint returned {resp.status_code}")
    return resp.json()


def _cached(key: str, loader) -> Any:
    hit = _cache.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    value = loader()
    _cache[key] = (time.time() + _CACHE_TTL, value)
    return value


def redirect_uri() -> str:
    """Where a provider sends the person back: the configured address, else this server's own callback."""
    return settings.oidc_redirect_uri or settings.public_base_url.rstrip("/") + "/api/auth/callback"


@dataclass(frozen=True)
class IdpConfig:
    """One firm's identity provider. The deployment's own (OIDC_* settings) serves the default firm."""
    firm_id: str | None
    issuer: str
    client_id: str
    client_secret: str
    scopes: str


def _deployment_idp(firm_id: str | None) -> IdpConfig | None:
    if not settings.oidc_enabled:
        return None
    return IdpConfig(firm_id=firm_id, issuer=settings.oidc_issuer, client_id=settings.oidc_client_id,
                     client_secret=settings.oidc_client_secret, scopes=settings.oidc_scopes)


def has_config(firm_id: str | None) -> bool:
    """Whether the firm signs in with a provider, without reading its secret (the sign-in page only needs to know;
    an unreadable secret must not stop the page from loading)."""
    if firm_id:
        with connect("auth") as conn:
            if conn.execute("SELECT 1 FROM firm_idp WHERE firm_id = %s", (firm_id,)).fetchone():
                return True
    return firm_id in (None, settings.default_firm_id) and _deployment_idp(firm_id) is not None


def config_for(firm_id: str | None) -> IdpConfig | None:
    """The provider a firm signs in with: its own if it has one, else (for the default firm only) the
    deployment's. Another firm never falls through to someone else's provider."""
    if firm_id:
        with connect("auth") as conn:
            row = conn.execute("SELECT issuer, client_id, client_secret_enc, scopes FROM firm_idp WHERE firm_id = %s",
                               (firm_id,)).fetchone()
        if row:
            from app.auth.key_vault import get_key_vault

            return IdpConfig(firm_id=firm_id, issuer=row["issuer"], client_id=row["client_id"],
                             client_secret=get_key_vault().decrypt_key(row["client_secret_enc"]), scopes=row["scopes"])
    if firm_id in (None, settings.default_firm_id):
        return _deployment_idp(firm_id)
    return None


def discovery(cfg: IdpConfig | None = None) -> dict:
    issuer = (cfg.issuer if cfg else settings.oidc_issuer).rstrip("/")
    return _cached(f"disc:{issuer}", lambda: _get_json(f"{issuer}/.well-known/openid-configuration"))


def _jwks(force: bool = False, cfg: IdpConfig | None = None) -> dict:
    uri = discovery(cfg)["jwks_uri"]
    if force:
        _cache.pop(f"jwks:{uri}", None)
    return _cached(f"jwks:{uri}", lambda: _get_json(uri))


# ── Login flow ────────────────────────────────────────────────────────────────


def _safe_next(next_path: str | None) -> str:
    # Only same-site SPA paths: never an absolute URL (open-redirect) or protocol-relative.
    if next_path and next_path.startswith("/ui") and not next_path.startswith("//") and "\\" not in next_path:
        return next_path
    return "/ui/"


LOGIN_COOKIE = "precentis_login"


def begin_login(next_path: str | None, firm_id: str | None = None, login_hint: str | None = None,
                oauth_request: str | None = None, idp_client_id: str | None = None, binding: str | None = None,
                step_up_session_hash: str | None = None) -> str:
    """Create a single-use login request for a firm; return its IdP's authorization URL. ``oauth_request`` marks it as a
    sign-in through the desktop-client door (plan 35 F1): the callback then never links, creates or signs anyone in.
    ``idp_client_id``: the door signs in with the agent client's own app at the IdP (owner decision F16), so the firm's
    conditional access for that app applies; the return address is still Precentis's callback. ``binding``: a one-time
    value the caller sets as a cookie in this browser (plan 35 F13); the callback must bring it back.
    ``step_up_session_hash``: a round trip only to confirm the person of that session (plan 38 R8.3) — the IdP is told to
    ask again (``prompt=login``, ``max_age=0``) and the callback refreshes that session instead of starting one."""
    firm_id = firm_id or settings.default_firm_id
    cfg = config_for(firm_id)
    if cfg is None:
        raise OIDCError("single sign-on is not configured for this firm")
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    with connect("auth") as conn:
        if oauth_request is None:      # the door's requests leave the sweep to housekeeping (an unauthenticated endpoint)
            conn.execute("DELETE FROM oidc_login_requests WHERE expires_at < now()")
        conn.execute(
            """
            INSERT INTO oidc_login_requests (state_hash, code_verifier, nonce, next_path, expires_at, firm_id, oauth_request, idp_client_id,
                                             binding_hash, step_up_session_hash)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (_sha(state), verifier, nonce, _safe_next(next_path), datetime.now(UTC) + LOGIN_TTL, firm_id, oauth_request, idp_client_id,
             _sha(binding) if binding else None, step_up_session_hash),
        )
        conn.commit()
    params = {
        "response_type": "code",
        "client_id": idp_client_id or cfg.client_id,
        "redirect_uri": redirect_uri(),
        "scope": cfg.scopes,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if login_hint and "@" in login_hint:
        params["login_hint"] = login_hint
    if step_up_session_hash:
        params["prompt"] = "login"
        params["max_age"] = "0"
    return f"{discovery(cfg)['authorization_endpoint']}?{urlencode(params)}"


@dataclass
class SignedIn:
    member_id: str
    email: str
    subject: str
    next_path: str
    firm_id: str | None = None
    created: bool = False


def door_request(state: str | None) -> dict | None:
    """The desktop-client door's pending request behind an IdP login, read from the stored row (never the address), without
    consuming it — so the browser can be checked before anything is spent. None for an ordinary browser sign-in."""
    if not state:
        return None
    with connect("auth") as conn:
        row = conn.execute("SELECT oauth_request, firm_id FROM oidc_login_requests WHERE state_hash = %s AND expires_at > now()",
                           (_sha(state),)).fetchone()
    return dict(row) if row and row["oauth_request"] else None


def _redeem(code: str, state: str, *, door: bool, binding: str | None = None) -> tuple[dict, dict, IdpConfig]:
    """Consume the login row, exchange the IdP code and verify the ID token. A door login can only be redeemed by the
    door, and a browser login only by the browser path. A browser login must come back in the browser that started it
    (its binding cookie, plan 35 F13), checked before the row is spent so a stranger's attempt cannot burn it."""
    if not door:
        with connect("auth") as conn:
            pending = conn.execute("SELECT binding_hash FROM oidc_login_requests WHERE state_hash = %s AND expires_at > now() AND oauth_request IS NULL",
                                   (_sha(state),)).fetchone()
        if pending is None:
            raise OIDCError("unknown or expired login state")
        if not pending["binding_hash"] or not binding or not secrets.compare_digest(_sha(binding), pending["binding_hash"]):
            raise OIDCError("this sign-in was started in another browser")
    with connect("auth") as conn:
        row = conn.execute(
            "DELETE FROM oidc_login_requests WHERE state_hash = %s AND expires_at > now() AND (oauth_request IS NOT NULL) = %s RETURNING *",
            (_sha(state), door),
        ).fetchone()
        conn.commit()
    if row is None:
        raise OIDCError("unknown or expired login state")
    firm_id = row["firm_id"] or settings.default_firm_id
    cfg = config_for(firm_id)
    if cfg is None:
        raise OIDCError("single sign-on is no longer configured for this firm")

    if row.get("idp_client_id"):
        # The agent client's own app at the IdP (F16): registered there as a public app for Precentis's callback, so PKCE
        # is the proof and no secret of that app is held here. The ID token must then be for that app.
        from dataclasses import replace

        cfg = replace(cfg, client_id=row["idp_client_id"], client_secret="")
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri(),
        "client_id": cfg.client_id,
        "client_secret": cfg.client_secret,
        "code_verifier": row["code_verifier"],
    }
    tokens = _post_form(discovery(cfg)["token_endpoint"], {k: v for k, v in form.items() if v})
    id_token = tokens.get("id_token")
    if not id_token:
        raise OIDCError("no id_token in token response")
    return row, verify_id_token(id_token, row["nonce"], cfg), cfg


def complete_door_login(code: str, state: str) -> tuple[str, dict, str]:
    """The desktop-client door's IdP login: (member_id, the login row, issuer). Lookup only — an identity already linked
    to a person of the firm; nothing is linked or created and nobody is signed in to Precentis (R5, I1). The token must
    have been issued to the client's own IdP app (F16)."""
    row, claims, cfg = _redeem(code, state, door=True)
    firm_id = row["firm_id"] or settings.default_firm_id
    app = row.get("idp_client_id")
    party = claims.get("azp") or claims.get("appid") or (claims.get("aud") if isinstance(claims.get("aud"), str) else
                                                         (claims["aud"][0] if isinstance(claims.get("aud"), list) and len(claims["aud"]) == 1 else None))
    if not app or party != app:
        raise OIDCError("the sign-in was not issued to this application's app at the identity provider")
    with connect("auth") as conn:
        linked = conn.execute(
            """SELECT i.member_id FROM member_identities i JOIN members m USING (member_id)
               WHERE i.issuer = %s AND i.subject = %s AND m.firm_id = %s""", (str(claims["iss"]), str(claims["sub"]), firm_id)).fetchone()
    if linked is None:
        raise OIDCError("this person has not signed in to Precentis in the browser yet")
    return linked["member_id"], dict(row), str(claims["iss"])


def step_up_request(state: str | None) -> bool:
    """True when the login behind ``state`` was started only to confirm an existing session (plan 38 R8.3)."""
    if not state:
        return False
    with connect("auth") as conn:
        row = conn.execute("SELECT step_up_session_hash FROM oidc_login_requests WHERE state_hash = %s AND expires_at > now()"
                           " AND oauth_request IS NULL", (_sha(state),)).fetchone()
    return bool(row and row["step_up_session_hash"])


STEP_UP_FRESH_SECONDS = 300


def complete_step_up(code: str, state: str, binding: str | None = None) -> tuple[str, str]:
    """Finish a confirming round trip: (member_id, session hash). Lookup only, like the desktop door: the identity must
    already be linked to the person of that session; nothing is linked, created or signed in. When the IdP reports
    when the person authenticated (``auth_time``), it must be within the last five minutes."""
    row, claims, _cfg = _redeem(code, state, door=False, binding=binding)
    session_hash = row.get("step_up_session_hash")
    if not session_hash:
        raise OIDCError("this sign-in was not a confirmation")
    auth_time = claims.get("auth_time")
    if isinstance(auth_time, (int, float)) and datetime.now(UTC).timestamp() - auth_time > STEP_UP_FRESH_SECONDS:
        raise OIDCError("the identity provider did not ask the person to sign in again")
    firm_id = row["firm_id"] or settings.default_firm_id
    with connect("auth") as conn:
        linked = conn.execute(
            """SELECT i.member_id FROM member_identities i JOIN members m USING (member_id)
               JOIN auth_sessions s ON s.member_id = i.member_id AND s.session_hash = %s
               WHERE i.issuer = %s AND i.subject = %s AND m.firm_id = %s""",
            (session_hash, str(claims["iss"]), str(claims["sub"]), firm_id)).fetchone()
    if linked is None:
        raise OIDCError("a different person signed in at the identity provider")
    return linked["member_id"], session_hash


def complete_login(code: str, state: str, binding: str | None = None) -> SignedIn:
    """Exchange the code, verify the ID token, and map it to a member. ``binding``: the login cookie this browser holds."""
    row, claims, cfg = _redeem(code, state, door=False, binding=binding)
    firm_id = row["firm_id"] or settings.default_firm_id
    member_id, email, created = link_member(claims, cfg, firm_id)
    return SignedIn(member_id=member_id, email=email, subject=str(claims["sub"]), next_path=row["next_path"],
                    firm_id=firm_id, created=created)


def _email_of(claims: dict, issuer: str) -> str:
    """The sign-in's email, if the provider vouches for it. Entra work accounts often carry it only as the
    user principal name, which the firm's own tenant administers; it is accepted when it looks like an address."""
    entra = "login.microsoftonline.com" in issuer
    email = (claims.get("email") or "").strip().lower()
    if not email and entra:
        upn = (claims.get("preferred_username") or "").strip().lower()
        email = upn if "@" in upn else ""
    # Entra omits email_verified for work accounts (the address is tenant-managed); others must say true.
    verified = claims.get("email_verified", entra)
    if not email or verified is False or verified == "false":
        raise OIDCError("id_token has no verified email")
    return email


def link_member(claims: dict, cfg: IdpConfig, firm_id: str) -> tuple[str, str, bool]:
    """The member of the firm this sign-in belongs to: (member_id, email, created).

    The provider's (issuer, subject) pair never changes and is never reused, so after the first sign-in that is what
    finds the person. Email is used only once, to link an account the first time (and only on one of the firm's
    domains); a later change of email at the provider, or someone presenting another person's address, cannot move
    an existing link. The deployment's own provider can be held to one Microsoft tenant (OIDC_TENANT_ID).
    """
    issuer, subject = str(claims["iss"]), str(claims["sub"])
    tenant = claims.get("tid")
    if settings.oidc_tenant_id and cfg.issuer.rstrip("/") == settings.oidc_issuer.rstrip("/") and tenant != settings.oidc_tenant_id:
        raise OIDCError("sign-in from another Microsoft tenant")
    with connect("auth") as conn:
        linked = conn.execute(
            """SELECT i.member_id, m.email FROM member_identities i JOIN members m USING (member_id)
               WHERE i.issuer = %s AND i.subject = %s AND m.firm_id = %s""", (issuer, subject, firm_id)).fetchone()
        if linked:
            conn.execute("UPDATE member_identities SET last_seen_at = now() WHERE issuer = %s AND subject = %s", (issuer, subject))
            conn.commit()
            return linked["member_id"], (linked["email"] or "").lower(), False
        email = _email_of(claims, cfg.issuer)
        # A provider that serves many organisations must not sign anyone into a firm that has named its domains.
        domains = [r["domain"] for r in conn.execute("SELECT domain FROM firm_domains WHERE firm_id = %s", (firm_id,))]
        if domains and email.rsplit("@", 1)[-1] not in domains:
            raise OIDCError(f"{email} is not on one of the firm's domains")
        member = conn.execute("SELECT member_id FROM members WHERE firm_id = %s AND lower(email) = %s", (firm_id, email)).fetchone()
    created = False
    if member is None:
        member_id = _create_on_first_sign_in(firm_id, email, claims)
        if member_id is None:
            raise OIDCError(f"no member with email {email}")
        created = True
    else:
        member_id = member["member_id"]
    with connect("auth") as conn:
        other = conn.execute("SELECT subject FROM member_identities WHERE issuer = %s AND member_id = %s",
                             (issuer, member_id)).fetchone()
        if other:
            # This person already signs in with another account at this provider: an address alone does not move it.
            raise OIDCError(f"{email} is already linked to a different account at the identity provider")
        conn.execute("""INSERT INTO member_identities (issuer, subject, member_id, tenant_id, email_at_link, firm_id)
                        VALUES (%s, %s, %s, %s, %s, %s)""", (issuer, subject, member_id, tenant, email, firm_id))
        conn.commit()
    return member_id, email, created


def _create_on_first_sign_in(firm_id: str, email: str, claims: dict) -> str | None:
    """With auth.sso_creates_people on, someone the firm's provider vouches for is added as read-only (an
    administrator then gives them roles). Off by default: people come from an administrator or the directory."""
    from app.auth.local import firm_setting
    from app.db.firm_context import use_firm

    with connect("auth") as conn:
        if not firm_setting(conn, firm_id, "auth.sso_creates_people"):
            return None
    name = " ".join(str(claims.get("name") or email.split("@")[0]).split())[:120]
    with use_firm(firm_id), connect() as conn:
        n = conn.execute("SELECT nextval('member_id_seq') AS n").fetchone()["n"]
        member_id = f"MEM-{n:05d}"
        conn.execute("INSERT INTO members (member_id, name, role, email, is_lawyer) VALUES (%s, %s, 'New member', %s, false)",
                     (member_id, name, email))
        conn.execute("INSERT INTO member_roles (member_id, role_key, granted_by) VALUES (%s, 'read_only', 'sso')", (member_id,))
        conn.commit()
    from app.audit import events as audit

    with use_firm(firm_id):
        audit.record("person.create", member_id=None, object_type="member", object_id=member_id,
                     detail={"name": name, "via": "single sign-on"})
    return member_id


def verify_id_token(id_token: str, nonce: str, cfg: IdpConfig | None = None) -> dict:
    cfg = cfg or _deployment_idp(None)
    if cfg is None:
        raise OIDCError("single sign-on is not configured")
    try:
        header = jwt.get_unverified_header(id_token)
    except JWTError as exc:
        raise OIDCError("malformed id_token") from exc
    if header.get("alg") in (None, "none") or header.get("alg", "").startswith("HS"):
        raise OIDCError("id_token must be signed with an asymmetric key")

    def key_for(jwks: dict) -> dict | None:
        return next((k for k in jwks.get("keys", []) if k.get("kid") == header.get("kid")), None)

    key = key_for(_jwks(cfg=cfg)) or key_for(_jwks(force=True, cfg=cfg))  # key rotation
    if key is None:
        raise OIDCError("id_token signed with an unknown key")
    try:
        claims = jwt.decode(
            id_token,
            key,
            algorithms=[header["alg"]],
            audience=cfg.client_id,
            issuer=discovery(cfg).get("issuer", cfg.issuer),
            options={"verify_at_hash": False},
        )
    except JWTError as exc:
        raise OIDCError(f"id_token rejected: {exc}") from exc
    if claims.get("nonce") != nonce:
        raise OIDCError("id_token nonce mismatch")
    return claims


# ── a firm's own provider (Admin -> Sign-in) ─────────────────────────────────

def get_firm_idp(conn, actor: str | None) -> dict | None:
    """The firm's provider as the settings screen shows it. The client secret is never sent back."""
    from app import access

    access.require_permission(conn, actor, "auth.manage")
    row = conn.execute("SELECT issuer, client_id, scopes, updated_by, updated_at FROM firm_idp WHERE firm_id = current_firm_id()").fetchone()
    return dict(row) if row else None


def save_firm_idp(conn, actor: str | None, *, issuer: str, client_id: str, client_secret: str | None,
                  scopes: str = "openid email profile") -> dict:
    """Set the firm's provider. The secret may be left out to keep the one already stored. The provider's
    discovery document is fetched first, so a mistyped address is caught here rather than at someone's sign-in."""
    from app import access
    from app.audit import events as audit
    from app.auth.key_vault import get_key_vault

    access.require_permission(conn, actor, "auth.manage")
    issuer = (issuer or "").strip().rstrip("/")
    if not issuer.startswith("https://") and not (settings.env != "production" and issuer.startswith("http://localhost")):
        raise access.AccessError(422, "The provider's address must start with https://")
    if not (client_id or "").strip():
        raise access.AccessError(422, "Give the client id the provider issued")
    if "openid" not in (scopes or "").split():
        raise access.AccessError(422, "The scopes must include openid")
    current = conn.execute("SELECT client_secret_enc FROM firm_idp WHERE firm_id = current_firm_id()").fetchone()
    if not client_secret and not current:
        raise access.AccessError(422, "Give the client secret the provider issued")
    try:
        disc = _get_json(f"{issuer}/.well-known/openid-configuration")
        if not disc.get("authorization_endpoint") or not disc.get("token_endpoint") or not disc.get("jwks_uri"):
            raise ValueError("incomplete discovery document")
    except Exception as exc:  # noqa: BLE001
        raise access.AccessError(422, f"Could not read the provider's settings at {issuer}: {exc}") from exc
    secret_enc = get_key_vault().encrypt_key(client_secret) if client_secret else current["client_secret_enc"]
    conn.execute("""INSERT INTO firm_idp (issuer, client_id, client_secret_enc, scopes, updated_by) VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (firm_id) DO UPDATE SET issuer = EXCLUDED.issuer, client_id = EXCLUDED.client_id,
                        client_secret_enc = EXCLUDED.client_secret_enc, scopes = EXCLUDED.scopes,
                        updated_by = EXCLUDED.updated_by, updated_at = now()""",
                 (issuer, client_id.strip(), secret_enc, scopes, actor))
    conn.commit()
    _cache.pop(f"disc:{issuer}", None)
    audit.record("admin.sign_in.provider", member_id=actor, detail={"issuer": issuer, "client_id": client_id.strip(),
                                                                     "secret_changed": bool(client_secret)})
    return get_firm_idp(conn, actor)


def remove_firm_idp(conn, actor: str | None) -> None:
    from app import access
    from app.audit import events as audit

    access.require_permission(conn, actor, "auth.manage")
    conn.execute("DELETE FROM firm_idp WHERE firm_id = current_firm_id()")
    conn.commit()
    audit.record("admin.sign_in.provider_removed", member_id=actor)
