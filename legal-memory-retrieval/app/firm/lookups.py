"""Pick-lists a firm admin maintains (plan 21 S2): document classes, statuses, matter types,
practice areas, courts and any list the firm adds for its own profile fields.

A value is never deleted, only retired: old records keep showing it, new records cannot
pick it. A locked list (matter statuses) is one the code depends on, so its values can be
reworded but not added or retired.
"""
from __future__ import annotations

import json
import re
from typing import Any

from app import access
from app.audit import events as audit
from app.firm import FirmError, emit, guard

PERMISSION = "settings.manage"
_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,63}$")
_LIST_RE = re.compile(r"^[a-z][a-z0-9_]{1,48}$")
MAX_VALUES_PER_LIST = 5000


def slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:64]


def _list(conn, list_key: str) -> dict:
    row = conn.execute("SELECT * FROM lookup_lists WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s", (list_key,)).fetchone()
    if row is None:
        raise FirmError(404, "No such list")
    return row


def _value(conn, list_key: str, value_key: str) -> dict:
    row = conn.execute(
        "SELECT * FROM lookup_values WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s AND value_key = %s", (list_key, value_key)
    ).fetchone()
    if row is None:
        raise FirmError(404, "No such value in this list")
    return row


def _public(v: dict) -> dict:
    return {
        "value_key": v["value_key"], "label": v["label"], "parent_value_key": v["parent_value_key"],
        "sort_order": v["sort_order"], "active": v["active"], "attrs": v["attrs"] or {},
    }


def all_lists(conn, *, include_inactive: bool = False) -> list[dict]:
    lists = conn.execute(
        "SELECT list_key, name, description, is_system, is_locked FROM lookup_lists WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) ORDER BY is_system DESC, name"
    ).fetchall()
    values = conn.execute(
        "SELECT * FROM lookup_values WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND (%s OR active) ORDER BY list_key, sort_order, lower(label)",
        (include_inactive,),
    ).fetchall()
    by_list: dict[str, list[dict]] = {}
    for v in values:
        by_list.setdefault(v["list_key"], []).append(_public(v))
    return [{**dict(l), "values": by_list.get(l["list_key"], [])} for l in lists]


def one_list(conn, list_key: str, *, include_inactive: bool = False) -> dict:
    head = _list(conn, list_key)
    values = conn.execute(
        "SELECT * FROM lookup_values WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s AND (%s OR active) ORDER BY sort_order, lower(label)",
        (list_key, include_inactive),
    ).fetchall()
    return {
        "list_key": head["list_key"], "name": head["name"], "description": head["description"],
        "is_system": head["is_system"], "is_locked": head["is_locked"], "values": [_public(v) for v in values],
    }


def labels(conn, list_key: str) -> dict[str, str]:
    """value_key -> label, including retired values (for showing old records)."""
    return {
        r["value_key"]: r["label"]
        for r in conn.execute("SELECT value_key, label FROM lookup_values WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s", (list_key,)).fetchall()
    }


def is_active_value(conn, list_key: str, value_key: str) -> bool:
    row = conn.execute(
        "SELECT active FROM lookup_values WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s AND value_key = %s", (list_key, value_key)
    ).fetchone()
    return bool(row and row["active"])


def _clean_label(label: str) -> str:
    text = " ".join((label or "").split())
    if not text:
        raise FirmError(422, "Enter a name for the value")
    if len(text) > 200:
        raise FirmError(422, "A value's name can be at most 200 characters")
    return text


def _label_taken(conn, list_key: str, label: str, *, except_key: str | None = None) -> bool:
    row = conn.execute(
        """SELECT value_key FROM lookup_values
           WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s AND lower(btrim(label)) = lower(%s) AND value_key IS DISTINCT FROM %s""",
        (list_key, label, except_key),
    ).fetchone()
    return row is not None


def _check_parent(conn, list_key: str, value_key: str | None, parent: str | None) -> None:
    if parent is None:
        return
    if parent == value_key:
        raise FirmError(422, "A value cannot sit under itself")
    seen = {value_key}
    cursor: str | None = parent
    while cursor is not None:
        if cursor in seen:
            raise FirmError(422, "That would make the values sit under each other in a loop")
        seen.add(cursor)
        cursor = _value(conn, list_key, cursor)["parent_value_key"]


@guard
def create_list(conn, member_id: str | None, list_key: str, name: str, description: str = "") -> dict:
    access.require_permission(conn, member_id, PERMISSION)
    if not _LIST_RE.match(list_key or ""):
        raise FirmError(422, "A list key is lower-case letters, digits and underscores, starting with a letter")
    name = _clean_label(name)
    if conn.execute("SELECT 1 FROM lookup_lists WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s", (list_key,)).fetchone():
        raise FirmError(409, "A list with that key already exists")
    with conn.transaction():
        conn.execute(
            "INSERT INTO lookup_lists (list_key, name, description, created_by) VALUES (%s, %s, %s, %s)",
            (list_key, name, (description or "").strip()[:500], member_id),
        )
        emit(conn, "lookups.changed", "lookup_list", list_key, actor=member_id, payload={"created": True})
    conn.commit()
    audit.record("lookup.list.create", member_id=member_id, object_type="lookup_list", object_id=list_key, detail={"name": name})
    return one_list(conn, list_key)


@guard
def delete_list(conn, member_id: str | None, list_key: str) -> None:
    access.require_permission(conn, member_id, PERMISSION)
    head = _list(conn, list_key)
    if head["is_system"]:
        raise FirmError(409, "This list is part of the product and cannot be deleted")
    in_use = conn.execute(
        "SELECT to_regclass('profile_fields') IS NOT NULL AS has_fields"
    ).fetchone()["has_fields"] and conn.execute(
        "SELECT 1 FROM profile_fields WHERE lookup_list_key = %s LIMIT 1", (list_key,)
    ).fetchone()
    if in_use:
        raise FirmError(409, "A profile field uses this list; remove the field first")
    with conn.transaction():
        conn.execute("DELETE FROM lookup_lists WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s", (list_key,))
        emit(conn, "lookups.changed", "lookup_list", list_key, actor=member_id, payload={"deleted": True})
    conn.commit()
    audit.record("lookup.list.delete", member_id=member_id, object_type="lookup_list", object_id=list_key, detail={"name": head["name"]})


@guard
def add_value(conn, member_id: str | None, list_key: str, label: str, *, value_key: str | None = None,
              parent_value_key: str | None = None, attrs: dict[str, Any] | None = None) -> dict:
    access.require_permission(conn, member_id, PERMISSION)
    head = _list(conn, list_key)
    if head["is_locked"]:
        raise FirmError(409, "This list's values are fixed; you can reword them but not add to them")
    label = _clean_label(label)
    key = value_key or slug(label)
    if not _KEY_RE.match(key):
        raise FirmError(422, "Give the value a name with at least one letter or digit")
    if conn.execute("SELECT 1 FROM lookup_values WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s AND value_key = %s", (list_key, key)).fetchone():
        raise FirmError(409, "This list already has a value with that key")
    if _label_taken(conn, list_key, label):
        raise FirmError(409, "This list already has a value with that name")
    count = conn.execute("SELECT count(*) AS n FROM lookup_values WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s", (list_key,)).fetchone()["n"]
    if count >= MAX_VALUES_PER_LIST:
        raise FirmError(409, f"A list can hold at most {MAX_VALUES_PER_LIST} values")
    _check_parent(conn, list_key, key, parent_value_key)
    with conn.transaction():
        conn.execute(
            """INSERT INTO lookup_values (list_key, value_key, label, parent_value_key, sort_order, attrs, created_by)
               VALUES (%s, %s, %s, %s,
                       (SELECT coalesce(max(sort_order), 0) + 10 FROM lookup_values WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s), %s::jsonb, %s)""",
            (list_key, key, label, parent_value_key, list_key, json.dumps(attrs or {}), member_id),
        )
        emit(conn, "lookups.changed", "lookup_list", list_key, actor=member_id, payload={"added": key})
    conn.commit()
    audit.record("lookup.value.add", member_id=member_id, object_type="lookup_value", object_id=f"{list_key}/{key}", detail={"label": label})
    return _public(_value(conn, list_key, key))


@guard
def update_value(conn, member_id: str | None, list_key: str, value_key: str, changes: dict[str, Any]) -> dict:
    access.require_permission(conn, member_id, PERMISSION)
    head = _list(conn, list_key)
    current = _value(conn, list_key, value_key)
    allowed = {"label", "active", "sort_order", "parent_value_key", "attrs"}
    unknown = set(changes) - allowed
    if unknown:
        raise FirmError(422, f"Cannot change: {', '.join(sorted(unknown))}")
    sets: list[str] = []
    params: list[Any] = []
    if "label" in changes:
        label = _clean_label(changes["label"])
        if _label_taken(conn, list_key, label, except_key=value_key):
            raise FirmError(409, "This list already has a value with that name")
        sets.append("label = %s")
        params.append(label)
    if "active" in changes:
        if not isinstance(changes["active"], bool):
            raise FirmError(422, "active must be true or false")
        if head["is_locked"] and not changes["active"]:
            raise FirmError(409, "This list's values are fixed; they cannot be retired")
        sets.append("active = %s")
        params.append(changes["active"])
    if "sort_order" in changes:
        if isinstance(changes["sort_order"], bool) or not isinstance(changes["sort_order"], int):
            raise FirmError(422, "sort_order must be a whole number")
        sets.append("sort_order = %s")
        params.append(changes["sort_order"])
    if "parent_value_key" in changes:
        _check_parent(conn, list_key, value_key, changes["parent_value_key"])
        sets.append("parent_value_key = %s")
        params.append(changes["parent_value_key"])
    if "attrs" in changes:
        if not isinstance(changes["attrs"], dict):
            raise FirmError(422, "attrs must be an object")
        sets.append("attrs = %s::jsonb")
        params.append(json.dumps(changes["attrs"]))
    if not sets:
        return _public(current)
    with conn.transaction():
        conn.execute(
            f"UPDATE lookup_values SET {', '.join(sets)}, updated_at = now() WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s AND value_key = %s",
            (*params, list_key, value_key),
        )
        emit(conn, "lookups.changed", "lookup_list", list_key, actor=member_id, payload={"changed": value_key})
    conn.commit()
    audit.record("lookup.value.update", member_id=member_id, object_type="lookup_value", object_id=f"{list_key}/{value_key}",
                 detail={k: changes[k] for k in changes if k != "attrs"})
    return _public(_value(conn, list_key, value_key))


@guard
def reorder(conn, member_id: str | None, list_key: str, value_keys: list[str]) -> dict:
    """Set the order of a list: ``value_keys`` first, in that order; anything left out keeps its place after them."""
    access.require_permission(conn, member_id, PERMISSION)
    _list(conn, list_key)
    if len(set(value_keys)) != len(value_keys):
        raise FirmError(422, "The same value is listed twice")
    known = set(labels(conn, list_key))
    missing = [k for k in value_keys if k not in known]
    if missing:
        raise FirmError(422, f"Not in this list: {', '.join(missing[:5])}")
    with conn.transaction():
        for position, key in enumerate(value_keys, start=1):
            conn.execute(
                "UPDATE lookup_values SET sort_order = %s, updated_at = now() WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s AND value_key = %s",
                (position * 10, list_key, key),
            )
        rest = [k for k in known - set(value_keys)]
        if rest:
            conn.execute(
                """UPDATE lookup_values v SET sort_order = %s + o.rn * 10
                   FROM (SELECT value_key, row_number() OVER (ORDER BY sort_order, lower(label)) AS rn
                         FROM lookup_values WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND list_key = %s AND value_key = ANY(%s)) o
                   WHERE v.firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), v.firm_id) AND v.list_key = %s AND v.value_key = o.value_key""",
                (len(value_keys) * 10, list_key, rest, list_key),
            )
        emit(conn, "lookups.changed", "lookup_list", list_key, actor=member_id, payload={"reordered": True})
    conn.commit()
    audit.record("lookup.list.reorder", member_id=member_id, object_type="lookup_list", object_id=list_key, detail={"count": len(value_keys)})
    return one_list(conn, list_key, include_inactive=True)
