"""The firm permissions a role can carry, in words an administrator can read (plan 21, S11).

A permission is what a person may do anywhere in the firm. It never opens a matter by itself: reading and
changing a client's file comes from the person's place on that matter (team, grant), nothing else.
"""
from __future__ import annotations

from typing import Any

from app.audit import events as audit

# (key, area, label, what it allows)
PERMISSIONS: tuple[tuple[str, str, str, str], ...] = (
    ("content.edit", "Documents", "Add and change content",
     "Without it a person is read-only everywhere: they can open what they are given, and change nothing."),
    ("documents.release_checkout", "Documents", "Release anyone's check-out",
     "End another person's check-out on a document they can read (the matter's managers can always do this)."),
    ("clients.create", "Clients and matters", "Add and edit clients", ""),
    ("matters.create", "Clients and matters", "Open new matters", "Opening a matter gives no place on it; the lead named on the form manages it."),
    ("matters.delete", "Clients and matters", "Delete an empty matter", "Only a matter that holds no documents. One with documents is closed and archived."),
    ("walls.manage", "Risk", "Manage walls and matter access", "Screen people off matters and change who can see any matter. Does not allow reading or changing its contents."),
    ("access_requests.decide", "Risk", "Decide access requests", ""),
    ("conflicts.decide", "Risk", "Decide conflict checks", "Clear, waive or refuse a conflict check with possible matches."),
    ("audit.read", "Risk", "Read the firm's audit trail", ""),
    ("records.manage", "Risk", "Manage records", "Retention schedules, legal holds, disposal of closed files, and exporting any client file."),
    ("users.manage", "Administration", "Manage people", "Add, edit and deactivate people."),
    ("roles.manage", "Administration", "Manage roles", "Give roles to people and change what each role allows."),
    ("teams.manage", "Administration", "Manage teams", ""),
    ("settings.manage", "Administration", "Change firm settings", "Settings, pick-lists, profile fields and matter templates."),
    ("integrations.manage", "Administration", "Manage integrations", "Connections to mail, storage and other systems."),
    ("auth.manage", "Administration", "Manage sign-in", "How people sign in: single sign-on, passwords, and whether an authenticator code is required."),
    ("apikeys.manage", "Administration", "Manage keys for programs", "Issue, rotate and revoke the keys other systems and people's tools use."),
    ("agents.manage", "Administration", "Manage AI agents",
     "Register the firm's AI agents, choose what each may propose and on which matters, and switch one off at once. Agents never change anything without a person's approval."),
    ("scim.manage", "Administration", "Provision people and groups from the directory",
     "For the directory's service account, not a person: it adds, changes and deactivates people and keeps groups in step."),
    ("integrations.sync", "Administration", "Bring clients and matters in from a practice system",
     "For a service account, not a person. A key whose holder has this and cannot change content works on the sync routes only."),
    ("time.record", "Time and billing", "Record time", "Record their own time against matters and pending matters."),
    ("billing.manage", "Time and billing", "Set billing terms and rates", "Rates, fee arrangements and milestones; draft invoices for matters they manage."),
    ("finance.manage", "Time and billing", "Run finance", "Finance review of invoices, issue them, record payments, approve client reminders, reminder rules."),
    ("ops.firm_view", "Time and billing", "See the whole firm's billing", "Receivables, unbilled work and invoices across every matter, not only their own."),
    ("kb.curate", "Knowledge", "Curate the knowledge base", ""),
    ("km.publish", "Knowledge", "Publish firm templates and playbooks", ""),
)
KEYS = {p[0] for p in PERMISSIONS}
# Roles the product relies on: they can be changed but not deleted.
SYSTEM_ROLES = ("finance", "firm_admin", "risk_compliance", "records_manager", "knowledge_manager", "partner", "fee_earner", "paralegal", "staff", "read_only", "integration",
                "directory")


# What each system role allows when a firm is made (plan 25 S2d). A firm can change these afterwards.
DEFAULT_ROLES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "firm_admin": ("Firm administrator", "Users, teams, roles, settings and integrations. No content access by role.",
                   ("audit.read", "clients.create", "content.edit", "documents.release_checkout", "integrations.manage", "km.publish",
                    "matters.create", "matters.delete", "roles.manage", "settings.manage", "teams.manage", "users.manage",
                    "auth.manage", "apikeys.manage", "agents.manage", "billing.manage", "finance.manage", "ops.firm_view")),
    "risk_compliance": ("Risk & compliance", "Ethical walls, screens, access requests and the audit log.",
                        ("access_requests.decide", "audit.read", "clients.create", "conflicts.decide", "content.edit", "matters.create",
                         "matters.delete", "records.manage", "walls.manage")),
    "records_manager": ("Records manager", "Closed files, retention, legal holds and disposal.",
                        ("audit.read", "clients.create", "content.edit", "documents.release_checkout", "matters.create", "matters.delete",
                         "records.manage")),
    "knowledge_manager": ("Knowledge manager", "Curates arguments, precedents and taxonomies.", ("content.edit", "kb.curate", "km.publish")),
    "partner": ("Partner", "Opens matters and manages the matters they lead.", ("clients.create", "content.edit", "km.publish", "matters.create", "time.record", "billing.manage")),
    # Associates open matters and lead them (owner decision, plan 29 Q2); an administrator can take it away per firm.
    "fee_earner": ("Fee earner", "Works on matters they can access, and opens new ones.", ("content.edit", "matters.create", "time.record")),
    "paralegal": ("Paralegal", "Works on matters they can access.", ("content.edit", "time.record")),
    "finance": ("Finance", "Billing, invoices, payments and receivables across the firm.",
                ("content.edit", "billing.manage", "finance.manage", "ops.firm_view")),
    "staff": ("Staff", "Support staff; works on matters they can access.", ("content.edit",)),
    "read_only": ("Read-only", "Can open what they are given access to; cannot add or change anything.", ()),
    "integration": ("Integration (service account)", "For another system's key, not a person: brings clients and matters in. Opens no documents.",
                    ("clients.create", "integrations.sync", "matters.create")),
    "directory": ("Directory provisioning (service account)",
                  "For the firm directory's key, not a person: creates, updates and deactivates people and groups. Opens no documents.",
                  ("scim.manage",)),
}


def catalog() -> list[dict[str, str]]:
    return [{"permission": k, "area": a, "label": label, "help": h} for k, a, label, h in PERMISSIONS]


def _access():
    from app import access

    return access


def set_role_permissions(conn, actor: str | None, role_key: str, permissions: list[str]) -> dict[str, Any]:
    """Replace what a role allows. Refused if it would leave nobody able to manage roles."""
    access = _access()
    access.require_permission(conn, actor, "roles.manage")
    if conn.execute("SELECT 1 FROM firm_roles WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND role_key = %s", (role_key,)).fetchone() is None:
        raise access.AccessError(404, "Role not found")
    wanted = sorted(set(permissions))
    unknown = [p for p in wanted if p not in KEYS]
    if unknown:
        raise access.AccessError(422, f"Unknown permissions: {', '.join(unknown)}")
    before = sorted(r["permission"] for r in conn.execute("SELECT permission FROM role_permissions WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND role_key = %s", (role_key,)).fetchall())
    conn.execute("DELETE FROM role_permissions WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND role_key = %s AND permission = ANY(%s) AND NOT (permission = ANY(%s))", (role_key, list(KEYS), wanted))
    for p in wanted:
        conn.execute("INSERT INTO role_permissions (role_key, permission) VALUES (%s, %s) ON CONFLICT DO NOTHING", (role_key, p))
    keepers = conn.execute(
        """SELECT count(DISTINCT mr.member_id) AS n FROM member_roles mr JOIN role_permissions rp USING (firm_id, role_key)
           JOIN members m ON m.member_id = mr.member_id WHERE mr.firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), mr.firm_id) AND rp.permission = 'roles.manage' AND m.active""").fetchone()["n"]
    if keepers == 0:
        conn.rollback()
        raise access.AccessError(409, "Nobody could manage roles after this change; keep “Manage roles” on a role someone holds")
    conn.commit()
    audit.record("admin.role.permissions", member_id=actor, object_type="role", object_id=role_key, detail={"before": before, "after": wanted})
    return {"role_key": role_key, "permissions": wanted}


def create_role(conn, actor: str | None, name: str, description: str = "") -> dict[str, Any]:
    """A role of the firm's own. It starts able to add and change content, and nothing else."""
    import re

    access = _access()
    access.require_permission(conn, actor, "roles.manage")
    name = " ".join((name or "").split())
    if not 2 <= len(name) <= 60:
        raise access.AccessError(422, "Give the role a name of 2 to 60 characters")
    key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "role"
    if conn.execute("SELECT 1 FROM firm_roles WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND (role_key = %s OR lower(name) = lower(%s))", (key, name)).fetchone():
        raise access.AccessError(409, f"There is already a role called “{name}”")
    conn.execute("INSERT INTO firm_roles (role_key, name, description, is_system) VALUES (%s, %s, %s, false)", (key, name, (description or "").strip()[:300]))
    conn.execute("INSERT INTO role_permissions (role_key, permission) VALUES (%s, 'content.edit')", (key,))
    conn.commit()
    audit.record("admin.role.create", member_id=actor, object_type="role", object_id=key, detail={"name": name})
    return {"role_key": key, "name": name, "description": (description or "").strip()[:300], "permissions": ["content.edit"], "member_count": 0, "is_system": False}


def delete_role(conn, actor: str | None, role_key: str) -> None:
    access = _access()
    access.require_permission(conn, actor, "roles.manage")
    row = conn.execute("SELECT is_system, (SELECT count(*) FROM member_roles mr WHERE mr.firm_id = r.firm_id AND mr.role_key = r.role_key) AS n FROM firm_roles r WHERE r.firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), r.firm_id) AND role_key = %s",
                       (role_key,)).fetchone()
    if row is None:
        raise access.AccessError(404, "Role not found")
    if row["is_system"]:
        raise access.AccessError(409, "This role comes with the product and cannot be deleted. Change what it allows instead.")
    if row["n"]:
        raise access.AccessError(409, f"{row['n']} people hold this role; give them another role first")
    conn.execute("DELETE FROM role_permissions WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND role_key = %s", (role_key,))
    conn.execute("DELETE FROM firm_roles WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND role_key = %s", (role_key,))
    conn.commit()
    audit.record("admin.role.delete", member_id=actor, object_type="role", object_id=role_key)
