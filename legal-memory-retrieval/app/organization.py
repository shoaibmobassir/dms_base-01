"""The organization as its administrators see it (plan 26): who the firm is, how its people sign in, and each
person's sign-in state. Every query runs as the request, so row-level security keeps it to the caller's firm; the
queries also name the firm, so a development server running as the owner shows the same.

What only the operator may change (the firm's short name, its sign-in domains, suspending it) is shown, not edited.
"""
from __future__ import annotations

from typing import Any

from app import access
from app.audit import events as audit
from app.config import settings

VIEW = ("settings.manage", "auth.manage", "users.manage")


def _may_view(conn, actor: str | None) -> None:
    if not any(access.has_permission(conn, actor, p) for p in VIEW):
        raise access.AccessError(403, "Requires settings.manage, auth.manage or users.manage")


def _one(conn, sql: str, params: tuple = ()) -> dict | None:
    return conn.execute(sql, params).fetchone()


def get(conn, actor: str | None) -> dict[str, Any]:
    _may_view(conn, actor)
    firm = _one(conn, "SELECT firm_id, name, slug, status, created_at FROM firms WHERE firm_id = current_firm_id()")
    if firm is None:  # development server acting as the owner with no firm named: the profile's firm
        firm = _one(conn, "SELECT f.firm_id, f.name, f.slug, f.status, f.created_at FROM firms f"
                          " JOIN firm_profile p USING (firm_id) ORDER BY f.firm_id LIMIT 1")
    firm_id = firm["firm_id"]
    profile = _one(conn, "SELECT name, descriptor, office FROM firm_profile WHERE firm_id = %s", (firm_id,)) or {}
    domains = _domains(firm_id)
    from app.auth import oidc
    from app.auth.local import firm_setting

    own_idp = _one(conn, "SELECT issuer, updated_at FROM firm_idp WHERE firm_id = %s", (firm_id,))
    sso = oidc.config_for(firm_id)
    directory = _one(conn, """SELECT k.key_id, k.last_used_at, k.revoked_at FROM api_keys k JOIN member_roles r ON r.member_id = k.member_id
                              WHERE k.firm_id = %s AND r.role_key = 'directory' AND 'scim' = ANY(k.scopes) AND k.revoked_at IS NULL
                              ORDER BY k.created_at DESC LIMIT 1""", (firm_id,))
    counts = _one(conn, """SELECT
            (SELECT count(*) FROM members WHERE firm_id = %(f)s AND NOT is_service) AS people,
            (SELECT count(*) FROM members WHERE firm_id = %(f)s AND NOT is_service AND active) AS active,
            (SELECT count(*) FROM members WHERE firm_id = %(f)s AND is_service AND active) AS service_accounts,
            (SELECT count(DISTINCT member_id) FROM auth_sessions WHERE firm_id = %(f)s AND created_at > now() - interval '24 hours') AS signed_in_24h,
            (SELECT count(*) FROM api_keys WHERE firm_id = %(f)s AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now())) AS live_keys""",
                  {"f": firm_id})
    return {
        "firm": dict(firm),
        "profile": dict(profile),
        "domains": domains,
        "sign_in": {
            "sso": bool(sso),
            "sso_issuer": (own_idp or {}).get("issuer") or (sso.issuer if sso else None),
            "sso_is_firms_own": own_idp is not None,
            "password": bool(firm_setting(conn, firm_id, "auth.password_enabled")),
            "require_code": bool(firm_setting(conn, firm_id, "auth.require_mfa")),
            "idle_minutes": firm_setting(conn, firm_id, "session.idle_minutes"),
        },
        "directory": {
            "scim_url": settings.public_base_url.rstrip("/") + "/scim/v2",
            "connected": directory is not None,
            "last_used_at": (directory or {}).get("last_used_at"),
        },
        "counts": dict(counts),
    }


def _domains(firm_id: str) -> list[str]:
    """The firm's sign-in domains. Only the sign-in login may read the domain table (it is what routes a sign-in
    to a firm), so it is asked, for this firm only."""
    from app.db.connection import connect

    with connect("auth") as conn:
        return [r["domain"] for r in conn.execute("SELECT domain FROM firm_domains WHERE firm_id = %s ORDER BY domain", (firm_id,))]


def update_profile(conn, actor: str | None, *, name: str, descriptor: str | None, office: str | None) -> dict[str, Any]:
    """The firm's name and description as the app shows them. (Its short name and domains are the operator's.)"""
    access.require_permission(conn, actor, "settings.manage")
    name = " ".join((name or "").split())
    if not 2 <= len(name) <= 120:
        raise access.AccessError(422, "Give the firm a name of 2 to 120 characters")
    descriptor = (" ".join((descriptor or "").split()) or None)
    office = (" ".join((office or "").split()) or None)
    if descriptor and len(descriptor) > 200 or office and len(office) > 120:
        raise access.AccessError(422, "The description is at most 200 characters, the office at most 120")
    before = _one(conn, "SELECT name, descriptor, office FROM firm_profile WHERE firm_id = current_firm_id()")
    if before is None:
        raise access.AccessError(404, "The firm has no profile yet")
    conn.execute("UPDATE firm_profile SET name = %s, descriptor = %s, office = %s WHERE firm_id = current_firm_id()",
                 (name, descriptor, office))
    conn.commit()
    after = {"name": name, "descriptor": descriptor, "office": office}
    audit.record("admin.organization.profile", member_id=actor, detail={"before": dict(before), "after": after})
    return after


def person_sign_in(conn, actor: str | None, member_id: str) -> dict[str, Any]:
    """How one person signs in, for the administrator helping them: never a secret, only the state."""
    access.require_permission(conn, actor, "users.manage")
    person = _one(conn, "SELECT member_id, name, email, active, is_service FROM members WHERE member_id = %s", (member_id,))
    if person is None:
        raise access.AccessError(404, "Person not found")
    cred = _one(conn, "SELECT password_set_at, failed_count, locked_until FROM member_credentials WHERE member_id = %s", (member_id,))
    totp = _one(conn, "SELECT confirmed_at FROM member_totp WHERE member_id = %s", (member_id,))
    codes = _one(conn, "SELECT count(*) FILTER (WHERE used_at IS NULL) AS left FROM member_recovery_codes WHERE member_id = %s", (member_id,))
    identities = [dict(r) for r in conn.execute(
        "SELECT issuer, email_at_link, linked_at, last_seen_at FROM member_identities WHERE member_id = %s ORDER BY linked_at", (member_id,))]
    sessions = _one(conn, """SELECT count(*) FILTER (WHERE revoked_at IS NULL AND expires_at > now()) AS live,
                                    count(*) FILTER (WHERE revoked_at IS NULL AND expires_at > now() AND kind = 'addin') AS addin,
                                    max(created_at) AS last_sign_in FROM auth_sessions WHERE member_id = %s""", (member_id,))
    keys = _one(conn, "SELECT count(*) AS live FROM api_keys WHERE member_id = %s AND revoked_at IS NULL"
                      " AND (expires_at IS NULL OR expires_at > now())", (member_id,))
    pending_link = _one(conn, "SELECT purpose, expires_at FROM password_tokens WHERE member_id = %s AND used_at IS NULL"
                              " AND expires_at > now() ORDER BY created_at DESC LIMIT 1", (member_id,))
    return {
        "member_id": person["member_id"], "name": person["name"], "email": person["email"], "active": person["active"],
        "is_service": person["is_service"],
        "password": {"set": cred is not None, "set_at": (cred or {}).get("password_set_at"),
                     "locked_until": (cred or {}).get("locked_until"), "failed_attempts": (cred or {}).get("failed_count", 0)},
        "authenticator": {"set_up": bool(totp and totp["confirmed_at"]), "since": (totp or {}).get("confirmed_at"),
                          "recovery_codes_left": (codes or {}).get("left", 0)},
        "sso": identities,
        "sessions": {"live": sessions["live"], "addin": sessions["addin"], "last_sign_in": sessions["last_sign_in"]},
        "keys": {"live": keys["live"]},
        "pending_link": dict(pending_link) if pending_link else None,
    }
