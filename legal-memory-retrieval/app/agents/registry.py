"""The firm's register of agents, and connecting an agent to act for a person (plan 34 §4, G9/G10).

Registering, suspending, resuming and retiring an agent need ``agents.manage``. Any active person may connect an
active agent to act for them: that makes a key with the single scope ``agent``, bound to the agent, held by that
person, and the secret is shown once. The agent can then never be more than that person. Retiring an agent withdraws
its pending proposals and revokes its keys; suspending it stops every key at once and keeps proposals waiting.

Attribution names the agent a key was made for. Who actually runs the key is the holder's responsibility, as with any
key; the firm can see and revoke every agent key under Settings → Keys.
"""
from __future__ import annotations

import uuid
from typing import Any

from app import access
from app.agents import AgentError, kinds
from app.audit import events as audit

PERMISSION = "agents.manage"
STATUSES = ("active", "suspended", "retired")
_FIELDS = ("agent_id", "name", "description", "owner_member_id", "status", "status_reason", "allowed_actions", "matter_ids",
           "daily_calls", "daily_proposals", "daily_proposals_per_person", "created_by", "created_at", "updated_at", "row_version")
# The daily caps (plan 35 C3): field -> (lowest, highest).
CAPS = {"daily_calls": (100, 100_000), "daily_proposals": (1, 5000), "daily_proposals_per_person": (1, 5000)}


def _manager(conn, actor: str | None) -> None:
    if actor is None or not access.has_permission(conn, actor, PERMISSION):
        raise AgentError(403, "not_allowed", "Registering and switching off agents needs the 'Manage agents' permission")


def _clean_actions(value: Any) -> list[str]:
    if value is None:
        return list(kinds.LOW_RISK)
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise AgentError(422, "payload_invalid", "allowed_actions is a list of kinds", field="allowed_actions")
    for v in value:
        kinds.get(v)
    return sorted(set(value))


def _clean_matters(conn, value: Any) -> list[str] | None:
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value) or len(value) > 200:
        raise AgentError(422, "payload_invalid", "matter_ids is a list of up to 200 matter ids, or null for any", field="matter_ids")
    found = {r["matter_id"] for r in conn.execute("SELECT matter_id FROM matters WHERE matter_id = ANY(%s)", (value,)).fetchall()}
    missing = sorted(set(value) - found)
    if missing:
        raise AgentError(422, "payload_invalid", f"No such matter: {missing[0]}", field="matter_ids")
    return sorted(found)


def _row(conn, agent_id: str) -> dict | None:
    return conn.execute(f"SELECT {', '.join(_FIELDS)} FROM agents WHERE agent_id = %s AND firm_id = current_firm_id()", (agent_id,)).fetchone()


def _public(row: dict, *, connected: bool | None = None) -> dict:
    out = dict(row)
    if connected is not None:
        out["connected"] = connected
    return out


def register(conn, actor: str | None, data: dict) -> dict:
    _manager(conn, actor)
    name = " ".join(str(data.get("name") or "").split())
    if not 1 <= len(name) <= 80:
        raise AgentError(422, "payload_invalid", "Give the agent a name of 1 to 80 characters", field="name")
    description = str(data.get("description") or "").strip()[:1000]
    owner = data.get("owner_member_id") or actor
    if not conn.execute("SELECT 1 FROM members WHERE member_id = %s AND active AND NOT coalesce(is_service, false)", (owner,)).fetchone():
        raise AgentError(422, "payload_invalid", "The owner must be an active person in the firm", field="owner_member_id")
    if conn.execute("SELECT 1 FROM agents WHERE firm_id = current_firm_id() AND lower(btrim(name)) = lower(%s)", (name,)).fetchone():
        raise AgentError(409, "name_taken", "An agent with that name is already registered")
    agent_id = f"AGT-{uuid.uuid4().hex[:10].upper()}"
    conn.execute("""INSERT INTO agents (agent_id, name, description, owner_member_id, allowed_actions, matter_ids, created_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                 (agent_id, name, description, owner, _clean_actions(data.get("allowed_actions")), _clean_matters(conn, data.get("matter_ids")), actor))
    conn.commit()
    row = _row(conn, agent_id)
    audit.record("agent.register", member_id=actor, object_type="agent", object_id=agent_id,
                 detail={"name": name, "allowed_actions": row["allowed_actions"], "matter_ids": row["matter_ids"]})
    return _public(row)


def update(conn, actor: str | None, agent_id: str, data: dict, row_version: int | None) -> dict:
    _manager(conn, actor)
    row = _row(conn, agent_id)
    if row is None:
        raise AgentError(404, "agent_not_found", "No such agent")
    if row_version is None or row_version != row["row_version"]:
        raise AgentError(409, "stale_version", "The agent changed since you loaded it; reload and try again")
    if row["status"] == "retired":
        raise AgentError(409, "agent_retired", "A retired agent cannot be changed; register a new one")
    sets: dict[str, Any] = {}
    if "status" in data:
        if data["status"] not in STATUSES:
            raise AgentError(422, "payload_invalid", f"status is one of {', '.join(STATUSES)}", field="status")
        sets["status"] = data["status"]
        sets["status_reason"] = str(data.get("reason") or "").strip()[:500] or None
        if data["status"] != "active" and not sets["status_reason"]:
            raise AgentError(422, "reason_required", "Say why the agent is being switched off", field="reason")
    if "allowed_actions" in data:
        sets["allowed_actions"] = _clean_actions(data["allowed_actions"])
    if "matter_ids" in data:
        sets["matter_ids"] = _clean_matters(conn, data["matter_ids"])
    if "description" in data:
        sets["description"] = str(data.get("description") or "").strip()[:1000]
    for cap, (low, high) in CAPS.items():
        if cap in data:
            v = data[cap]
            if not isinstance(v, int) or isinstance(v, bool) or not low <= v <= high:
                raise AgentError(422, "payload_invalid", f"{cap} is a whole number from {low} to {high}", field=cap)
            sets[cap] = v
    per, total = sets.get("daily_proposals_per_person", row["daily_proposals_per_person"]), sets.get("daily_proposals", row["daily_proposals"])
    if per > total:
        raise AgentError(422, "payload_invalid", "The cap per person cannot be above the agent's daily cap", field="daily_proposals_per_person")
    if not sets:
        return _public(row)
    assign = ", ".join(f"{k} = %({k})s" for k in sets)
    conn.execute(f"UPDATE agents SET {assign}, updated_at = now(), row_version = row_version + 1 WHERE agent_id = %(id)s", {**sets, "id": agent_id})
    withdrawn = revoked = 0
    if sets.get("status") == "retired":
        withdrawn = conn.execute("""UPDATE agent_proposals SET status = 'withdrawn', error_code = 'agent_retired', updated_at = now(),
                                     row_version = row_version + 1 WHERE agent_id = %s AND status = 'pending'""", (agent_id,)).rowcount
        revoked = conn.execute("UPDATE api_keys SET revoked_at = now(), revoked_by = %s WHERE agent_id = %s AND revoked_at IS NULL",
                               (actor, agent_id)).rowcount
        from app.agents import oauth

        oauth.revoke_clients_of(conn, actor, agent_id)
    if sets.get("status") == "suspended":
        # Switching an agent off ends its desktop sign-ins for good; resuming it does not bring them back (F1, I7).
        from app.agents import oauth_door

        oauth_door.kill_families(conn, "agent_suspended", agent_id=agent_id)
    conn.commit()
    audit.record("agent.update", member_id=actor, object_type="agent", object_id=agent_id,
                 detail={**{k: v for k, v in sets.items()}, "proposals_withdrawn": withdrawn, "keys_revoked": revoked})
    return _public(_row(conn, agent_id))


def list_agents(conn, actor: str | None) -> list[dict]:
    """Managers see the whole register; everyone else sees active agents (to connect one) and those they connected."""
    manager = actor is not None and access.has_permission(conn, actor, PERMISSION)
    rows = conn.execute(
        f"""SELECT {', '.join('a.' + f for f in _FIELDS)},
                   EXISTS (SELECT 1 FROM api_keys k WHERE k.agent_id = a.agent_id AND k.member_id = %(me)s AND k.revoked_at IS NULL
                           AND (k.expires_at IS NULL OR k.expires_at > now())) AS connected
              FROM agents a WHERE a.firm_id = current_firm_id() ORDER BY lower(a.name)""", {"me": actor}).fetchall()
    out = []
    for r in rows:
        if manager or r["status"] == "active" or r["connected"]:
            item = dict(r)
            if not manager:
                item.pop("matter_ids", None)          # which matters an agent is limited to is the firm's business
            out.append(item)
    return out


def connect(conn, actor: str | None, agent_id: str, *, label: str | None = None, expires_in_days: int | None = 90) -> dict:
    """A key for this agent to act for ``actor``. The secret is in the reply once and never again."""
    from app.auth import keys

    if actor is None:
        raise AgentError(403, "not_allowed", "Sign in to connect an agent")
    me = conn.execute("SELECT active, coalesce(is_service, false) AS is_service FROM members WHERE member_id = %s", (actor,)).fetchone()
    if not me or not me["active"] or me["is_service"]:
        raise AgentError(403, "not_allowed", "Only a person can connect an agent to act for them")
    if not keys._personal_keys_allowed(conn):
        raise AgentError(403, "not_allowed", "This firm does not allow personal keys; ask its administrator")
    row = _row(conn, agent_id)
    if row is None or row["status"] == "retired":
        raise AgentError(404, "agent_not_found", "No such agent")
    if row["status"] != "active":
        raise AgentError(409, "agent_suspended", "This agent is suspended; it cannot be connected until it is resumed")
    try:
        expires = keys._expiry(expires_in_days)
        made = keys._insert(conn, member_id=actor, label=keys._clean_label(label or f"{row['name']} (agent)"), kind="person",
                            scopes=["agent"], expires_at=expires, created_by=actor, agent_id=agent_id)
    except keys.KeyError_ as exc:
        raise AgentError(exc.status, "payload_invalid", exc.detail) from exc
    conn.commit()
    audit.record("agent.connect", member_id=actor, object_type="agent", object_id=agent_id, detail={"key_id": made["key_id"]})
    return {"agent_id": agent_id, "agent_name": row["name"], "key_id": made["key_id"], "secret": made["secret"], "prefix": made["prefix"],
            "expires_at": made["expires_at"], "scopes": ["agent"]}


# ── a matter closed to agents (G18) ──────────────────────────────────────────

def matter_policy(conn, actor: str | None, matter_id: str) -> dict:
    """Whether agents may read and propose on this matter, and whether the caller may change that."""
    if actor is None or not access.can_see_matter(conn, actor, matter_id) or access.matter_level(conn, actor, matter_id, frozen_ok=True) == "none":
        raise AgentError(404, "matter_not_found", "Matter not found or access denied")
    row = conn.execute("SELECT agents_allowed FROM matters WHERE matter_id = %s", (matter_id,)).fetchone()
    waiting = conn.execute("SELECT count(*) AS n FROM agent_proposals WHERE matter_id = %s AND status = 'pending'", (matter_id,)).fetchone()["n"]
    return {"matter_id": matter_id, "agents_allowed": bool(row["agents_allowed"]), "may_change": access.manages_access(conn, actor, matter_id),
            "pending_proposals": waiting}


def set_matter_policy(conn, actor: str | None, matter_id: str, allowed: Any, reason: str | None) -> dict:
    """Close a matter to agents (a client's guidelines forbid AI on its work), or open it again. Closing withdraws
    what agents proposed on it; it needs a reason, which goes into the audit trail."""
    current = matter_policy(conn, actor, matter_id)
    if not current["may_change"]:
        raise AgentError(403, "not_allowed", "Only someone who manages this matter's access can change whether agents may use it")
    if not isinstance(allowed, bool):
        raise AgentError(422, "payload_invalid", "allowed is true or false", field="allowed")
    reason = (reason or "").strip()[:500]
    if not allowed and len(reason) < 3:
        raise AgentError(422, "reason_required", "Say why agents may not use this matter (for example, the client's guidelines)", field="reason")
    if allowed == current["agents_allowed"]:
        return current
    conn.execute("UPDATE matters SET agents_allowed = %s WHERE matter_id = %s", (allowed, matter_id))
    withdrawn = 0
    if not allowed:
        withdrawn = conn.execute("""UPDATE agent_proposals SET status = 'withdrawn', error_code = 'agent_not_allowed_on_matter', updated_at = now(),
                                     row_version = row_version + 1 WHERE matter_id = %s AND status = 'pending'""", (matter_id,)).rowcount
    conn.commit()
    audit.record("matter.agents_allowed", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"allowed": allowed, "reason": reason or None, "proposals_withdrawn": withdrawn})
    return matter_policy(conn, actor, matter_id)
