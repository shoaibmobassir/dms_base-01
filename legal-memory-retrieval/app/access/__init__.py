"""Firm roles, teams and matter access (plan §5).

Source of truth: ``member_roles``/``role_permissions`` (what a person may
administer), ``teams``/``team_members``, and per matter ``matter_access``
(mode), ``matter_grants`` and ``matter_screens``. The ``permissions`` table that
every search and page query joins is compiled from these by the database
(``acl_compile_matter``), so a change here takes effect for retrieval, Ask the
Firm, the Assistant, documents and counts in the same transaction.

Admin roles never grant content access by themselves: a firm admin sees a
walled matter only through a grant, like anyone else.
"""
from __future__ import annotations

import contextvars

import uuid
from dataclasses import dataclass
from typing import Any

from app.audit import events as audit

LEVELS = ("none", "read", "edit", "manage")
MODES = ("open", "team", "restricted")


class AccessError(Exception):
    """A request the caller is not allowed to make (maps to 403/404/409)."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _rows(conn, sql: str, params: dict[str, Any] | tuple = ()) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        if cur.description is None:
            return []
        cols = [c.name for c in cur.description]
        return [r if isinstance(r, dict) else dict(zip(cols, r)) for r in cur.fetchall()]


def _one(conn, sql: str, params: dict[str, Any] | tuple = ()) -> dict | None:
    rows = _rows(conn, sql, params)
    return rows[0] if rows else None


# ── Roles and permissions ────────────────────────────────────────────────────

ALL = "*"


def member_permissions(conn, member_id: str | None) -> set[str]:
    """Permission keys for a member. ``None`` (dev mode, no identity) has all."""
    if member_id is None:
        return {ALL}
    rows = _rows(
        conn,
        """
        SELECT DISTINCT rp.permission FROM member_roles mr
        JOIN role_permissions rp ON rp.firm_id = mr.firm_id AND rp.role_key = mr.role_key
        WHERE mr.member_id = %s
        """,
        (member_id,),
    )
    return {r["permission"] for r in rows}


def has_permission(conn, member_id: str | None, permission: str) -> bool:
    perms = member_permissions(conn, member_id)
    return ALL in perms or permission in perms


def require_permission(conn, member_id: str | None, permission: str) -> None:
    if not has_permission(conn, member_id, permission):
        raise AccessError(403, f"Requires the '{permission}' permission")


def member_roles(conn, member_id: str) -> list[str]:
    return [r["role_key"] for r in _rows(conn, "SELECT role_key FROM member_roles WHERE member_id = %s ORDER BY role_key", (member_id,))]


def set_member_roles(conn, actor: str | None, member_id: str, roles: list[str]) -> list[str]:
    require_permission(conn, actor, "roles.manage")
    known = {r["role_key"] for r in _rows(conn, "SELECT role_key FROM firm_roles WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id)")}
    unknown = sorted(set(roles) - known)
    if unknown:
        raise AccessError(422, f"Unknown roles: {', '.join(unknown)}")
    if not _one(conn, "SELECT 1 AS ok FROM members WHERE member_id = %s", (member_id,)):
        raise AccessError(404, "Member not found")
    before = member_roles(conn, member_id)
    if actor == member_id and "firm_admin" in before and "firm_admin" not in roles:
        others = _one(conn, "SELECT count(*) AS n FROM member_roles WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND role_key = 'firm_admin' AND member_id <> %s", (member_id,))
        if not others or others["n"] == 0:
            raise AccessError(409, "You are the last firm administrator; assign another first")
    conn.execute("DELETE FROM member_roles WHERE member_id = %s AND NOT (role_key = ANY(%s))", (member_id, roles))
    for role in roles:
        conn.execute(
            "INSERT INTO member_roles (member_id, role_key, granted_by) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
            (member_id, role, actor),
        )
    after = member_roles(conn, member_id)
    audit.record_in(conn, "admin.roles.set", member_id=actor, object_type="member", object_id=member_id,
                    detail={"before": before, "after": after})
    conn.commit()
    return after


# ── Matter level ─────────────────────────────────────────────────────────────

def can_see_matter(conn, member_id: str | None, matter_id: str) -> bool:
    from app.api.acl import ACL_CLAUSE

    row = _one(
        conn,
        f"""
        SELECT 1 AS ok FROM matters m LEFT JOIN permissions p ON p.matter_id = m.matter_id
        WHERE m.matter_id = %(matter_id)s AND {ACL_CLAUSE}
        """,
        {"matter_id": matter_id, "member_id": member_id},
    )
    return row is not None


FROZEN = ("Closed", "Archived")


def may_edit_content(conn, member_id: str | None) -> bool:
    """False for a read-only person: they hold roles, and none of them allows adding or changing content."""
    if member_id is None:
        return True
    perms = member_permissions(conn, member_id)
    if ALL in perms or "content.edit" in perms:
        return True
    return not _one(conn, "SELECT 1 AS ok FROM member_roles WHERE member_id = %s", (member_id,))  # no roles at all: not restricted


def manages_access(conn, member_id: str | None, matter_id: str) -> bool:
    """May this person change who can see the matter? Its managers (also once it is closed), and Risk for any matter."""
    if not _one(conn, "SELECT 1 AS ok FROM matters WHERE matter_id = %s", (matter_id,)):
        return False
    if member_id is None or has_permission(conn, member_id, "walls.manage"):
        return True
    return matter_level(conn, member_id, matter_id, frozen_ok=True) == "manage"


def require_access_manager(conn, member_id: str | None, matter_id: str) -> None:
    if not _one(conn, "SELECT 1 AS ok FROM matters WHERE matter_id = %s", (matter_id,)):
        raise AccessError(404, "Matter not found or access denied")
    if member_id is None or has_permission(conn, member_id, "walls.manage"):
        return
    require_matter_level(conn, member_id, matter_id, "manage", frozen_ok=True)


def matter_frozen(conn, matter_id: str) -> str | None:
    """"Closed" or "Archived" when the matter is read-only because of that status, else None."""
    row = _one(conn, "SELECT status FROM matters WHERE matter_id = %s", (matter_id,))
    if not row or row["status"] not in FROZEN:
        return None
    from app.firm import settings as firm_settings

    return row["status"] if firm_settings.get(conn, "matters.closed_read_only") else None


def matter_level(conn, member_id: str | None, matter_id: str, *, frozen_ok: bool = False) -> str:
    """none | read | edit | manage for one member on one matter.

    A closed or archived matter is read-only: the level is capped at read, whoever asks. ``frozen_ok`` gives
    the level without that cap, for the few things that stay possible on such a matter (reopening it,
    archiving it, its team and its access list).
    """
    level = _matter_level(conn, member_id, matter_id)
    if not frozen_ok and level in ("edit", "manage") and matter_frozen(conn, matter_id):
        return "read"
    return level


def _matter_level(conn, member_id: str | None, matter_id: str) -> str:
    """The level before the read-only cap.

    manage: a manage grant (direct or via team), or lead on the matter.
    edit:   an edit grant, or on the matter team.
    read:   can see the matter (compiled ACL).
    A screen always yields none. Risk's walls.manage is not a level on the matter: it lets Risk change who
    can see any matter (see ``manages_access``), never read or change what is in it.
    A person whose roles do not allow adding or changing content is capped at read.
    """
    if member_id is None:
        return "manage"
    if _one(conn, "SELECT 1 AS ok FROM matter_screens WHERE matter_id = %s AND member_id = %s", (matter_id, member_id)):
        return "none"
    if not can_see_matter(conn, member_id, matter_id):
        return "none"
    if not may_edit_content(conn, member_id):
        return "read"
    grant = _one(
        conn,
        """
        SELECT max(CASE g.level WHEN 'manage' THEN 3 WHEN 'edit' THEN 2 ELSE 1 END) AS lvl
        FROM matter_grants g
        LEFT JOIN team_members tm ON g.principal_type = 'team' AND tm.team_id = g.principal_id
        WHERE g.matter_id = %(m)s AND (g.expires_at IS NULL OR g.expires_at > now())
          AND ((g.principal_type = 'member' AND g.principal_id = %(u)s) OR tm.member_id = %(u)s)
        """,
        {"m": matter_id, "u": member_id},
    )
    staff = _one(conn, f"SELECT role_on_matter, {_ACCESS_COL(conn)} AS access FROM matter_members WHERE matter_id = %s AND member_id = %s"
                       " AND (ended_at IS NULL OR ended_at >= current_date)"
                       " AND (started_at IS NULL OR started_at <= current_date)", (matter_id, member_id))
    level = grant["lvl"] if grant and grant["lvl"] else 1
    if staff:
        level = max(level, staff_level(staff["role_on_matter"], staff["access"]))
    return LEVELS[level]


def staff_level(role_on_matter: str | None, access: str | None) -> int:
    """A person's level from their place on the team (plan 29 W4): the lead manages; otherwise the access their lead
    set for them (read, edit or manage), and edit when none was set."""
    if (role_on_matter or "").lower() == "lead":
        return 3
    return {"read": 1, "edit": 2, "manage": 3}.get(access or "edit", 2)


_ACCESS_COLUMN: dict[str, bool] = {}


def _ACCESS_COL(conn) -> str:
    """``access`` when the database has the column (migration 20261026a), else NULL: the old meaning, until migrated."""
    key = "matter_members.access"
    if key not in _ACCESS_COLUMN:
        _ACCESS_COLUMN[key] = _one(conn, "SELECT 1 AS ok FROM information_schema.columns WHERE table_name = 'matter_members'"
                                         " AND column_name = 'access'") is not None
    return "access" if _ACCESS_COLUMN[key] else "NULL::text"


def require_matter_level(conn, member_id: str | None, matter_id: str, needed: str, *, frozen_ok: bool = False) -> str:
    own = matter_level(conn, member_id, matter_id, frozen_ok=True)
    if own == "none":
        raise AccessError(404, "Matter not found or access denied")
    if LEVELS.index(own) < LEVELS.index(needed):
        raise AccessError(403, f"Requires {needed} access to this matter")
    if not frozen_ok and needed in ("edit", "manage"):
        frozen = matter_frozen(conn, matter_id)
        if frozen:
            raise AccessError(409, f"This matter is {frozen.lower()}, so it is read-only. "
                                   + ("Reopen it to make changes." if frozen == "Closed"
                                      else "Bring it back from the archive and reopen it to make changes."))
    return own if frozen_ok else matter_level(conn, member_id, matter_id)


# ── Document level (document privacy, plan 17 P1b) ──────────────────────────

def document_access(conn, member_id: str | None, document_id: str) -> dict[str, Any]:
    """The member's level on one document: the matter level, narrowed by document privacy.

    - no privacy row: the matter level
    - the owner: the matter level
    - shared with them (directly or via a team): the matter level, capped at the share level
    - restricted, and they manage the matter (lead or manage grant): the matter level
    - otherwise, holders of walls.manage may *read* (``privileged``; audited)
    - anyone else: none
    Returns {level, matter_id, privacy, privileged}; level "none" for unknown documents.
    """
    doc = _one(conn, """
        SELECT d.document_id, d.matter_id, d.home_kind, d.home_id, d.visible_to, d.archived_at,
               da.visibility, da.owner_member_id
        FROM documents d LEFT JOIN document_access da USING (document_id)
        WHERE d.document_id = %s""", (document_id,))
    if doc is None:
        return {"level": "none", "matter_id": None, "privacy": None, "privileged": False}
    out = {"level": "none", "matter_id": doc["matter_id"], "privacy": doc["visibility"], "privileged": False,
           "home_kind": doc["home_kind"], "home_id": doc["home_id"] or doc["matter_id"]}
    if doc["archived_at"] is not None:  # archived: nobody reaches it until an administrator restores it
        return out
    if doc["home_kind"] != "matter":
        return {**out, **_home_document_level(conn, member_id, doc)}
    level = matter_level(conn, member_id, doc["matter_id"])
    if level == "none" or member_id is None or doc["visibility"] is None:
        return {**out, "level": level}
    if member_id == doc["owner_member_id"]:
        return {**out, "level": level}
    share = _one(conn, """
        SELECT max(CASE s.level WHEN 'edit' THEN 2 ELSE 1 END) AS lvl FROM document_shares s
        LEFT JOIN team_members tm ON s.principal_type = 'team' AND tm.team_id = s.principal_id
        WHERE s.document_id = %(d)s AND ((s.principal_type = 'member' AND s.principal_id = %(u)s) OR tm.member_id = %(u)s)
        """, {"d": document_id, "u": member_id})
    if share and share["lvl"]:
        return {**out, "level": LEVELS[min(LEVELS.index(level), share["lvl"])]}
    if doc["visibility"] == "restricted" and _manages_matter(conn, member_id, doc["matter_id"]):
        return {**out, "level": level}
    if has_permission(conn, member_id, "walls.manage"):
        return {**out, "level": "read", "privileged": True}
    return out


def project_level(conn, member_id: str | None, project_id: str) -> str:
    """none | read | edit | manage on a project: viewer / editor / owner, directly or through a team."""
    if member_id is None:
        return "manage" if _one(conn, "SELECT 1 AS ok FROM projects WHERE project_id = %s", (project_id,)) else "none"
    row = _one(conn, """
        SELECT max(CASE pm.role WHEN 'owner' THEN 3 WHEN 'editor' THEN 2 ELSE 1 END) AS lvl
        FROM project_members pm
        LEFT JOIN team_members tm ON pm.principal_type = 'team' AND tm.team_id = pm.principal_id
        WHERE pm.project_id = %(p)s
          AND ((pm.principal_type = 'member' AND pm.principal_id = %(u)s) OR tm.member_id = %(u)s)
        """, {"p": project_id, "u": member_id})
    return LEVELS[row["lvl"]] if row and row["lvl"] else "none"


def _read_only_cap(conn, member_id: str | None, level: str) -> str:
    """A person whose roles allow no new or changed content reads at most, wherever the document lives."""
    if level in ("edit", "manage") and member_id is not None and not may_edit_content(conn, member_id):
        return "read"
    return level


def container_level(conn, member_id: str | None, kind: str, container_id: str) -> str:
    """The member's level on a workspace: a matter, a project, or a personal library (owner only)."""
    if kind == "matter":
        if not _one(conn, "SELECT 1 AS ok FROM matters WHERE matter_id = %s", (container_id,)):
            return "none"
        return matter_level(conn, member_id, container_id)
    if kind == "project":
        return _read_only_cap(conn, member_id, project_level(conn, member_id, container_id))
    if kind == "library":
        return _read_only_cap(conn, member_id, "manage" if member_id is None or member_id == container_id else "none")
    if kind == "firm" and container_id == "templates":
        # The firm's template library: every member reads it; km.publish holders curate it.
        return "manage" if member_id is None or has_permission(conn, member_id, "km.publish") else "read"
    return "none"


def _home_document_level(conn, member_id: str | None, doc: dict) -> dict[str, Any]:
    """Level on a project- or library-homed document: the home's level, narrowed by document privacy,
    widened only by an explicit share; walls.manage may read (privileged, audited)."""
    if member_id is None:
        return {"level": "manage"}
    if doc["home_kind"] == "firm" and doc["visibility"] is None:
        return {"level": container_level(conn, member_id, "firm", doc["home_id"])}
    if doc["visibility"] is not None:  # made private inside its workspace: only the owner and shares
        home = "manage" if member_id == doc["owner_member_id"] else "none"
    else:
        home = container_level(conn, member_id, doc["home_kind"], doc["home_id"])
    share = _one(conn, """
        SELECT max(CASE s.level WHEN 'edit' THEN 2 ELSE 1 END) AS lvl FROM document_shares s
        LEFT JOIN team_members tm ON s.principal_type = 'team' AND tm.team_id = s.principal_id
        WHERE s.document_id = %(d)s AND ((s.principal_type = 'member' AND s.principal_id = %(u)s) OR tm.member_id = %(u)s)
        """, {"d": doc["document_id"], "u": member_id})
    level = max(LEVELS.index(home), share["lvl"] if share and share["lvl"] else 0)
    if level:
        return {"level": _read_only_cap(conn, member_id, LEVELS[level])}
    if has_permission(conn, member_id, "walls.manage"):
        return {"level": "read", "privileged": True}
    return {"level": "none"}


def _manages_matter(conn, member_id: str, matter_id: str) -> bool:
    """Lead on the matter or a manage grant (not a firm-wide walls.manage)."""
    row = _one(conn, """
        SELECT 1 AS ok FROM matter_members mm
        WHERE mm.matter_id = %(m)s AND mm.member_id = %(u)s AND lower(coalesce(mm.role_on_matter, '')) = 'lead'
          AND (mm.ended_at IS NULL OR mm.ended_at >= current_date)
        UNION ALL
        SELECT 1 FROM matter_grants g LEFT JOIN team_members tm ON g.principal_type = 'team' AND tm.team_id = g.principal_id
        WHERE g.matter_id = %(m)s AND g.level = 'manage' AND (g.expires_at IS NULL OR g.expires_at > now())
          AND ((g.principal_type = 'member' AND g.principal_id = %(u)s) OR tm.member_id = %(u)s)
        LIMIT 1""", {"m": matter_id, "u": member_id})
    return row is not None


_PRIVILEGED_SEEN: dict[tuple[str | None, str], float] = {}
PRIVILEGED_READ_WINDOW = 600  # seconds: one opening of a document makes several requests, but is one look


# Set while a request reads a document only through walls.manage: that look is audited as a privileged read, so the
# ordinary "document.view" row is not written as well (one row per look, plan 29 W10).
PRIVILEGED_LOOK: "contextvars.ContextVar[str | None]" = contextvars.ContextVar("privileged_look", default=None)


def record_privileged_read(member_id: str | None, document_id: str, matter_id: str | None, via: str) -> None:
    """Every look at a private/restricted document by someone only allowed through walls.manage: one audit entry per
    person and document per ten minutes (opening the page makes several requests; they are one look)."""
    import time

    PRIVILEGED_LOOK.set(document_id)
    now, key = time.monotonic(), (member_id, document_id)
    if now - _PRIVILEGED_SEEN.get(key, -PRIVILEGED_READ_WINDOW) < PRIVILEGED_READ_WINDOW:
        return
    _PRIVILEGED_SEEN[key] = now
    audit.record("document.privileged_read", member_id=member_id, object_type="document", object_id=document_id,
                 matter_id=matter_id, detail={"via": via})


def require_document_level(conn, member_id: str | None, document_id: str, needed: str, via: str = "") -> dict[str, Any]:
    info = document_access(conn, member_id, document_id)
    if info["level"] == "none":
        raise AccessError(404, "Document not found or access denied")
    if LEVELS.index(info["level"]) < LEVELS.index(needed):
        raise AccessError(403, f"Requires {needed} access to this document")
    if info["privileged"]:
        record_privileged_read(member_id, document_id, info["matter_id"], via)
    return info


# ── Matter access: read ──────────────────────────────────────────────────────

def matter_access_summary(conn, actor: str | None, matter_id: str) -> dict[str, Any]:
    require_access_manager(conn, actor, matter_id)
    access = _one(conn, "SELECT mode, hide_existence, readers_view_only, updated_by, updated_at, row_version FROM matter_access WHERE matter_id = %s", (matter_id,))
    if access is None:
        raise AccessError(404, "Matter not found")
    grants = _rows(
        conn,
        """
        SELECT g.grant_id, g.principal_type, g.principal_id, g.level, g.reason, g.expires_at,
               g.granted_by, g.granted_at,
               coalesce(mb.name, t.name) AS principal_name,
               CASE WHEN g.principal_type = 'team' THEN (SELECT count(*) FROM team_members x WHERE x.team_id = g.principal_id) END AS team_size
        FROM matter_grants g
        LEFT JOIN members mb ON g.principal_type = 'member' AND mb.member_id = g.principal_id
        LEFT JOIN teams t ON g.principal_type = 'team' AND t.team_id = g.principal_id
        WHERE g.matter_id = %s ORDER BY g.principal_type, principal_name
        """,
        (matter_id,),
    )
    screens = _rows(
        conn,
        """
        SELECT s.member_id, mb.name, s.reason, s.via_client, s.created_by, s.created_at
        FROM matter_screens s JOIN members mb USING (member_id)
        WHERE s.matter_id = %s ORDER BY mb.name
        """,
        (matter_id,),
    )
    team = _rows(
        conn,
        """
        SELECT mm.member_id, mb.name, mb.role, mm.role_on_matter, mm.started_at, mm.ended_at
        FROM matter_members mm JOIN members mb USING (member_id)
        WHERE mm.matter_id = %s AND (mm.ended_at IS NULL OR mm.ended_at >= current_date)  -- who is on it now, not who was
        ORDER BY CASE WHEN mm.role_on_matter = 'Lead' THEN 0 ELSE 1 END, mb.name
        """,
        (matter_id,),
    )
    compiled = _one(conn, "SELECT restricted, cardinality(allowed_members) AS allowed, cardinality(denied_members) AS denied, compiled_at FROM permissions WHERE matter_id = %s", (matter_id,))
    requests = _rows(
        conn,
        """
        SELECT r.request_id, r.requester_id, mb.name AS requester_name, r.level, r.reason, r.status, r.created_at
        FROM access_requests r JOIN members mb ON mb.member_id = r.requester_id
        WHERE r.matter_id = %s AND r.status = 'pending' ORDER BY r.created_at
        """,
        (matter_id,),
    )
    history = _rows(
        conn,
        """
        SELECT e.occurred_at, e.member_id, mb.name AS member_name, e.action, e.detail FROM audit_events e
        LEFT JOIN members mb ON mb.member_id = e.member_id
        WHERE e.matter_id = %s AND e.action LIKE 'access.%%' ORDER BY e.seq DESC LIMIT 50
        """,
        (matter_id,),
    )
    # A request for access the person already has (granted another way meanwhile) is closed, not decided.
    for r in requests:
        held = matter_level(conn, r["requester_id"], matter_id, frozen_ok=True)
        r["already_has"] = LEVELS.index(held) >= LEVELS.index(r["level"]) if held in LEVELS and r["level"] in LEVELS else False
    updater = _one(conn, "SELECT name FROM members WHERE member_id = %s", (access["updated_by"],)) if access["updated_by"] else None
    return {
        "matter_id": matter_id,
        "mode": access["mode"],
        "updated_by_name": updater["name"] if updater else None,
        "hide_existence": access["hide_existence"],
        "readers_view_only": access["readers_view_only"],
        "row_version": access["row_version"],
        "updated_by": access["updated_by"],
        "updated_at": access["updated_at"],
        "grants": grants,
        "screens": screens,
        "team": team,
        "compiled": compiled,
        "pending_requests": requests,
        "history": history,
        "can_manage_screens": has_permission(conn, actor, "walls.manage"),
        "two_person_removal": bool(_two_person(conn)),
        "pending_removals": _rows(conn, "SELECT request_id, member_id, reason, requested_by FROM screen_removals "
                                        "WHERE scope = 'matter' AND scope_id = %s AND status = 'pending'", (matter_id,)),
    }


def _two_person(conn) -> bool:
    from app.firm import settings as firm_settings

    return bool(firm_settings.get(conn, "walls.two_person_removal"))


# ── Matter access: write ─────────────────────────────────────────────────────

def _audit(conn, actor: str | None, action: str, matter_id: str, detail: dict[str, Any]) -> None:
    """In the change's own transaction (plan 38): who may see a matter never changes without its audit row."""
    audit.record_in(conn, action, member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                    detail=detail)


def set_matter_mode(conn, actor: str | None, matter_id: str, mode: str, hide_existence: bool | None, row_version: int | None) -> dict[str, Any]:
    if mode not in MODES:
        raise AccessError(422, f"mode must be one of {', '.join(MODES)}")
    require_access_manager(conn, actor, matter_id)
    current = _one(conn, "SELECT mode, hide_existence, row_version FROM matter_access WHERE matter_id = %s FOR UPDATE", (matter_id,))
    if current is None:
        raise AccessError(404, "Matter not found")
    if row_version is not None and row_version != current["row_version"]:
        conn.rollback()
        raise AccessError(409, "Access settings changed since you loaded them; reload and try again")
    hide = current["hide_existence"] if hide_existence is None else bool(hide_existence)
    if mode == "open":
        hide = False
    conn.execute(
        """
        UPDATE matter_access SET mode = %s, hide_existence = %s, updated_by = %s, updated_at = now(),
               row_version = row_version + 1
        WHERE matter_id = %s
        """,
        (mode, hide, actor, matter_id),
    )
    if mode == "restricted" and actor is not None and not has_permission(conn, actor, "walls.manage"):
        # Restricted is grants-only: keep the person who walled the matter inside the wall.
        conn.execute(
            """
            INSERT INTO matter_grants (grant_id, matter_id, principal_type, principal_id, level, reason, granted_by)
            VALUES (%s, %s, 'member', %s, 'manage', 'Restricted the matter', %s)
            ON CONFLICT (matter_id, principal_type, principal_id) DO UPDATE SET level = 'manage'
            """,
            (f"GRT-{uuid.uuid4().hex[:12].upper()}", matter_id, actor, actor),
        )
    _audit(conn, actor, "access.mode", matter_id, {"from": current["mode"], "to": mode, "hide_existence": hide})
    conn.commit()
    return {"mode": mode, "hide_existence": hide, "row_version": current["row_version"] + 1}


def add_grant(conn, actor: str | None, matter_id: str, principal_type: str, principal_id: str,
              level: str = "read", reason: str = "", expires_at: str | None = None) -> dict[str, Any]:
    if principal_type not in ("member", "team"):
        raise AccessError(422, "principal_type must be member or team")
    if level not in ("read", "edit", "manage"):
        raise AccessError(422, "level must be read, edit or manage")
    require_access_manager(conn, actor, matter_id)
    table = "members" if principal_type == "member" else "teams"
    key = "member_id" if principal_type == "member" else "team_id"
    if not _one(conn, f"SELECT 1 AS ok FROM {table} WHERE {key} = %s", (principal_id,)):
        raise AccessError(404, f"{principal_type.title()} not found")
    if principal_type == "member" and _one(conn, "SELECT 1 AS ok FROM matter_screens WHERE matter_id = %s AND member_id = %s", (matter_id, principal_id)):
        raise AccessError(409, "This person is screened from the matter; remove the screen first")
    grant_id = f"GRT-{uuid.uuid4().hex[:12].upper()}"
    row = _one(
        conn,
        """
        INSERT INTO matter_grants (grant_id, matter_id, principal_type, principal_id, level, reason, expires_at, granted_by)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (matter_id, principal_type, principal_id) DO UPDATE
          SET level = EXCLUDED.level, reason = EXCLUDED.reason, expires_at = EXCLUDED.expires_at,
              granted_by = EXCLUDED.granted_by, granted_at = now()
        RETURNING grant_id, principal_type, principal_id, level, reason, expires_at
        """,
        (grant_id, matter_id, principal_type, principal_id, level, reason, expires_at, actor),
    )
    _audit(conn, actor, "access.grant", matter_id, {k: str(v) for k, v in (row or {}).items()})
    conn.commit()
    return row or {}


def remove_grant(conn, actor: str | None, matter_id: str, grant_id: str) -> None:
    require_access_manager(conn, actor, matter_id)
    row = _one(conn, "DELETE FROM matter_grants WHERE matter_id = %s AND grant_id = %s RETURNING principal_type, principal_id, level", (matter_id, grant_id))
    if row is None:
        conn.rollback()
        raise AccessError(404, "Grant not found")
    _audit(conn, actor, "access.revoke", matter_id, {"grant_id": grant_id, **row})
    conn.commit()


def add_screen(conn, actor: str | None, matter_id: str, member_id: str, reason: str) -> dict[str, Any]:
    require_permission(conn, actor, "walls.manage")
    if not (reason or "").strip():
        raise AccessError(422, "A screen needs a reason")
    if not _one(conn, "SELECT 1 AS ok FROM matters WHERE matter_id = %s", (matter_id,)):
        raise AccessError(404, "Matter not found")
    if not _one(conn, "SELECT 1 AS ok FROM members WHERE member_id = %s", (member_id,)):
        raise AccessError(404, "Member not found")
    conn.execute(
        """
        INSERT INTO matter_screens (matter_id, member_id, reason, created_by) VALUES (%s, %s, %s, %s)
        ON CONFLICT (matter_id, member_id) DO UPDATE SET reason = EXCLUDED.reason
        """,
        (matter_id, member_id, reason.strip(), actor),
    )
    _audit(conn, actor, "access.screen", matter_id, {"member_id": member_id, "reason": reason.strip()})
    conn.commit()
    return {"matter_id": matter_id, "member_id": member_id, "reason": reason.strip()}


def remove_screen(conn, actor: str | None, matter_id: str, member_id: str) -> None:
    require_permission(conn, actor, "walls.manage")
    held = _one(conn, "SELECT via_wall FROM matter_screens WHERE matter_id = %s AND member_id = %s", (matter_id, member_id))
    if held and held["via_wall"]:
        raise AccessError(409, "This screen comes from an opposing-team wall; it goes when that wall ends")
    row = _one(conn, "DELETE FROM matter_screens WHERE matter_id = %s AND member_id = %s RETURNING member_id", (matter_id, member_id))
    if row is None:
        conn.rollback()
        raise AccessError(404, "Screen not found")
    _audit(conn, actor, "access.unscreen", matter_id, {"member_id": member_id})
    conn.commit()


# ── Access requests ──────────────────────────────────────────────────────────

def access_status(conn, member_id: str | None, matter_id: str) -> dict[str, Any]:
    """What a member may know about a matter they may not be able to open.

    A hidden (existence-restricted) matter is indistinguishable from a missing one.
    """
    level = matter_level(conn, member_id, matter_id)
    info = _one(
        conn,
        """
        SELECT m.matter_id, m.matter_code, m.title, a.mode, a.hide_existence
        FROM matters m LEFT JOIN matter_access a USING (matter_id) WHERE m.matter_id = %s
        """,
        (matter_id,),
    )
    if info is None or (level == "none" and (info["hide_existence"] or _screened(conn, member_id, matter_id))):
        raise AccessError(404, "Matter not found or access denied")
    pending = _one(conn, "SELECT request_id, level, created_at FROM access_requests WHERE matter_id = %s AND requester_id = %s AND status = 'pending'", (matter_id, member_id)) if member_id else None
    return {
        "matter_id": info["matter_id"],
        "matter_code": info["matter_code"],
        "title": info["title"],
        "level": level,
        # Who can see the matter stays manageable after it is closed, and by Risk without a place on it.
        "can_manage_access": manages_access(conn, member_id, matter_id),
        "can_request": level in ("none", "read") and member_id is not None and pending is None,
        "pending_request_id": pending["request_id"] if pending else None,
        "pending_request": {"level": pending["level"], "asked_at": pending["created_at"]} if pending else None,
    }


def withdraw_request(conn, member_id: str | None, matter_id: str) -> dict[str, Any]:
    """The requester takes back their own pending request (nobody else's)."""
    if member_id is None:
        raise AccessError(400, "Sign in first")
    row = _one(conn, "UPDATE access_requests SET status = 'cancelled', decided_at = now(), decided_by = %s "
                     "WHERE matter_id = %s AND requester_id = %s AND status = 'pending' RETURNING request_id",
               (member_id, matter_id, member_id))
    if row is None:
        raise AccessError(404, "You have no request waiting on this matter")
    _audit(conn, member_id, "access.request_withdrawn", matter_id, {"request_id": row["request_id"]})
    conn.commit()
    return {"request_id": row["request_id"], "status": "cancelled"}


def _screened(conn, member_id: str | None, matter_id: str) -> bool:
    return bool(member_id and _one(conn, "SELECT 1 AS ok FROM matter_screens WHERE matter_id = %s AND member_id = %s", (matter_id, member_id)))


def request_access(conn, member_id: str | None, matter_id: str, level: str, reason: str) -> dict[str, Any]:
    if member_id is None:
        raise AccessError(400, "Sign in to request access")
    if level not in ("read", "edit"):
        raise AccessError(422, "level must be read or edit")
    if not (reason or "").strip():
        raise AccessError(422, "Say why you need access")
    status = access_status(conn, member_id, matter_id)  # 404 for hidden / screened
    if not status["can_request"]:
        raise AccessError(409, "You already have this access or a pending request")
    request_id = f"ARQ-{uuid.uuid4().hex[:12].upper()}"
    row = _one(
        conn,
        """
        INSERT INTO access_requests (request_id, matter_id, requester_id, level, reason)
        VALUES (%s, %s, %s, %s, %s) RETURNING request_id, matter_id, level, reason, status, created_at
        """,
        (request_id, matter_id, member_id, level, reason.strip()),
    )
    _audit(conn, member_id, "access.request", matter_id, {"request_id": request_id, "level": level})
    conn.commit()
    return row or {}


def list_requests(conn, actor: str | None, scope: str = "to_decide") -> list[dict]:
    """``mine``: requests I made. ``to_decide``: pending requests on matters I manage (or all, for walls.manage and access_requests.decide)."""
    if scope == "mine":
        return _rows(
            conn,
            """
            SELECT r.*, m.matter_code, m.matter_number, m.title AS matter_title FROM access_requests r
            JOIN matters m USING (matter_id) WHERE r.requester_id = %s ORDER BY r.created_at DESC LIMIT 100
            """,
            (actor,),
        )
    rows = _rows(
        conn,
        """
        SELECT r.*, m.matter_code, m.matter_number, m.title AS matter_title, mb.name AS requester_name
        FROM access_requests r JOIN matters m USING (matter_id)
        JOIN members mb ON mb.member_id = r.requester_id
        WHERE r.status = 'pending' ORDER BY r.created_at LIMIT 200
        """,
    )
    if has_permission(conn, actor, "walls.manage") or has_permission(conn, actor, "access_requests.decide"):
        return rows  # the same people decide_request lets decide any request
    return [r for r in rows if matter_level(conn, actor, r["matter_id"], frozen_ok=True) == "manage"]


def decide_request(conn, actor: str | None, request_id: str, approve: bool, note: str = "") -> dict[str, Any]:
    req = _one(conn, "SELECT * FROM access_requests WHERE request_id = %s", (request_id,))
    if req is None:
        raise AccessError(404, "Request not found")
    if not (has_permission(conn, actor, "access_requests.decide") or matter_level(conn, actor, req["matter_id"], frozen_ok=True) == "manage"):
        raise AccessError(403, "Only the matter's managers or risk & compliance can decide")
    if req["status"] != "pending":
        raise AccessError(409, f"Request is already {req['status']}")
    if actor is not None and actor == req["requester_id"]:
        raise AccessError(403, "You cannot decide your own request")
    status = "approved" if approve else "denied"
    conn.execute(
        """
        UPDATE access_requests SET status = %s, decided_by = %s, decided_at = now(), decision_note = %s
        WHERE request_id = %s
        """,
        (status, actor, note, request_id),
    )
    if approve:
        conn.execute(
            """
            INSERT INTO matter_grants (grant_id, matter_id, principal_type, principal_id, level, reason, granted_by)
            VALUES (%s, %s, 'member', %s, %s, %s, %s)
            ON CONFLICT (matter_id, principal_type, principal_id) DO UPDATE
              SET level = EXCLUDED.level, reason = EXCLUDED.reason, granted_by = EXCLUDED.granted_by, granted_at = now()
            """,
            (f"GRT-{uuid.uuid4().hex[:12].upper()}", req["matter_id"], req["requester_id"], req["level"],
             f"Access request {request_id}: {req['reason']}", actor),
        )
    _audit(conn, actor, "access.request.decide", req["matter_id"], {"request_id": request_id, "status": status, "note": note})
    conn.commit()
    return {"request_id": request_id, "status": status}


# ── Teams ────────────────────────────────────────────────────────────────────

def list_teams(conn) -> list[dict]:
    return _rows(
        conn,
        """
        SELECT t.team_id, t.name, t.kind, t.description, t.external_group_id,
               coalesce((SELECT array_agg(g.role_key ORDER BY g.role_key) FROM team_role_grants g WHERE g.team_id = t.team_id), '{}') AS granted_roles,
               count(tm.member_id) AS member_count,
               coalesce(json_agg(json_build_object('member_id', mb.member_id, 'name', mb.name, 'role', mb.role, 'team_role', tm.team_role)
                                 ORDER BY mb.name) FILTER (WHERE mb.member_id IS NOT NULL), '[]') AS members
        FROM teams t
        LEFT JOIN team_members tm ON tm.team_id = t.team_id
        LEFT JOIN members mb ON mb.member_id = tm.member_id
        GROUP BY t.team_id ORDER BY t.kind, t.name
        """,
    )


@dataclass
class TeamInput:
    name: str
    kind: str = "custom"
    description: str = ""
    external_group_id: str | None = None


def create_team(conn, actor: str | None, data: TeamInput) -> dict[str, Any]:
    require_permission(conn, actor, "teams.manage")
    if not data.name.strip():
        raise AccessError(422, "Team name is required")
    if data.kind not in ("practice", "office", "matter", "custom"):
        raise AccessError(422, "Unknown team kind")
    if _one(conn, "SELECT 1 AS ok FROM teams WHERE lower(name) = lower(%s)", (data.name.strip(),)):
        raise AccessError(409, "A team with that name exists")
    team_id = f"TEAM-{uuid.uuid4().hex[:10].upper()}"
    row = _one(
        conn,
        """
        INSERT INTO teams (team_id, name, kind, description, external_group_id, created_by)
        VALUES (%s, %s, %s, %s, %s, %s) RETURNING team_id, name, kind, description, external_group_id
        """,
        (team_id, data.name.strip(), data.kind, data.description, data.external_group_id, actor),
    )
    audit.record_in(conn, "admin.team.create", member_id=actor, object_type="team", object_id=team_id, detail={"name": data.name})
    conn.commit()
    return row or {}


def update_team(conn, actor: str | None, team_id: str, name: str | None, description: str | None) -> dict[str, Any]:
    require_permission(conn, actor, "teams.manage")
    row = _one(
        conn,
        """
        UPDATE teams SET name = coalesce(%s, name), description = coalesce(%s, description), updated_at = now()
        WHERE team_id = %s RETURNING team_id, name, kind, description
        """,
        (name.strip() if name else None, description, team_id),
    )
    if row is None:
        conn.rollback()
        raise AccessError(404, "Team not found")
    audit.record_in(conn, "admin.team.update", member_id=actor, object_type="team", object_id=team_id, detail={"name": name})
    conn.commit()
    return row


def delete_team(conn, actor: str | None, team_id: str) -> None:
    require_permission(conn, actor, "teams.manage")
    in_use = _one(conn, "SELECT count(*) AS n FROM matter_grants WHERE principal_type = 'team' AND principal_id = %s", (team_id,))
    if in_use and in_use["n"]:
        raise AccessError(409, f"The team is granted access to {in_use['n']} matter(s); remove those grants first")
    row = _one(conn, "DELETE FROM teams WHERE team_id = %s RETURNING team_id", (team_id,))
    if row is None:
        conn.rollback()
        raise AccessError(404, "Team not found")
    audit.record_in(conn, "admin.team.delete", member_id=actor, object_type="team", object_id=team_id)
    conn.commit()


def set_team_member(conn, actor: str | None, team_id: str, member_id: str, present: bool, team_role: str = "member") -> None:
    require_permission(conn, actor, "teams.manage")
    if not _one(conn, "SELECT 1 AS ok FROM teams WHERE team_id = %s", (team_id,)):
        raise AccessError(404, "Team not found")
    if present:
        if not _one(conn, "SELECT 1 AS ok FROM members WHERE member_id = %s", (member_id,)):
            raise AccessError(404, "Member not found")
        conn.execute(
            """
            INSERT INTO team_members (team_id, member_id, team_role, added_by) VALUES (%s, %s, %s, %s)
            ON CONFLICT (team_id, member_id) DO UPDATE SET team_role = EXCLUDED.team_role
            """,
            (team_id, member_id, team_role, actor),
        )
    else:
        conn.execute("DELETE FROM team_members WHERE team_id = %s AND member_id = %s", (team_id, member_id))
    conn.commit()
    from app.access.team_roles import sync_team_roles

    sync_team_roles(conn, member_id)  # the roles the team gives (Admin -> Teams) follow membership, however it changes
    audit.record("admin.team.member", member_id=actor, object_type="team", object_id=team_id,
                 detail={"member_id": member_id, "present": present, "team_role": team_role})


# ── Admin overviews ──────────────────────────────────────────────────────────

def list_users(conn, actor: str | None) -> list[dict]:
    if not (has_permission(conn, actor, "users.manage") or has_permission(conn, actor, "roles.manage")
            or has_permission(conn, actor, "walls.manage")):
        raise AccessError(403, "Requires users.manage")
    return _rows(
        conn,
        """
        SELECT mb.member_id, mb.name, mb.role, mb.office, mb.email, mb.practice_areas, mb.is_lawyer, mb.active,
               coalesce((SELECT array_agg(role_key ORDER BY role_key) FROM member_roles r WHERE r.member_id = mb.member_id), '{}') AS roles,
               coalesce((SELECT array_agg(t.name ORDER BY t.name) FROM team_members tm JOIN teams t USING (team_id)
                         WHERE tm.member_id = mb.member_id), '{}') AS teams,
               (SELECT count(*) FROM matter_members mm WHERE mm.member_id = mb.member_id) AS matter_count
        FROM members mb WHERE mb.firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), mb.firm_id) ORDER BY mb.name
        """,
    )


def walls_overview(conn, actor: str | None) -> list[dict]:
    if not (has_permission(conn, actor, "walls.manage") or has_permission(conn, actor, "audit.read")):
        raise AccessError(403, "Requires walls.manage")
    return _rows(
        conn,
        """
        SELECT m.matter_id, m.matter_code, m.title, cl.name AS client_name, a.mode, a.hide_existence,
               cardinality(p.allowed_members) AS allowed, cardinality(p.denied_members) AS screened,
               (SELECT count(*) FROM access_requests r WHERE r.matter_id = m.matter_id AND r.status = 'pending') AS pending_requests,
               a.updated_by, a.updated_at
        FROM matter_access a JOIN matters m USING (matter_id) JOIN clients cl ON cl.client_id = m.client_id
        JOIN permissions p ON p.matter_id = m.matter_id
        WHERE a.mode <> 'open' OR cardinality(p.denied_members) > 0
        ORDER BY a.mode DESC, m.matter_code
        """,
    )


# ── A person's own access, in their words (plan 26) ──────────────────────────

def my_matters(conn, member_id: str | None) -> dict[str, Any]:
    """The matters a person is on and why, their level on each, how many matters are open to the whole firm, and
    how many they are screened from (counted, never named: naming them would tell them what they may not see)."""
    if not member_id:
        raise AccessError(401, "Sign in first")
    rows = _rows(
        conn,
        """
        WITH why AS (
            SELECT mm.matter_id, CASE WHEN lower(mm.role_on_matter) = 'lead' THEN 'Lead on the matter' ELSE 'On the matter team' END AS reason, 1 AS rank
            FROM matter_members mm WHERE mm.member_id = %(u)s AND (mm.ended_at IS NULL OR mm.ended_at >= current_date)
            UNION ALL
            SELECT g.matter_id, 'Given ' || g.level || ' access' || coalesce(' until ' || to_char(g.expires_at, 'DD Mon YYYY'), ''), 2
            FROM matter_grants g WHERE g.principal_type = 'member' AND g.principal_id = %(u)s AND (g.expires_at IS NULL OR g.expires_at > now())
            UNION ALL
            SELECT g.matter_id, 'Through the team ' || t.name, 3
            FROM matter_grants g JOIN team_members tm ON g.principal_type = 'team' AND tm.team_id = g.principal_id
            JOIN teams t ON t.team_id = g.principal_id
            WHERE tm.member_id = %(u)s AND (g.expires_at IS NULL OR g.expires_at > now())
        )
        SELECT DISTINCT ON (w.matter_id) w.matter_id, w.reason, m.matter_code, m.matter_number, m.title, m.status, c.name AS client_name
        FROM why w JOIN matters m ON m.matter_id = w.matter_id JOIN clients c ON c.client_id = m.client_id
        WHERE NOT EXISTS (SELECT 1 FROM matter_screens s WHERE s.matter_id = w.matter_id AND s.member_id = %(u)s)
        ORDER BY w.matter_id, w.rank
        """,
        {"u": member_id},
    )
    for r in rows:
        r["level"] = matter_level(conn, member_id, r["matter_id"], frozen_ok=True)
    rows.sort(key=lambda r: (r["status"] not in ("Open", "Pending", "On hold"), r["matter_code"] or ""))
    counts = _one(conn, """SELECT (SELECT count(*) FROM matter_access WHERE mode = 'open') AS firm_wide,
                                  (SELECT count(*) FROM matter_screens WHERE member_id = %s) AS screened""", (member_id,)) or {}
    teams = [r["name"] for r in _rows(conn, "SELECT t.name FROM team_members tm JOIN teams t USING (team_id) WHERE tm.member_id = %s ORDER BY t.name",
                                       (member_id,))]
    return {"items": rows, "teams": teams, "firm_wide_matters": counts.get("firm_wide", 0), "screened_from": counts.get("screened", 0),
            "can_edit_content": may_edit_content(conn, member_id)}
