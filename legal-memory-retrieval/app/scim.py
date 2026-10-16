"""Directory provisioning: the subset of SCIM 2.0 (RFC 7643, RFC 7644) that Entra ID, Okta and Google need (plan 25 S5).

The firm's directory holds a key with the ``scim`` scope, on a service account whose role carries ``scim.manage``.
It creates people, changes their name, email and title, deactivates and reactivates them, and keeps groups (our
teams) and their membership in step. A team can give firm roles to its members (``team_role_grants``), so moving
someone between directory groups changes what they may do. Deactivating someone ends their sessions and keys at
once and keeps their history; they are never deleted.

Everything runs as a request, so row-level security keeps the directory inside its own firm.
"""
from __future__ import annotations

import re
import uuid
from typing import Any

from app import access
from app.audit import events as audit
from app.config import settings

USER = "urn:ietf:params:scim:schemas:core:2.0:User"
GROUP = "urn:ietf:params:scim:schemas:core:2.0:Group"
LIST = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
ERROR = "urn:ietf:params:scim:api:messages:2.0:Error"
PERMISSION = "scim.manage"
DEFAULT_ROLE = "read_only"
MAX_PAGE = 200


class ScimError(Exception):
    def __init__(self, status: int, detail: str, scim_type: str | None = None):
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.scim_type = scim_type

    def body(self) -> dict[str, Any]:
        out: dict[str, Any] = {"schemas": [ERROR], "status": str(self.status), "detail": self.detail}
        if self.scim_type:
            out["scimType"] = self.scim_type
        return out


def _base() -> str:
    return settings.public_base_url.rstrip("/") + "/scim/v2"


def _may(conn, actor: str | None) -> None:
    if not access.has_permission(conn, actor, PERMISSION):
        raise ScimError(403, "This key may not provision the directory")


# ── filters (only `attr eq "value"`, which is what directories send) ─────────

_EQ = re.compile(r'^\s*([A-Za-z.]+)\s+eq\s+"((?:[^"\\]|\\.)*)"\s*$', re.I)


def _filter(expr: str | None, allowed: dict[str, str]) -> tuple[str, str] | None:
    if not expr:
        return None
    m = _EQ.match(expr)
    if not m or m.group(1).lower() not in allowed:
        raise ScimError(400, f"Unsupported filter: {expr}", "invalidFilter")
    return allowed[m.group(1).lower()], m.group(2).replace('\\"', '"')


def _page(start_index: int | None, count: int | None) -> tuple[int, int]:
    start = max(1, int(start_index or 1))
    n = min(MAX_PAGE, max(0, int(count if count is not None else 100)))
    return start, n


def _list(resources: list[dict], total: int, start: int) -> dict[str, Any]:
    return {"schemas": [LIST], "totalResults": total, "startIndex": start, "itemsPerPage": len(resources), "Resources": resources}


# ── people ───────────────────────────────────────────────────────────────────

_USER_COLS = "m.member_id, m.name, m.email, m.role, m.active, m.scim_external_id, m.is_service"


def _user(row: dict) -> dict[str, Any]:
    out = {
        "schemas": [USER],
        "id": row["member_id"],
        "userName": row["email"] or row["member_id"],
        "name": {"formatted": row["name"]},
        "displayName": row["name"],
        "active": bool(row["active"]),
        "emails": [{"value": row["email"], "type": "work", "primary": True}] if row["email"] else [],
        "meta": {"resourceType": "User", "location": f"{_base()}/Users/{row['member_id']}"},
    }
    if row.get("role"):
        out["title"] = row["role"]
    if row.get("scim_external_id"):
        out["externalId"] = row["scim_external_id"]
    return out


def _user_row(conn, member_id: str) -> dict:
    row = conn.execute(f"SELECT {_USER_COLS} FROM members m WHERE m.member_id = %s AND NOT m.is_service", (member_id,)).fetchone()
    if row is None:
        raise ScimError(404, f"User {member_id} not found")
    return row


def list_users(conn, actor: str | None, *, filter_: str | None = None, start_index: int | None = None, count: int | None = None) -> dict:
    _may(conn, actor)
    where, params = ["NOT m.is_service"], []
    f = _filter(filter_, {"username": "lower(m.email)", "externalid": "m.scim_external_id", "emails.value": "lower(m.email)",
                          "id": "m.member_id"})
    if f:
        col, value = f
        where.append(f"{col} = %s")
        params.append(value.lower() if col.startswith("lower(") else value)
    start, n = _page(start_index, count)
    total = conn.execute(f"SELECT count(*) AS n FROM members m WHERE {' AND '.join(where)}", params).fetchone()["n"]
    rows = conn.execute(f"SELECT {_USER_COLS} FROM members m WHERE {' AND '.join(where)} ORDER BY m.member_id OFFSET %s LIMIT %s",
                        [*params, start - 1, n]).fetchall()
    return _list([_user(r) for r in rows], total, start)


def get_user(conn, actor: str | None, member_id: str) -> dict:
    _may(conn, actor)
    return _user(_user_row(conn, member_id))


def _fields_from(body: dict) -> dict[str, Any]:
    """Our columns from a SCIM user (whole or partial)."""
    out: dict[str, Any] = {}
    if "userName" in body:
        out["email"] = str(body["userName"]).strip().lower()
    emails = body.get("emails")
    if isinstance(emails, list) and emails:
        primary = next((e for e in emails if isinstance(e, dict) and e.get("primary")), emails[0])
        if isinstance(primary, dict) and primary.get("value"):
            out.setdefault("email", str(primary["value"]).strip().lower())
    parts = body.get("name") if isinstance(body.get("name"), dict) else {}
    name = body.get("displayName") or parts.get("formatted") or " ".join(p for p in (parts.get("givenName"), parts.get("familyName")) if p)
    if name:
        out["name"] = " ".join(str(name).split())[:120]
    if "title" in body:
        out["role"] = (str(body["title"] or "").strip() or "Member")[:120]
    if "externalId" in body:
        out["scim_external_id"] = str(body["externalId"])[:200] if body["externalId"] else None
    if "active" in body:
        out["active"] = _bool(body["active"])
    return out


def _bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return bool(value)


def create_user(conn, actor: str | None, body: dict) -> dict:
    _may(conn, actor)
    fields = _fields_from(body)
    email = fields.get("email")
    if not email or "@" not in email:
        raise ScimError(400, "userName must be the person's email address", "invalidValue")
    if conn.execute("SELECT 1 FROM members WHERE lower(email) = %s", (email,)).fetchone():
        raise ScimError(409, f"A person with {email} already exists", "uniqueness")
    n = conn.execute("SELECT nextval('member_id_seq') AS n").fetchone()["n"]
    member_id = f"MEM-{n:05d}"
    conn.execute("""INSERT INTO members (member_id, name, role, email, is_lawyer, active, scim_external_id)
                    VALUES (%s, %s, %s, %s, false, %s, %s)""",
                 (member_id, fields.get("name") or email.split("@")[0], fields.get("role") or "Member", email,
                  fields.get("active", True), fields.get("scim_external_id")))
    conn.execute("INSERT INTO member_roles (member_id, role_key, granted_by) VALUES (%s, %s, 'directory') ON CONFLICT DO NOTHING",
                 (member_id, DEFAULT_ROLE))
    conn.commit()
    audit.record("person.create", member_id=actor, object_type="member", object_id=member_id, detail={"via": "directory", "email": email})
    return _user(_user_row(conn, member_id))


def _apply_user(conn, actor: str | None, member_id: str, fields: dict[str, Any]) -> dict:
    row = _user_row(conn, member_id)
    active = fields.pop("active", None)
    if "email" in fields and fields["email"] != (row["email"] or "").lower():
        if conn.execute("SELECT 1 FROM members WHERE lower(email) = %s AND member_id <> %s", (fields["email"], member_id)).fetchone():
            raise ScimError(409, f"Another person already has {fields['email']}", "uniqueness")
    if fields:
        cols = ", ".join(f"{k} = %s" for k in fields)
        conn.execute(f"UPDATE members SET {cols} WHERE member_id = %s", (*fields.values(), member_id))
        conn.commit()
        audit.record("person.update", member_id=actor, object_type="member", object_id=member_id,
                     detail={"via": "directory", "fields": sorted(fields)})
    if active is not None and active != bool(row["active"]):
        _set_active(conn, actor, member_id, active)
    return _user(_user_row(conn, member_id))


def replace_user(conn, actor: str | None, member_id: str, body: dict) -> dict:
    _may(conn, actor)
    fields = _fields_from(body)
    fields.setdefault("active", True)  # a PUT that leaves out active means active (RFC 7643 default)
    return _apply_user(conn, actor, member_id, fields)


def patch_user(conn, actor: str | None, member_id: str, body: dict) -> dict:
    _may(conn, actor)
    fields: dict[str, Any] = {}
    for op in _operations(body):
        kind, path, value = op
        if kind == "remove":
            if path in ("title",):
                fields["role"] = "Member"
            continue
        if path is None:
            if not isinstance(value, dict):
                raise ScimError(400, "A replace without a path needs an object", "invalidValue")
            fields.update(_fields_from(value))
            continue
        p = path.lower()
        if p == "active":
            fields["active"] = _bool(value)
        elif p in ("username", 'emails[type eq "work"].value', "emails"):
            fields.update(_fields_from({"userName": value} if not isinstance(value, list) else {"emails": value}))
        elif p in ("displayname", "name.formatted"):
            fields.update(_fields_from({"displayName": value}))
        elif p in ("name.givenname", "name.familyname"):
            continue  # the formatted name or displayName carries the whole name
        elif p == "title":
            fields.update(_fields_from({"title": value}))
        elif p == "externalid":
            fields.update(_fields_from({"externalId": value}))
        else:
            continue  # attributes we do not keep are accepted and ignored, as SCIM allows
    return _apply_user(conn, actor, member_id, fields)


def _set_active(conn, actor: str | None, member_id: str, active: bool) -> None:
    """Deactivation removes access at once: sessions and keys end; nothing about the person is deleted."""
    from app.auth.deps import forget_active
    from app.firm import emit

    if active:
        conn.execute("UPDATE members SET active = true, deactivated_at = NULL, deactivated_by = NULL WHERE member_id = %s", (member_id,))
    else:
        conn.execute("UPDATE members SET active = false, deactivated_at = now(), deactivated_by = %s WHERE member_id = %s", (actor, member_id))
        conn.execute("UPDATE api_keys SET revoked_at = now(), revoked_by = %s WHERE member_id = %s AND revoked_at IS NULL", (actor, member_id))
        conn.execute("UPDATE auth_sessions SET revoked_at = now() WHERE member_id = %s AND revoked_at IS NULL", (member_id,))
    emit(conn, "person.updated", "member", member_id, actor=actor, payload={"active": active})
    conn.commit()
    forget_active(member_id)
    audit.record("person.reactivate" if active else "person.deactivate", member_id=actor, object_type="member", object_id=member_id,
                 detail={"via": "directory"})


def delete_user(conn, actor: str | None, member_id: str) -> None:
    """The directory removed someone: they are deactivated, never deleted (their work and history stay)."""
    _may(conn, actor)
    row = _user_row(conn, member_id)
    if row["active"]:
        _set_active(conn, actor, member_id, False)
    conn.execute("DELETE FROM team_members WHERE member_id = %s AND team_id IN (SELECT team_id FROM teams WHERE external_group_id IS NOT NULL)",
                 (member_id,))
    conn.commit()
    sync_team_roles(conn, member_id)


# ── groups (teams) ───────────────────────────────────────────────────────────

def _group(conn, row: dict, *, with_members: bool = True) -> dict[str, Any]:
    out = {"schemas": [GROUP], "id": row["team_id"], "displayName": row["name"],
           "meta": {"resourceType": "Group", "location": f"{_base()}/Groups/{row['team_id']}"}}
    if row.get("external_group_id") and row["external_group_id"] != row["team_id"]:
        out["externalId"] = row["external_group_id"]
    if with_members:
        out["members"] = [{"value": m["member_id"], "display": m["name"], "$ref": f"{_base()}/Users/{m['member_id']}"}
                          for m in conn.execute("""SELECT tm.member_id, m.name FROM team_members tm JOIN members m USING (member_id)
                                                   WHERE tm.team_id = %s ORDER BY tm.member_id""", (row["team_id"],)).fetchall()]
    return out


def _team_row(conn, team_id: str) -> dict:
    row = conn.execute("SELECT team_id, name, external_group_id FROM teams WHERE team_id = %s AND external_group_id IS NOT NULL",
                       (team_id,)).fetchone()
    if row is None:
        raise ScimError(404, f"Group {team_id} not found")
    return row


def list_groups(conn, actor: str | None, *, filter_: str | None = None, start_index: int | None = None, count: int | None = None,
                excluded: str | None = None) -> dict:
    _may(conn, actor)
    where, params = ["external_group_id IS NOT NULL"], []
    f = _filter(filter_, {"displayname": "name", "externalid": "external_group_id", "id": "team_id"})
    if f:
        where.append(f"{f[0]} = %s")
        params.append(f[1])
    start, n = _page(start_index, count)
    total = conn.execute(f"SELECT count(*) AS n FROM teams WHERE {' AND '.join(where)}", params).fetchone()["n"]
    rows = conn.execute(f"SELECT team_id, name, external_group_id FROM teams WHERE {' AND '.join(where)} ORDER BY team_id OFFSET %s LIMIT %s",
                        [*params, start - 1, n]).fetchall()
    with_members = "members" not in (excluded or "")
    return _list([_group(conn, r, with_members=with_members) for r in rows], total, start)


def get_group(conn, actor: str | None, team_id: str) -> dict:
    _may(conn, actor)
    return _group(conn, _team_row(conn, team_id))


def _member_ids(value: Any) -> list[str]:
    items = value if isinstance(value, list) else [value]
    return [str(i["value"]) if isinstance(i, dict) else str(i) for i in items if i]


def _set_membership(conn, actor: str | None, team_id: str, *, add: list[str] = (), remove: list[str] = (),
                    replace: list[str] | None = None) -> None:
    touched: set[str] = set()
    if replace is not None:
        current = {r["member_id"] for r in conn.execute("SELECT member_id FROM team_members WHERE team_id = %s", (team_id,))}
        add, remove = sorted(set(replace) - current), sorted(current - set(replace))
    for mid in add:
        if conn.execute("SELECT 1 FROM members WHERE member_id = %s AND NOT is_service", (mid,)).fetchone() is None:
            raise ScimError(400, f"No user {mid}", "invalidValue")
        conn.execute("INSERT INTO team_members (team_id, member_id, added_by) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (team_id, mid, actor))
        touched.add(mid)
    for mid in remove:
        conn.execute("DELETE FROM team_members WHERE team_id = %s AND member_id = %s", (team_id, mid))
        touched.add(mid)
    conn.commit()
    for mid in sorted(touched):
        sync_team_roles(conn, mid)
    if touched:
        audit.record("admin.team.members", member_id=actor, object_type="team", object_id=team_id,
                     detail={"via": "directory", "added": sorted(set(add)), "removed": sorted(set(remove))})


def create_group(conn, actor: str | None, body: dict) -> dict:
    _may(conn, actor)
    name = " ".join(str(body.get("displayName") or "").split())[:120]
    if len(name) < 2:
        raise ScimError(400, "displayName is required", "invalidValue")
    if conn.execute("SELECT 1 FROM teams WHERE lower(name) = lower(%s)", (name,)).fetchone():
        raise ScimError(409, f"A team called {name} already exists", "uniqueness")
    team_id = f"TEAM-{uuid.uuid4().hex[:10].upper()}"
    conn.execute("""INSERT INTO teams (team_id, name, kind, description, external_group_id, created_by)
                    VALUES (%s, %s, 'custom', 'From the firm directory', %s, %s)""",
                 (team_id, name, str(body.get("externalId") or team_id)[:200], actor))
    conn.commit()
    audit.record("admin.team.create", member_id=actor, object_type="team", object_id=team_id, detail={"name": name, "via": "directory"})
    if body.get("members"):
        _set_membership(conn, actor, team_id, add=_member_ids(body["members"]))
    return _group(conn, _team_row(conn, team_id))


def replace_group(conn, actor: str | None, team_id: str, body: dict) -> dict:
    _may(conn, actor)
    row = _team_row(conn, team_id)
    name = " ".join(str(body.get("displayName") or row["name"]).split())[:120]
    if name != row["name"]:
        conn.execute("UPDATE teams SET name = %s, updated_at = now() WHERE team_id = %s", (name, team_id))
        conn.commit()
    _set_membership(conn, actor, team_id, replace=_member_ids(body.get("members") or []))
    return _group(conn, _team_row(conn, team_id))


_MEMBER_PATH = re.compile(r'^members\[value eq "([^"]+)"\]$', re.I)


def patch_group(conn, actor: str | None, team_id: str, body: dict) -> dict | None:
    _may(conn, actor)
    _team_row(conn, team_id)
    add: list[str] = []
    remove: list[str] = []
    for kind, path, value in _operations(body):
        p = (path or "").strip()
        if p.lower() == "members" or (not p and isinstance(value, dict) and "members" in value):
            ids = _member_ids(value["members"] if not p else value)
            if kind == "add":
                add += ids
            elif kind == "remove":
                remove += ids
            else:  # replace: the list is the whole membership
                _set_membership(conn, actor, team_id, replace=ids)
        elif (m := _MEMBER_PATH.match(p)) and kind == "remove":
            remove.append(m.group(1))
        elif p.lower() == "displayname" or (not p and isinstance(value, dict) and "displayName" in value):
            name = " ".join(str(value if p else value["displayName"]).split())[:120]
            conn.execute("UPDATE teams SET name = %s, updated_at = now() WHERE team_id = %s", (name, team_id))
            conn.commit()
    if add or remove:
        _set_membership(conn, actor, team_id, add=add, remove=remove)
    return _group(conn, _team_row(conn, team_id))


def delete_group(conn, actor: str | None, team_id: str) -> None:
    _may(conn, actor)
    _team_row(conn, team_id)
    members = [r["member_id"] for r in conn.execute("SELECT member_id FROM team_members WHERE team_id = %s", (team_id,))]
    in_use = conn.execute("SELECT count(*) AS n FROM matter_grants WHERE principal_type = 'team' AND principal_id = %s", (team_id,)).fetchone()["n"]
    if in_use:
        # Matters are shared with this team: keep the team (its access stays explicit) but empty it and detach it.
        conn.execute("DELETE FROM team_members WHERE team_id = %s", (team_id,))
        conn.execute("UPDATE teams SET external_group_id = NULL, description = 'Removed from the firm directory' WHERE team_id = %s", (team_id,))
    else:
        conn.execute("DELETE FROM teams WHERE team_id = %s", (team_id,))
    conn.commit()
    for mid in members:
        sync_team_roles(conn, mid)
    audit.record("admin.team.delete", member_id=actor, object_type="team", object_id=team_id,
                 detail={"via": "directory", "kept_for_matter_access": bool(in_use)})


# ── team roles ───────────────────────────────────────────────────────────────

def sync_team_roles(conn, member_id: str) -> None:
    """Give a person the roles their teams give, and take away team-given roles they no longer earn. A role given
    by hand is never taken away here."""
    wanted = {r["role_key"]: r["team_id"] for r in conn.execute(
        """SELECT DISTINCT ON (g.role_key) g.role_key, g.team_id FROM team_role_grants g
           JOIN team_members tm ON tm.team_id = g.team_id JOIN members m ON m.member_id = tm.member_id
           WHERE tm.member_id = %s AND m.active ORDER BY g.role_key, g.team_id""", (member_id,))}
    have = {r["role_key"]: r["granted_by"] for r in conn.execute("SELECT role_key, granted_by FROM member_roles WHERE member_id = %s", (member_id,))}
    for role, team in wanted.items():
        if role not in have:
            conn.execute("INSERT INTO member_roles (member_id, role_key, granted_by) VALUES (%s, %s, %s)", (member_id, role, f"team:{team}"))
    for role, by in have.items():
        if (by or "").startswith("team:") and role not in wanted:
            conn.execute("DELETE FROM member_roles WHERE member_id = %s AND role_key = %s", (member_id, role))
    conn.commit()


def set_team_roles(conn, actor: str | None, team_id: str, roles: list[str]) -> dict:
    """Admin: which firm roles membership of a team gives."""
    access.require_permission(conn, actor, "roles.manage")
    if conn.execute("SELECT 1 FROM teams WHERE team_id = %s", (team_id,)).fetchone() is None:
        raise ScimError(404, "Team not found")
    known = {r["role_key"] for r in conn.execute("SELECT role_key FROM firm_roles")}
    unknown = sorted(set(roles) - known)
    if unknown:
        raise ScimError(422, "Unknown roles: " + ", ".join(unknown))
    if "firm_admin" in roles:
        raise ScimError(422, "The administrator role is given to people by name, not through a team")
    conn.execute("DELETE FROM team_role_grants WHERE team_id = %s AND NOT (role_key = ANY(%s))", (team_id, roles))
    for r in roles:
        conn.execute("INSERT INTO team_role_grants (team_id, role_key, created_by) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (team_id, r, actor))
    conn.commit()
    for mid in [r["member_id"] for r in conn.execute("SELECT member_id FROM team_members WHERE team_id = %s", (team_id,))]:
        sync_team_roles(conn, mid)
    audit.record("admin.team.roles", member_id=actor, object_type="team", object_id=team_id, detail={"roles": sorted(roles)})
    return {"team_id": team_id, "roles": sorted(roles)}


def _operations(body: dict) -> list[tuple[str, str | None, Any]]:
    ops = body.get("Operations") or body.get("operations")
    if not isinstance(ops, list):
        raise ScimError(400, "A PATCH needs Operations", "invalidSyntax")
    out = []
    for op in ops:
        kind = str(op.get("op", "")).lower()
        if kind not in ("add", "replace", "remove"):
            raise ScimError(400, f"Unknown op {op.get('op')}", "invalidSyntax")
        out.append((kind, op.get("path"), op.get("value")))
    return out


# ── discovery ────────────────────────────────────────────────────────────────

def service_provider_config() -> dict:
    return {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
        "patch": {"supported": True}, "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
        "filter": {"supported": True, "maxResults": MAX_PAGE}, "changePassword": {"supported": False},
        "sort": {"supported": False}, "etag": {"supported": False},
        "authenticationSchemes": [{"type": "oauthbearertoken", "name": "Bearer key",
                                   "description": "A Precentis key with the scim scope, sent as Authorization: Bearer"}],
        "meta": {"resourceType": "ServiceProviderConfig", "location": f"{_base()}/ServiceProviderConfig"},
    }


def resource_types() -> dict:
    items = [{"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"], "id": n, "name": n, "endpoint": f"/{n}s",
              "schema": s, "meta": {"resourceType": "ResourceType", "location": f"{_base()}/ResourceTypes/{n}"}}
             for n, s in (("User", USER), ("Group", GROUP))]
    return _list(items, len(items), 1)
