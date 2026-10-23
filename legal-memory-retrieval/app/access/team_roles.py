"""Which firm roles membership of a team gives (Admin -> Teams).

A role given by a team follows membership however it changes: a person who joins a team gains the roles it
gives, and loses them again when they leave. A role given by hand is never taken away here.
"""
from __future__ import annotations

from app import access
from app.audit import events as audit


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
        raise access.AccessError(404, "Team not found")
    known = {r["role_key"] for r in conn.execute("SELECT role_key FROM firm_roles")}
    unknown = sorted(set(roles) - known)
    if unknown:
        raise access.AccessError(422, "Unknown roles: " + ", ".join(unknown))
    if "firm_admin" in roles:
        raise access.AccessError(422, "The administrator role is given to people by name, not through a team")
    conn.execute("DELETE FROM team_role_grants WHERE team_id = %s AND NOT (role_key = ANY(%s))", (team_id, roles))
    for r in roles:
        conn.execute("INSERT INTO team_role_grants (team_id, role_key, created_by) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (team_id, r, actor))
    conn.commit()
    for mid in [r["member_id"] for r in conn.execute("SELECT member_id FROM team_members WHERE team_id = %s", (team_id,))]:
        sync_team_roles(conn, mid)
    audit.record("admin.team.roles", member_id=actor, object_type="team", object_id=team_id, detail={"roles": sorted(roles)})
    return {"team_id": team_id, "roles": sorted(roles)}
