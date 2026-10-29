"""Profile fields (plan 21 S5): what a firm records about a matter, a document or a client.

``profile_fields`` defines the fields (ours and the firm's own); the values live in the
record's ``profile`` JSONB column. Every write goes through :func:`clean_values`, so a
profile only ever holds keys that are defined and values of the right kind.

A field is never deleted while any record holds a value for it: it is retired, which
hides it from forms but keeps showing the old value on records that have one.
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from app import access
from app.audit import events as audit
from app.firm import FirmError, emit, guard, lookups

PERMISSION = "settings.manage"
SCOPES = ("matter", "document", "client")
TABLE = {"matter": "matters", "document": "documents", "client": "clients"}
KINDS = ("text", "long_text", "number", "money", "date", "yes_no", "choice", "multi_choice", "person", "list")
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,48}$")
MAX_FIELDS_PER_SCOPE = 200
MAX_LIST_ITEMS = 50


def _scope(scope: str) -> str:
    if scope not in SCOPES:
        raise FirmError(422, f"scope must be one of {', '.join(SCOPES)}")
    return scope


def _public(f: dict) -> dict:
    return {k: f[k] for k in ("scope", "field_key", "label", "help", "kind", "lookup_list_key", "section", "required",
                              "applies_to", "show_in_list", "is_system", "active", "sort_order")}


def definitions(conn, scope: str, *, include_inactive: bool = False) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM profile_fields WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND scope = %s AND (%s OR active) ORDER BY sort_order, lower(label)",
        (_scope(scope), include_inactive),
    ).fetchall()
    return [_public(r) for r in rows]


def _field(conn, scope: str, field_key: str) -> dict:
    row = conn.execute("SELECT * FROM profile_fields WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND scope = %s AND field_key = %s", (_scope(scope), field_key)).fetchone()
    if row is None:
        raise FirmError(404, "No such field")
    return row


# ── values ───────────────────────────────────────────────────────────────────

def _empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or (isinstance(value, list) and not value)


def _one(conn, field: dict, value: Any, previous: Any) -> Any:
    """``value`` as this field's kind, or FirmError(422) saying what is wrong, in the field's own words."""
    label, kind = field["label"], field["kind"]
    if kind in ("text", "long_text"):
        if not isinstance(value, str):
            raise FirmError(422, f"{label}: enter text")
        text = value.strip() if kind == "text" else value.strip("\n")
        limit = 500 if kind == "text" else 10000
        if len(text) > limit:
            raise FirmError(422, f"{label}: at most {limit} characters")
        return text
    if kind in ("number", "money"):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise FirmError(422, f"{label}: enter a number")
        if value != value or value in (float("inf"), float("-inf")):
            raise FirmError(422, f"{label}: enter a number")
        if kind == "money" and value < 0:
            raise FirmError(422, f"{label}: cannot be negative")
        return value
    if kind == "date":
        try:
            return date.fromisoformat(str(value)[:10]).isoformat() if isinstance(value, (str, date)) else _bad_date()
        except ValueError:
            raise FirmError(422, f"{label}: enter a date as YYYY-MM-DD") from None
    if kind == "yes_no":
        if not isinstance(value, bool):
            raise FirmError(422, f"{label}: choose yes or no")
        return value
    if kind == "choice":
        if not isinstance(value, str):
            raise FirmError(422, f"{label}: choose one of the listed values")
        # A value retired from its list stays valid on a record that already has it.
        if value != previous and not lookups.is_active_value(conn, field["lookup_list_key"], value):
            raise FirmError(422, f"{label}: choose one of the listed values")
        return value
    if kind == "multi_choice":
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value) or len(value) > MAX_LIST_ITEMS:
            raise FirmError(422, f"{label}: choose from the listed values")
        kept = set(previous or []) if isinstance(previous, list) else set()
        out: list[str] = []
        for v in value:
            if v not in kept and not lookups.is_active_value(conn, field["lookup_list_key"], v):
                raise FirmError(422, f"{label}: choose from the listed values")
            if v not in out:
                out.append(v)
        return out
    if kind == "person":
        if not isinstance(value, str) or conn.execute("SELECT 1 FROM members WHERE member_id = %s", (value,)).fetchone() is None:
            raise FirmError(422, f"{label}: choose a person from the firm")
        return value
    if kind == "list":
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise FirmError(422, f"{label}: enter a list of names")
        items = [v.strip() for v in value if v.strip()]
        if len(items) > MAX_LIST_ITEMS or any(len(v) > 300 for v in items):
            raise FirmError(422, f"{label}: at most {MAX_LIST_ITEMS} entries of 300 characters")
        return list(dict.fromkeys(items))
    raise FirmError(500, f"Unknown field kind {kind}")  # pragma: no cover - guarded by the table CHECK


def _bad_date():
    raise ValueError


def clean_values(conn, scope: str, changes: dict[str, Any] | None, existing: dict[str, Any] | None = None, *,
                 applies: str | None = None, enforce_required: bool = False) -> dict[str, Any]:
    """Merge ``changes`` into ``existing`` and return the profile to store.

    A change of ``None``, ``""`` or ``[]`` clears that field. Unknown keys are refused (a
    typo must not silently create data nobody can see). Retired fields cannot be changed
    but keep their stored value. ``applies`` is the record's matter type, for fields that
    only apply to some; ``enforce_required`` checks required fields (on create, and when
    a record is finalised)."""
    if changes is not None and not isinstance(changes, dict):
        raise FirmError(422, "profile must be an object of field: value")
    fields = {f["field_key"]: f for f in conn.execute("SELECT * FROM profile_fields WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND scope = %s", (_scope(scope),)).fetchall()}
    out = dict(existing or {})
    for key, value in (changes or {}).items():
        field = fields.get(key)
        if field is None:
            raise FirmError(422, f"Unknown field '{key}'")
        if _empty(value):
            out.pop(key, None)
            continue
        if not field["active"]:
            raise FirmError(422, f"{field['label']} is retired and can no longer be changed")
        out[key] = _one(conn, field, value, out.get(key))
    if enforce_required:
        missing = [f["label"] for f in fields.values()
                   if f["required"] and f["active"] and f["field_key"] not in out
                   and (not f["applies_to"] or (applies or "") in f["applies_to"])]
        if missing:
            raise FirmError(422, f"Required: {', '.join(sorted(missing))}", {"missing": sorted(missing)})
    return out


def sections(conn, scope: str, profile: dict[str, Any] | None, *, applies: str | None = None) -> list[dict]:
    """The profile as the screen shows it: fields grouped under their headings, each with its
    stored value and the words to display (list labels and people's names resolved)."""
    profile = profile or {}
    fields = conn.execute(
        "SELECT * FROM profile_fields WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND scope = %s ORDER BY sort_order, lower(label)", (_scope(scope),)
    ).fetchall()
    people_ids = [profile[f["field_key"]] for f in fields if f["kind"] == "person" and f["field_key"] in profile]
    names = {r["member_id"]: r["name"] for r in conn.execute(
        "SELECT member_id, name FROM members WHERE member_id = ANY(%s)", (people_ids,)).fetchall()} if people_ids else {}
    label_cache: dict[str, dict[str, str]] = {}

    def shown(f: dict, value: Any) -> Any:
        if value is None:
            return None
        if f["kind"] in ("choice", "multi_choice"):
            labels = label_cache.setdefault(f["lookup_list_key"], lookups.labels(conn, f["lookup_list_key"]))
            return [labels.get(v, v) for v in value] if isinstance(value, list) else labels.get(value, value)
        if f["kind"] == "person":
            return names.get(value, value)
        if f["kind"] == "yes_no":
            return "Yes" if value else "No"
        return value

    out: list[dict] = []
    for f in fields:
        has_value = f["field_key"] in profile
        if not f["active"] and not has_value:
            continue  # retired and empty: gone from the screen
        if f["applies_to"] and (applies or "") not in f["applies_to"] and not has_value:
            continue
        section = next((s for s in out if s["section"] == f["section"]), None)
        if section is None:
            section = {"section": f["section"], "fields": []}
            out.append(section)
        value = profile.get(f["field_key"])
        section["fields"].append({**_public(f), "value": value, "display": shown(f, value)})
    return out


def search_clause(alias: str, param: str = "q_like") -> str:
    """SQL that is true when any profile value of ``alias`` matches the ILIKE pattern ``%(param)s``."""
    return (f"EXISTS (SELECT 1 FROM jsonb_each_text({alias}.profile) pv WHERE pv.value ILIKE %({param})s)")


# ── defining fields ──────────────────────────────────────────────────────────

def _clean_label(label: Any) -> str:
    text = " ".join(str(label or "").split())
    if not text or len(text) > 120:
        raise FirmError(422, "Give the field a name of at most 120 characters")
    return text


def _clean_applies(conn, scope: str, applies_to: Any) -> list[str]:
    if applies_to in (None, []):
        return []
    if scope != "matter":
        raise FirmError(422, "Only matter fields can be limited to some matter types")
    if not isinstance(applies_to, list) or not all(isinstance(v, str) for v in applies_to):
        raise FirmError(422, "applies_to must be a list of matter types")
    known = set(lookups.labels(conn, "matter_type").values())
    unknown = [v for v in applies_to if v not in known]
    if unknown:
        raise FirmError(422, f"Not a matter type: {', '.join(unknown[:5])}")
    return list(dict.fromkeys(applies_to))


@guard
def create_field(conn, member_id: str | None, scope: str, data: dict) -> dict:
    access.require_permission(conn, member_id, PERMISSION)
    _scope(scope)
    label = _clean_label(data.get("label"))
    kind = data.get("kind")
    if kind not in KINDS:
        raise FirmError(422, f"kind must be one of {', '.join(KINDS)}")
    key = data.get("field_key") or lookups.slug(label)[:49]
    if key and key[0].isdigit():
        key = f"f_{key}"[:49]
    if not _KEY_RE.match(key or ""):
        raise FirmError(422, "Give the field a name that starts with a letter")
    if conn.execute("SELECT 1 FROM profile_fields WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND scope = %s AND field_key = %s", (scope, key)).fetchone():
        raise FirmError(409, "A field with that key already exists")
    if conn.execute("SELECT 1 FROM profile_fields WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND scope = %s AND lower(label) = lower(%s) AND active", (scope, label)).fetchone():
        raise FirmError(409, "A field with that name already exists")
    list_key = data.get("lookup_list_key")
    if kind in ("choice", "multi_choice"):
        if not list_key or conn.execute("SELECT 1 FROM lookup_lists WHERE list_key = %s", (list_key,)).fetchone() is None:
            raise FirmError(422, "Choose the list this field picks from")
    elif list_key:
        raise FirmError(422, "Only choice fields pick from a list")
    count = conn.execute("SELECT count(*) AS n FROM profile_fields WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND scope = %s", (scope,)).fetchone()["n"]
    if count >= MAX_FIELDS_PER_SCOPE:
        raise FirmError(409, f"At most {MAX_FIELDS_PER_SCOPE} fields per record type")
    applies = _clean_applies(conn, scope, data.get("applies_to"))
    with conn.transaction():
        conn.execute(
            """INSERT INTO profile_fields (scope, field_key, label, help, kind, lookup_list_key, section, required, applies_to,
                                           show_in_list, sort_order, created_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                       (SELECT coalesce(max(sort_order), 0) + 10 FROM profile_fields WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND scope = %s), %s)""",
            (scope, key, label, str(data.get("help") or "").strip()[:500], kind, list_key if kind in ("choice", "multi_choice") else None,
             _clean_label(data.get("section") or "Details"), bool(data.get("required")), applies, bool(data.get("show_in_list")),
             scope, member_id),
        )
        emit(conn, "profile_fields.changed", "profile_field", f"{scope}/{key}", actor=member_id, payload={"created": True})
    conn.commit()
    audit.record("profile_field.create", member_id=member_id, object_type="profile_field", object_id=f"{scope}/{key}",
                 detail={"label": label, "kind": kind})
    return _public(_field(conn, scope, key))


@guard
def update_field(conn, member_id: str | None, scope: str, field_key: str, changes: dict) -> dict:
    """Rename, re-describe, move, require, limit to matter types, or retire a field. Its kind
    and key never change: stored values depend on them."""
    access.require_permission(conn, member_id, PERMISSION)
    current = _field(conn, scope, field_key)
    allowed = {"label", "help", "section", "required", "applies_to", "show_in_list", "active", "sort_order"}
    unknown = set(changes) - allowed
    if unknown:
        raise FirmError(422, f"Cannot change: {', '.join(sorted(unknown))}")
    sets: list[str] = []
    params: list[Any] = []
    for key, value in changes.items():
        if key == "label":
            value = _clean_label(value)
            clash = conn.execute(
                "SELECT 1 FROM profile_fields WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND scope = %s AND lower(label) = lower(%s) AND active AND field_key <> %s",
                (scope, value, field_key)).fetchone()
            if clash:
                raise FirmError(409, "A field with that name already exists")
        elif key == "section":
            value = _clean_label(value)
        elif key == "help":
            value = str(value or "").strip()[:500]
        elif key in ("required", "show_in_list", "active"):
            if not isinstance(value, bool):
                raise FirmError(422, f"{key} must be true or false")
        elif key == "sort_order":
            if isinstance(value, bool) or not isinstance(value, int):
                raise FirmError(422, "sort_order must be a whole number")
        elif key == "applies_to":
            value = _clean_applies(conn, scope, value)
        sets.append(f"{key} = %s")
        params.append(value)
    if not sets:
        return _public(current)
    with conn.transaction():
        conn.execute(f"UPDATE profile_fields SET {', '.join(sets)}, updated_at = now() WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND scope = %s AND field_key = %s",
                     (*params, scope, field_key))
        emit(conn, "profile_fields.changed", "profile_field", f"{scope}/{field_key}", actor=member_id, payload={"changed": sorted(changes)})
    conn.commit()
    audit.record("profile_field.update", member_id=member_id, object_type="profile_field", object_id=f"{scope}/{field_key}",
                 detail={k: v for k, v in changes.items()})
    return _public(_field(conn, scope, field_key))


def in_use(conn, scope: str, field_key: str) -> int:
    """How many records hold a value for this field."""
    return conn.execute(f"SELECT count(*) AS n FROM {TABLE[_scope(scope)]} WHERE profile ? %s", (field_key,)).fetchone()["n"]


@guard
def delete_field(conn, member_id: str | None, scope: str, field_key: str) -> None:
    access.require_permission(conn, member_id, PERMISSION)
    current = _field(conn, scope, field_key)
    if current["is_system"]:
        raise FirmError(409, "This field is part of the product; retire it instead of deleting it")
    used = in_use(conn, scope, field_key)
    if used:
        raise FirmError(409, f"{used} record(s) hold a value for this field; retire it instead", {"in_use": used})
    with conn.transaction():
        conn.execute("DELETE FROM profile_fields WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND scope = %s AND field_key = %s", (scope, field_key))
        emit(conn, "profile_fields.changed", "profile_field", f"{scope}/{field_key}", actor=member_id, payload={"deleted": True})
    conn.commit()
    audit.record("profile_field.delete", member_id=member_id, object_type="profile_field", object_id=f"{scope}/{field_key}",
                 detail={"label": current["label"]})


@guard
def reorder(conn, member_id: str | None, scope: str, field_keys: list[str]) -> list[dict]:
    access.require_permission(conn, member_id, PERMISSION)
    known = {f["field_key"] for f in definitions(conn, scope, include_inactive=True)}
    if len(set(field_keys)) != len(field_keys) or any(k not in known for k in field_keys):
        raise FirmError(422, "List each of this record type's fields at most once")
    with conn.transaction():
        for position, key in enumerate(field_keys, start=1):
            conn.execute("UPDATE profile_fields SET sort_order = %s, updated_at = now() WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND scope = %s AND field_key = %s",
                         (position * 10, scope, key))
        emit(conn, "profile_fields.changed", "profile_field", scope, actor=member_id, payload={"reordered": True})
    conn.commit()
    audit.record("profile_field.reorder", member_id=member_id, object_type="profile_field", object_id=scope, detail={"count": len(field_keys)})
    return definitions(conn, scope, include_inactive=True)


def to_json(profile: dict[str, Any]) -> str:
    return json.dumps(profile, default=str)
