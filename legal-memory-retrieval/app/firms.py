"""Making a firm (plan 25 S2d).

Run by the operator with the owner login (scripts/create_firm.py), never from a request: a firm's own login sees
only that firm and cannot create or read another. A new firm starts with:
  * its profile, its sign-in domains and its webhook cursor;
  * the system roles with their shipped permissions (``catalog.DEFAULT_ROLES``);
  * the product's own pick-lists, profile fields, matter templates and retention schedule, copied from the
    template firm. Only rows the product ships (marked as system, or seeded without an author) are copied, so
    nothing one firm added is ever copied into another;
  * one administrator, who signs in and invites everyone else.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.access import catalog
from app.config import settings
from app.db.firm_context import use_firm

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")


class FirmError(Exception):
    pass


@dataclass
class NewFirm:
    firm_id: str
    admin_member_id: str


# Lists whose values describe a firm's own practice (the courts it appears before were seeded from its matters): a new
# firm starts them empty and fills them itself, so no firm learns where another one litigates (plan 35 A1 sweep).
FIRM_OWN_LISTS = ("court",)


def _copy_shipped_configuration(conn, firm_id: str, template: str) -> None:
    """The product's own lists and fields, re-keyed for the new firm. Rows a firm authored are left behind."""
    p = {"f": firm_id, "t": template, "sfx": firm_id.removeprefix("FIRM-"), "own": list(FIRM_OWN_LISTS)}
    conn.execute("""INSERT INTO lookup_lists (firm_id, list_key, name, description, is_system, is_locked)
                    SELECT %(f)s, list_key, name, description, is_system, is_locked FROM lookup_lists
                    WHERE firm_id = %(t)s AND is_system ON CONFLICT DO NOTHING""", p)
    conn.execute("""INSERT INTO lookup_values (firm_id, list_key, value_key, label, parent_value_key, sort_order, active, attrs)
                    SELECT %(f)s, v.list_key, v.value_key, v.label, v.parent_value_key, v.sort_order, v.active, v.attrs
                    FROM lookup_values v JOIN lookup_lists l ON l.firm_id = v.firm_id AND l.list_key = v.list_key
                    WHERE v.firm_id = %(t)s AND l.is_system AND v.created_by IS NULL AND v.list_key <> ALL(%(own)s)
                    ON CONFLICT DO NOTHING""", p)
    conn.execute("""INSERT INTO profile_fields (firm_id, scope, field_key, label, help, kind, lookup_list_key, section, required,
                                                applies_to, show_in_list, is_system, active, sort_order)
                    SELECT %(f)s, scope, field_key, label, help, kind, lookup_list_key, section, required,
                           applies_to, show_in_list, is_system, active, sort_order
                    FROM profile_fields WHERE firm_id = %(t)s AND is_system AND created_by IS NULL ON CONFLICT DO NOTHING""", p)
    # Template and schedule ids are database-wide keys, so the copies get the new firm's number on the end.
    conn.execute("""INSERT INTO matter_templates (firm_id, template_id, name, description, matter_types, access_mode, default_profile,
                                                  is_system, active, sort_order)
                    SELECT %(f)s, template_id || '-' || %(sfx)s, name, description, matter_types, access_mode, default_profile,
                           is_system, active, sort_order
                    FROM matter_templates WHERE firm_id = %(t)s AND is_system ON CONFLICT DO NOTHING""", p)
    conn.execute("""INSERT INTO matter_template_folders (firm_id, template_id, path, creation, purpose, fixed, sort_order, default_class)
                    SELECT %(f)s, f.template_id || '-' || %(sfx)s, f.path, f.creation, f.purpose, f.fixed, f.sort_order, f.default_class
                    FROM matter_template_folders f JOIN matter_templates t ON t.template_id = f.template_id
                    WHERE f.firm_id = %(t)s AND t.is_system""", p)
    conn.execute("""INSERT INTO retention_schedules (firm_id, schedule_id, name, description, years, starts_from, action, matter_types,
                                                     is_default, active)
                    SELECT %(f)s, schedule_id || '-' || %(sfx)s, name, description, years, starts_from, action, matter_types,
                           is_default, active
                    FROM retention_schedules WHERE firm_id = %(t)s AND is_default AND created_by IS NULL ON CONFLICT DO NOTHING""", p)


def _seed_roles(conn, firm_id: str) -> None:
    for key, (name, description, permissions) in catalog.DEFAULT_ROLES.items():
        conn.execute("INSERT INTO firm_roles (firm_id, role_key, name, description, is_system) VALUES (%s, %s, %s, %s, true)"
                     " ON CONFLICT DO NOTHING", (firm_id, key, name, description))
        for perm in permissions:
            conn.execute("INSERT INTO role_permissions (firm_id, role_key, permission) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                         (firm_id, key, perm))


def create_firm(conn, *, name: str, slug: str, admin_name: str, admin_email: str, domains: list[str] | None = None,
                office: str | None = None, template_firm: str | None = None) -> NewFirm:
    """Make a firm and its first administrator. ``conn`` must be the owner login (``connect("system")``)."""
    name = " ".join((name or "").split())
    slug = (slug or "").strip().lower()
    admin_email = (admin_email or "").strip().lower()
    domains = sorted({d.strip().lower().lstrip("@") for d in (domains or []) if d.strip()})
    if not 2 <= len(name) <= 120:
        raise FirmError("Give the firm a name of 2 to 120 characters")
    if not SLUG.match(slug) or slug == "system":
        raise FirmError("The short name is 2 to 41 lower-case letters, digits or hyphens")
    if "@" not in admin_email or not admin_name.strip():
        raise FirmError("The first administrator needs a name and an email address")
    if conn.execute("SELECT 1 FROM firms WHERE slug = %s", (slug,)).fetchone():
        raise FirmError(f"There is already a firm called {slug}")
    for d in domains:
        if not _DOMAIN.match(d) or d in _PUBLIC_MAIL:
            raise FirmError(f"{d} cannot be a firm's sign-in domain")
    taken = conn.execute("SELECT domain FROM firm_domains WHERE domain = ANY(%s)", (domains,)).fetchall()
    if taken:
        raise FirmError("Already used by another firm: " + ", ".join(r["domain"] for r in taken))

    firm_id = "FIRM-%05d" % conn.execute("SELECT nextval('firm_id_seq') AS n").fetchone()["n"]
    template = template_firm or settings.default_firm_id
    # The shipped lists come from a firm that has them: not the new firm itself (DEFAULT_FIRM_ID may already name it).
    if template == firm_id or not conn.execute("SELECT 1 FROM lookup_lists WHERE firm_id = %s AND is_system LIMIT 1", (template,)).fetchone():
        row = conn.execute("SELECT firm_id FROM lookup_lists WHERE is_system AND firm_id <> %s ORDER BY firm_id LIMIT 1", (firm_id,)).fetchone()
        template = row["firm_id"] if row else template
    with use_firm(firm_id):
        conn.execute("SELECT set_config('app.firm_id', %s, true)", (firm_id,))  # defaults on any row below
        # A new firm starts on the deployment's embedding model (DEFAULT_EMBEDDING_PROFILE); it has no vectors yet.
        conn.execute("INSERT INTO firms (firm_id, name, slug, embedding_profile) VALUES (%s, %s, %s, %s)",
                     (firm_id, name, slug, settings.default_embedding_profile))
        conn.execute("INSERT INTO firm_profile (firm_id, name, office, tenant_id) VALUES (%s, %s, %s, %s)", (firm_id, name, office, slug))
        for d in domains:
            conn.execute("INSERT INTO firm_domains (domain, firm_id) VALUES (%s, %s)", (d, firm_id))
        conn.execute("INSERT INTO webhook_cursor (firm_id, only_row, last_seq) VALUES (%s, true, (SELECT last_value FROM audit_events_seq))",
                     (firm_id,))
        _seed_roles(conn, firm_id)
        _copy_shipped_configuration(conn, firm_id, template)
        member_id = "MEM-%05d" % conn.execute("SELECT nextval('member_id_seq') AS n").fetchone()["n"]
        conn.execute("""INSERT INTO members (firm_id, member_id, name, role, email, is_lawyer)
                        VALUES (%s, %s, %s, 'Administrator', %s, false)""", (firm_id, member_id, admin_name.strip(), admin_email))
        conn.execute("INSERT INTO member_roles (firm_id, member_id, role_key, granted_by) VALUES (%s, %s, 'firm_admin', 'system')",
                     (firm_id, member_id))
        conn.commit()
    from app.audit import events as audit

    with use_firm(firm_id):
        audit.record("firm.create", member_id=None, object_type="firm", object_id=firm_id,
                     detail={"name": name, "slug": slug, "domains": domains, "admin": member_id})
    return NewFirm(firm_id=firm_id, admin_member_id=member_id)


def firm_summary(conn, firm_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT firm_id, name, slug, status, created_at FROM firms WHERE firm_id = %s", (firm_id,)).fetchone()
    if row is None:
        raise FirmError("No such firm")
    out = dict(row)
    out["domains"] = [r["domain"] for r in conn.execute("SELECT domain FROM firm_domains WHERE firm_id = %s ORDER BY domain", (firm_id,))]
    out["members"] = conn.execute("SELECT count(*) AS n FROM members WHERE firm_id = %s", (firm_id,)).fetchone()["n"]
    return out


def set_status(conn, firm_id: str, status: str) -> None:
    """Suspend a firm (nobody in it can sign in) or bring it back."""
    if status not in ("active", "suspended"):
        raise FirmError("A firm is active or suspended")
    if conn.execute("UPDATE firms SET status = %s WHERE firm_id = %s AND status <> 'system'", (status, firm_id)).rowcount == 0:
        raise FirmError("No such firm")
    conn.commit()


_DOMAIN = re.compile(r"^(?=.{3,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
# Addresses anyone can get: a firm claiming one would capture everyone who signs in with it.
_PUBLIC_MAIL = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com", "icloud.com",
                "proton.me", "protonmail.com", "aol.com", "gmx.com", "mail.com", "zoho.com", "yandex.com"}


def add_domain(conn, firm_id: str, domain: str) -> None:
    """Say that people with this email domain belong to the firm. The operator confirms the firm owns it."""
    domain = (domain or "").strip().lower().lstrip("@")
    if not _DOMAIN.match(domain):
        raise FirmError(f"{domain!r} is not a domain name")
    if domain in _PUBLIC_MAIL:
        raise FirmError(f"{domain} is a public mail service; it cannot belong to one firm")
    if conn.execute("SELECT 1 FROM firms WHERE firm_id = %s AND status <> 'system'", (firm_id,)).fetchone() is None:
        raise FirmError("No such firm")
    owner = conn.execute("SELECT firm_id FROM firm_domains WHERE domain = %s", (domain,)).fetchone()
    if owner and owner["firm_id"] != firm_id:
        raise FirmError(f"{domain} already belongs to {owner['firm_id']}")
    conn.execute("INSERT INTO firm_domains (domain, firm_id, verified_at) VALUES (%s, %s, now()) ON CONFLICT (domain) DO NOTHING",
                 (domain, firm_id))
    conn.commit()


def remove_domain(conn, firm_id: str, domain: str) -> None:
    if conn.execute("DELETE FROM firm_domains WHERE domain = %s AND firm_id = %s", ((domain or "").strip().lower(), firm_id)).rowcount == 0:
        raise FirmError("That domain is not the firm's")
    conn.commit()
