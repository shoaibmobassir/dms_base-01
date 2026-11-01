"""Keys for programs (plan 25 S3).

A key is either a person's own (for their AI client or a script) or a program's,
held by a service account that exists only for it. A key acts as its holder and never as more: its scopes can only
narrow what the holder may do. Only a hash of the secret is stored; the secret is shown once, when it is made.

Scopes:
  full  everything the holder may do
  read  the same, but only reading (GET, HEAD, OPTIONS)
  mcp   the AI-client endpoint only
  context  the context API and the AI-client endpoint: an agent that finds, fetches and explains what its holder may use
  sync  the practice-system sync routes only (service accounts)

Keys made before this design (``pk_<scope>_…``, one scope each) keep working: their scope was carried into
``scopes`` by migration 20261017b.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.audit import events as audit

SCOPES = {
    "full": "Everything its holder may do",
    "read": "Read only",
    "mcp": "The AI-client endpoint only",
    "context": "AI agents: find, fetch and explain context (no editing)",
    "sync": "The practice-system sync only",
    "agent": "A registered AI agent acting for its holder: read context, propose changes for a person to approve (plan 34)",
}
PERSON_SCOPES = ("full", "read", "mcp", "context")
SERVICE_PURPOSES = {
    # purpose: (scope, role, what the account is called)
    "sync": ("sync", "integration", "Practice-system sync"),
}
SCOPE_PATHS = {"mcp": ("/api/mcp",), "context": ("/api/context/", "/api/mcp"), "agent": ("/api/context/", "/api/mcp", "/api/agent/"), "sync": ("/api/integrations/practice/",)}
READ_METHODS = {"GET", "HEAD", "OPTIONS"}
MAX_DAYS = 365
_TOUCH_EVERY = timedelta(minutes=1)


class KeyError_(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _sha(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass(frozen=True)
class Holder:
    key_id: str
    member_id: str
    kind: str
    scopes: tuple[str, ...]


def lookup(raw_key: str) -> Holder | None:
    """The live key for a secret, or None if no key has this secret. A key that exists but was revoked or has
    expired raises ``KeyError_(401)`` saying which, so its holder knows to make a new one (only someone holding
    the secret learns this). Database failures propagate."""
    from app.db.connection import connect

    now = datetime.now(UTC)
    with connect("auth") as conn:
        row = conn.execute(
            """SELECT key_id, member_id, kind, scopes, last_used_at, revoked_at, (expires_at IS NOT NULL AND expires_at <= %s) AS expired
               FROM api_keys WHERE key_hash = %s""", (now, _sha(raw_key))).fetchone()
        if row is None:
            return None
        if row["revoked_at"] or row["expired"]:
            raise KeyError_(401, "This API key has been revoked" if row["revoked_at"] else "This API key has expired")
        if row["last_used_at"] is None or now - row["last_used_at"] > _TOUCH_EVERY:
            conn.execute("UPDATE api_keys SET last_used_at = %s WHERE key_id = %s", (now, row["key_id"]))
            conn.commit()
    return Holder(key_id=row["key_id"], member_id=row["member_id"], kind=row["kind"], scopes=tuple(row["scopes"]))


def permits(holder: Holder, method: str, path: str) -> bool:
    """Whether any of the key's scopes covers this request."""
    for scope in holder.scopes:
        if scope == "full":
            return True
        if scope == "read" and (method.upper() in READ_METHODS or path.startswith("/api/mcp")):
            return True  # reading, and the AI-client endpoint (its search and fetch never write)
        if any(path.startswith(p) for p in SCOPE_PATHS.get(scope, ())):
            return True
    return False


def _access():
    from app import access

    return access


def _clean_label(label: str) -> str:
    label = " ".join((label or "").split())
    if not 2 <= len(label) <= 80:
        raise KeyError_(422, "Give the key a label of 2 to 80 characters, so you can tell it apart later")
    return label


def _expiry(days: int | None) -> datetime | None:
    if days is None:
        return None
    if not 1 <= int(days) <= MAX_DAYS:
        raise KeyError_(422, f"A key lasts 1 to {MAX_DAYS} days")
    return datetime.now(UTC) + timedelta(days=int(days))


def _insert(conn, *, member_id: str, label: str, kind: str, scopes: list[str], expires_at: datetime | None,
            created_by: str | None, agent_id: str | None = None, oauth_client_id: str | None = None) -> dict[str, Any]:
    secret = f"prc_{secrets.token_urlsafe(32)}"
    key_id = "KEY-" + secrets.token_hex(6).upper()
    conn.execute(
        """INSERT INTO api_keys (key_id, member_id, key_hash, label, kind, scopes, prefix, expires_at, created_by, agent_id, oauth_client_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (key_id, member_id, _sha(secret), label, kind, scopes, secret[:10], expires_at, created_by, agent_id, oauth_client_id))
    return {"key_id": key_id, "secret": secret, "label": label, "kind": kind, "scopes": scopes, "prefix": secret[:10],
            "expires_at": expires_at, "member_id": member_id, "agent_id": agent_id}


def _personal_keys_allowed(conn) -> bool:
    from app.firm import settings as firm_settings

    try:
        return bool(firm_settings.get(conn, "auth.personal_keys"))
    except Exception:  # noqa: BLE001 - setting not registered yet
        return True


def issue_own(conn, actor: str | None, *, label: str, scopes: list[str] | None = None, expires_in_days: int | None = 90) -> dict[str, Any]:
    """A key for the caller's own tools. It can do no more than the caller can."""
    if not actor:
        raise KeyError_(401, "Sign in to make a key")
    if not _personal_keys_allowed(conn):
        raise KeyError_(403, "The firm does not allow personal keys")
    wanted = sorted(set(scopes or ["full"]))
    if not wanted or any(s not in PERSON_SCOPES for s in wanted):
        raise KeyError_(422, "A personal key's scopes are: " + ", ".join(PERSON_SCOPES))
    made = _insert(conn, member_id=actor, label=_clean_label(label), kind="person", scopes=wanted,
                   expires_at=_expiry(expires_in_days), created_by=actor)
    conn.commit()
    audit.record("apikey.issue", member_id=actor, object_type="api_key", object_id=made["key_id"],
                 detail={"label": made["label"], "scopes": wanted, "kind": "person"})
    return made


def create_service_account(conn, actor: str | None, *, purpose: str, name: str | None = None,
                           expires_in_days: int | None = None) -> dict[str, Any]:
    """An account for another system, with its one key. It holds a role that changes nothing by hand, and its key
    works only on the routes made for that purpose."""
    access = _access()
    access.require_permission(conn, actor, "apikeys.manage")
    if purpose not in SERVICE_PURPOSES:
        raise KeyError_(422, "A service account is for: " + ", ".join(SERVICE_PURPOSES))
    scope, role, default_name = SERVICE_PURPOSES[purpose]
    name = " ".join((name or default_name).split())[:80]
    n = conn.execute("SELECT nextval('member_id_seq') AS n").fetchone()["n"]
    member_id = f"MEM-{n:05d}"
    conn.execute("""INSERT INTO members (member_id, name, role, is_lawyer, is_service) VALUES (%s, %s, 'Service account', false, true)""",
                 (member_id, name))
    conn.execute("INSERT INTO member_roles (member_id, role_key, granted_by) VALUES (%s, %s, %s)", (member_id, role, actor))
    made = _insert(conn, member_id=member_id, label=name, kind="service", scopes=[scope],
                   expires_at=_expiry(expires_in_days), created_by=actor)
    conn.commit()
    audit.record("apikey.service_account", member_id=actor, object_type="member", object_id=member_id,
                 detail={"purpose": purpose, "key_id": made["key_id"], "name": name})
    return made


def _key_row(conn, key_id: str) -> dict | None:
    return conn.execute("SELECT * FROM api_keys WHERE key_id = %s AND firm_id = current_firm_id()", (key_id,)).fetchone()


def _may_manage(conn, actor: str | None, row: dict) -> None:
    access = _access()
    if row["member_id"] == actor or access.has_permission(conn, actor, "apikeys.manage"):
        return
    raise KeyError_(404, "Key not found")


def revoke(conn, actor: str | None, key_id: str) -> dict[str, Any]:
    row = _key_row(conn, key_id)
    if row is None:
        raise KeyError_(404, "Key not found")
    _may_manage(conn, actor, row)
    conn.execute("UPDATE api_keys SET revoked_at = now(), revoked_by = %s WHERE key_id = %s AND revoked_at IS NULL", (actor, key_id))
    conn.commit()
    audit.record("apikey.revoke", member_id=actor, object_type="api_key", object_id=key_id, detail={"holder": row["member_id"]})
    return {"key_id": key_id, "revoked": True}


def rotate(conn, actor: str | None, key_id: str) -> dict[str, Any]:
    """A new secret for the same holder, label and scopes; the old one stops at once."""
    row = _key_row(conn, key_id)
    if row is None or row["revoked_at"] is not None:
        raise KeyError_(404, "Key not found")
    _may_manage(conn, actor, row)
    if row.get("kind") == "oauth":
        # A token from the OAuth exchange is short-lived and tied to its client; a new one comes from the exchange (plan 35 §R S5).
        raise KeyError_(409, "A token issued to an agent's OAuth client cannot be rotated; revoke it, and the client asks for a new one")
    conn.execute("UPDATE api_keys SET revoked_at = now(), revoked_by = %s WHERE key_id = %s", (actor, key_id))
    made = _insert(conn, member_id=row["member_id"], label=row["label"], kind=row["kind"], scopes=list(row["scopes"]),
                   expires_at=row["expires_at"], created_by=actor, agent_id=row.get("agent_id"))
    conn.commit()
    audit.record("apikey.rotate", member_id=actor, object_type="api_key", object_id=made["key_id"],
                 detail={"replaces": key_id, "holder": row["member_id"]})
    return made


def revoke_all_for(conn, actor: str | None, member_id: str) -> int:
    """Every live key of a person (they left, or were deprovisioned)."""
    n = conn.execute("UPDATE api_keys SET revoked_at = now(), revoked_by = %s WHERE member_id = %s AND revoked_at IS NULL",
                     (actor, member_id)).rowcount
    from app.agents import oauth_door

    oauth_door.kill_families(conn, "deprovisioned", member_id=member_id)          # their desktop sign-ins end (plan 35 F1)
    return n


_PUBLIC = ("key_id", "member_id", "label", "kind", "scopes", "prefix", "created_at", "created_by", "expires_at", "revoked_at",
           "last_used_at", "agent_id")


def list_keys(conn, actor: str | None, *, everyone: bool = False, include_revoked: bool = False) -> list[dict[str, Any]]:
    """The caller's keys, or (with apikeys.manage) every key in the firm. Secrets are never shown again."""
    if everyone:
        _access().require_permission(conn, actor, "apikeys.manage")
    # Filtered by firm as well as by row-level security (a development server running as the owner has none).
    # Short-lived tokens from the OAuth exchange are not listed as keys: they end within the hour (plan 35 C5).
    where = ["k.firm_id = current_firm_id()", "k.kind <> 'oauth'", "TRUE" if everyone else "k.member_id = %(me)s"]
    if not include_revoked:
        where.append("k.revoked_at IS NULL")
    rows = conn.execute(
        f"""SELECT {', '.join('k.' + c for c in _PUBLIC)}, m.name AS holder_name, m.is_service,
                   (k.expires_at IS NOT NULL AND k.expires_at <= now()) AS expired
            FROM api_keys k JOIN members m ON m.member_id = k.member_id
            WHERE {' AND '.join(where)} ORDER BY k.created_at DESC""", {"me": actor}).fetchall()
    return [dict(r) for r in rows]


_KEY_SHAPE = re.compile(r"^KEY-[0-9A-F]{6,16}$")


def valid_key_id(key_id: str) -> bool:
    return bool(_KEY_SHAPE.match(key_id or ""))


def issue(conn, member_id: str, *, scope: str, days: int | None, label: str = "", actor: str | None = None) -> dict[str, Any]:
    """An operator's key for a person or a program, any one scope (scripts and set-up; no permission check here:
    the caller is the operator). In the app, people use ``issue_own`` and administrators service accounts."""
    if scope not in SCOPES:
        raise KeyError_(422, "scope must be one of " + ", ".join(SCOPES))
    if scope == "agent":
        raise KeyError_(422, "An agent key is made by connecting a registered agent (app.agents.registry.connect)")
    made = _insert(conn, member_id=member_id, label=_clean_label(label or f"{scope} key"), kind="person", scopes=[scope],
                   expires_at=_expiry(days), created_by=actor)
    conn.commit()
    audit.record("apikey.issue", member_id=actor or member_id, object_type="api_key", object_id=made["key_id"],
                 detail={"holder": member_id, "scopes": [scope], "kind": "person", "by": "operator"})
    return {"key_id": made["key_id"], "key": made["secret"], "secret": made["secret"], "scope": scope,
            "label": made["label"], "expires_at": made["expires_at"].isoformat() if made["expires_at"] else None}
