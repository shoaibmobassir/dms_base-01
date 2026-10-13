"""Matter templates (plan 21 S6): the folder tree and starting values a new matter gets.

A template never deletes anything. Applying one (at creation, or again later) only adds
the folders that are missing, so it is safe to re-apply after a template changes.
"""
from __future__ import annotations

import json
from typing import Any

from app import access
from app.audit import events as audit
from app.firm import FirmError, emit, guard, lookups, new_id, one, profile_fields
from app.workspaces import clean_path

PERMISSION = "settings.manage"
CREATION = ("with_matter", "optional")
PURPOSES = ("documents", "email")
MAX_FOLDERS = 300
MAX_DEPTH = 6


def _template(conn, template_id: str) -> dict:
    row = one(conn, "SELECT * FROM matter_templates WHERE template_id = %s", (template_id,))
    if row is None:
        raise FirmError(404, "No such template")
    return row


def _folders(conn, template_id: str) -> list[dict]:
    return [
        {"path": r["path"], "creation": r["creation"], "purpose": r["purpose"], "fixed": r["fixed"], "default_class": r["default_class"]}
        for r in conn.execute(
            "SELECT path, creation, purpose, fixed, default_class FROM matter_template_folders WHERE template_id = %s ORDER BY sort_order, path",
            (template_id,),
        ).fetchall()
    ]


def _public(conn, t: dict) -> dict:
    return {
        "template_id": t["template_id"], "name": t["name"], "description": t["description"], "matter_types": t["matter_types"],
        "access_mode": t["access_mode"], "default_profile": t["default_profile"] or {}, "is_system": t["is_system"],
        "active": t["active"], "folders": _folders(conn, t["template_id"]),
        "matter_count": one(conn, "SELECT count(*) AS n FROM matters WHERE template_id = %s", (t["template_id"],))["n"],
    }


def list_templates(conn, *, include_inactive: bool = False) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM matter_templates WHERE (%s OR active) ORDER BY sort_order, lower(name)", (include_inactive,)
    ).fetchall()
    return [_public(conn, r) for r in rows]


def get_template(conn, template_id: str) -> dict:
    return _public(conn, _template(conn, template_id))


def suggest(conn, matter_type: str | None) -> str | None:
    """The template offered first for a matter type: one that names the type, else the general one."""
    rows = conn.execute("SELECT template_id, matter_types FROM matter_templates WHERE active ORDER BY sort_order, lower(name)").fetchall()
    wanted = (matter_type or "").strip().lower()
    for r in rows:
        if wanted and wanted in [t.lower() for t in r["matter_types"]]:
            return r["template_id"]
    for r in rows:
        if not r["matter_types"]:
            return r["template_id"]
    return None


# ── defining templates ───────────────────────────────────────────────────────

def _clean_name(value: Any) -> str:
    text = " ".join(str(value or "").split())
    if not text or len(text) > 120:
        raise FirmError(422, "Give the template a name of at most 120 characters")
    return text


def _clean_types(conn, value: Any) -> list[str]:
    if value in (None, []):
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise FirmError(422, "matter_types must be a list of matter types")
    known = set(lookups.labels(conn, "matter_type").values())
    unknown = [v for v in value if v not in known]
    if unknown:
        raise FirmError(422, f"Not a matter type: {', '.join(unknown[:5])}")
    return list(dict.fromkeys(value))


def _clean_folders(folders: Any) -> list[dict]:
    """Validated folder rows in the order given, with any missing parent folders added in front of their children."""
    if not isinstance(folders, list):
        raise FirmError(422, "folders must be a list")
    out: dict[str, dict] = {}
    for item in folders:
        if not isinstance(item, dict):
            raise FirmError(422, "Each folder is an object with a path")
        path = clean_path(item.get("path"))
        if not path:
            raise FirmError(422, "Name each folder")
        if path.count("/") >= MAX_DEPTH:
            raise FirmError(422, f"Folders can be nested at most {MAX_DEPTH} deep")
        creation = item.get("creation") or "with_matter"
        purpose = item.get("purpose") or "documents"
        if creation not in CREATION:
            raise FirmError(422, f"creation must be one of {', '.join(CREATION)}")
        if purpose not in PURPOSES:
            raise FirmError(422, f"purpose must be one of {', '.join(PURPOSES)}")
        if path.lower() in {p.lower() for p in out}:
            raise FirmError(422, f"The folder '{path}' is listed twice")
        parts = path.split("/")
        for i in range(1, len(parts)):  # a child cannot exist without its parents
            parent = "/".join(parts[:i])
            if parent.lower() not in {p.lower() for p in out}:
                out[parent] = {"path": parent, "creation": creation, "purpose": purpose, "fixed": False,
                               "default_class": "Email" if purpose == "email" else None}
        out[path] = {"path": path, "creation": creation, "purpose": purpose, "fixed": bool(item.get("fixed")),
                     # An email folder files email unless the template says otherwise.
                     "default_class": (str(item.get("default_class") or "").strip()[:200] or ("Email" if purpose == "email" else None))}
    if len(out) > MAX_FOLDERS:
        raise FirmError(422, f"A template can hold at most {MAX_FOLDERS} folders")
    # A folder made with the matter cannot sit under one that is only optional.
    for path, row in out.items():
        parts = path.split("/")
        for i in range(1, len(parts)):
            parent = out["/".join(parts[:i])] if "/".join(parts[:i]) in out else None
            if parent and parent["creation"] == "optional" and row["creation"] == "with_matter":
                raise FirmError(422, f"'{path}' is made with the matter but sits under the optional folder '{parent['path']}'")
    return list(out.values())


def _write_folders(conn, template_id: str, folders: list[dict]) -> None:
    conn.execute("DELETE FROM matter_template_folders WHERE template_id = %s", (template_id,))
    for i, f in enumerate(folders, start=1):
        conn.execute(
            "INSERT INTO matter_template_folders (template_id, path, creation, purpose, fixed, sort_order, default_class) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (template_id, f["path"], f["creation"], f["purpose"], f["fixed"], i * 10, f.get("default_class")),
        )


def _name_taken(conn, name: str, except_id: str | None = None) -> bool:
    return one(conn, "SELECT 1 AS ok FROM matter_templates WHERE lower(btrim(name)) = lower(%s) AND template_id IS DISTINCT FROM %s",
               (name, except_id)) is not None


@guard
def create_template(conn, member_id: str | None, data: dict) -> dict:
    access.require_permission(conn, member_id, PERMISSION)
    name = _clean_name(data.get("name"))
    if _name_taken(conn, name):
        raise FirmError(409, "A template with that name already exists")
    mode = data.get("access_mode")
    if mode is not None and mode not in access.MODES:
        raise FirmError(422, f"access_mode must be one of {', '.join(access.MODES)}")
    profile = profile_fields.clean_values(conn, "matter", data.get("default_profile"))
    folders = _clean_folders(data.get("folders") or [])
    template_id = new_id("TPL")
    with conn.transaction():
        conn.execute(
            """INSERT INTO matter_templates (template_id, name, description, matter_types, access_mode, default_profile, sort_order, created_by)
               VALUES (%s, %s, %s, %s, %s, %s::jsonb, (SELECT coalesce(max(sort_order), 0) + 10 FROM matter_templates WHERE sort_order < 90), %s)""",
            (template_id, name, str(data.get("description") or "").strip()[:500], _clean_types(conn, data.get("matter_types")), mode,
             json.dumps(profile, default=str), member_id),
        )
        _write_folders(conn, template_id, folders)
        emit(conn, "matter_templates.changed", "matter_template", template_id, actor=member_id, payload={"created": True})
    conn.commit()
    audit.record("matter_template.create", member_id=member_id, object_type="matter_template", object_id=template_id,
                 detail={"name": name, "folders": len(folders)})
    return get_template(conn, template_id)


@guard
def update_template(conn, member_id: str | None, template_id: str, changes: dict) -> dict:
    """Change a template. Matters already made from it are not touched; re-apply it to add new folders to them."""
    access.require_permission(conn, member_id, PERMISSION)
    current = _template(conn, template_id)
    allowed = {"name", "description", "matter_types", "access_mode", "default_profile", "active", "folders"}
    unknown = set(changes) - allowed
    if unknown:
        raise FirmError(422, f"Cannot change: {', '.join(sorted(unknown))}")
    sets: list[str] = []
    params: list[Any] = []
    folders = None
    for key, value in changes.items():
        if key == "folders":
            folders = _clean_folders(value)
            continue
        if key == "name":
            value = _clean_name(value)
            if _name_taken(conn, value, template_id):
                raise FirmError(409, "A template with that name already exists")
        elif key == "description":
            value = str(value or "").strip()[:500]
        elif key == "matter_types":
            value = _clean_types(conn, value)
        elif key == "access_mode":
            if value is not None and value not in access.MODES:
                raise FirmError(422, f"access_mode must be one of {', '.join(access.MODES)}")
        elif key == "active":
            if not isinstance(value, bool):
                raise FirmError(422, "active must be true or false")
        elif key == "default_profile":
            sets.append("default_profile = %s::jsonb")
            params.append(json.dumps(profile_fields.clean_values(conn, "matter", value), default=str))
            continue
        sets.append(f"{key} = %s")
        params.append(value)
    with conn.transaction():
        if sets:
            conn.execute(f"UPDATE matter_templates SET {', '.join(sets)}, updated_at = now() WHERE template_id = %s", (*params, template_id))
        if folders is not None:
            _write_folders(conn, template_id, folders)
            conn.execute("UPDATE matter_templates SET updated_at = now() WHERE template_id = %s", (template_id,))
        emit(conn, "matter_templates.changed", "matter_template", template_id, actor=member_id, payload={"changed": sorted(changes)})
    conn.commit()
    audit.record("matter_template.update", member_id=member_id, object_type="matter_template", object_id=template_id,
                 detail={"name": current["name"], "changed": sorted(changes), "folders": len(folders) if folders is not None else None})
    return get_template(conn, template_id)


@guard
def delete_template(conn, member_id: str | None, template_id: str) -> None:
    access.require_permission(conn, member_id, PERMISSION)
    current = _template(conn, template_id)
    if current["is_system"]:
        raise FirmError(409, "This template is part of the product; retire it instead of deleting it")
    used = one(conn, "SELECT count(*) AS n FROM matters WHERE template_id = %s", (template_id,))["n"]
    if used:
        raise FirmError(409, f"{used} matter(s) were made from this template; retire it instead", {"in_use": used})
    with conn.transaction():
        conn.execute("DELETE FROM matter_templates WHERE template_id = %s", (template_id,))
        emit(conn, "matter_templates.changed", "matter_template", template_id, actor=member_id, payload={"deleted": True})
    conn.commit()
    audit.record("matter_template.delete", member_id=member_id, object_type="matter_template", object_id=template_id,
                 detail={"name": current["name"]})


# ── applying a template to a matter ──────────────────────────────────────────

def add_folders(conn, actor: str | None, matter_id: str, template_id: str, optional_paths: list[str] | None = None) -> list[str]:
    """Add the template's folders that the matter does not have yet (never removes or renames any).

    Folders marked "with the matter" are always added; an optional folder is added when it is named in
    ``optional_paths`` (its parents come with it). Runs in the caller's transaction. Returns the paths added.
    """
    rows = _folders(conn, template_id)
    by_path = {r["path"]: r for r in rows}
    chosen = {clean_path(p) for p in (optional_paths or [])}
    unknown = [p for p in chosen if p not in by_path]
    if unknown:
        raise FirmError(422, f"Not a folder of this template: {', '.join(sorted(unknown)[:5])}")
    wanted: list[dict] = []
    for r in rows:
        if r["creation"] == "with_matter" or r["path"] in chosen or any(c.startswith(r["path"] + "/") for c in chosen):
            wanted.append(r)
    existing = {r["path"].lower() for r in conn.execute(
        "SELECT path FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (matter_id,)).fetchall()}
    added: list[str] = []
    for r in wanted:
        if r["path"].lower() in existing:
            continue
        conn.execute(
            """INSERT INTO workspace_folders (container_kind, container_id, path, created_by, from_template, fixed, purpose, default_class)
               VALUES ('matter', %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
            (matter_id, r["path"], actor, template_id, r["fixed"], r["purpose"], r["default_class"]),
        )
        added.append(r["path"])
    return added


def for_matter(conn, matter_id: str) -> dict:
    """The matter's template and the optional folders it has not added yet."""
    row = one(conn, "SELECT template_id FROM matters WHERE matter_id = %s", (matter_id,))
    if row is None or not row["template_id"] or one(conn, "SELECT 1 AS ok FROM matter_templates WHERE template_id = %s", (row["template_id"],)) is None:
        return {"template": None, "missing": [], "optional": []}
    template = get_template(conn, row["template_id"])
    have = {r["path"].lower() for r in conn.execute(
        "SELECT path FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (matter_id,)).fetchall()}
    return {
        "template": {"template_id": template["template_id"], "name": template["name"]},
        # Added to the template after this matter was made: "re-apply" brings them in.
        "missing": [f["path"] for f in template["folders"] if f["creation"] == "with_matter" and f["path"].lower() not in have],
        "optional": [f["path"] for f in template["folders"] if f["creation"] == "optional" and f["path"].lower() not in have],
    }


@guard
def apply_to_matter(conn, actor: str | None, matter_id: str, template_id: str | None, optional_paths: list[str] | None = None) -> dict:
    """Apply (or re-apply) a template to an existing matter: adds missing folders only."""
    from app.firm import require_level

    require_level(conn, actor, matter_id, "manage")
    matter = one(conn, "SELECT template_id, status FROM matters WHERE matter_id = %s", (matter_id,))
    if matter["status"] in ("Closed", "Archived"):
        raise FirmError(409, "A closed matter's folders are not changed; reopen it first")
    template_id = template_id or matter["template_id"]
    if not template_id:
        raise FirmError(422, "Choose a template")
    template = _template(conn, template_id)
    if not template["active"] and template_id != matter["template_id"]:
        raise FirmError(409, "That template is retired")
    with conn.transaction():
        added = add_folders(conn, actor, matter_id, template_id, optional_paths)
        conn.execute("UPDATE matters SET template_id = %s, updated_at = now() WHERE matter_id = %s", (template_id, matter_id))
        emit(conn, "matter.template_applied", "matter", matter_id, actor=actor, matter_id=matter_id,
             payload={"template_id": template_id, "added": len(added)})
    conn.commit()
    audit.record("matter.template_applied", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"template_id": template_id, "template": template["name"], "added": added})
    return {"matter_id": matter_id, "added": added, **for_matter(conn, matter_id)}
