"""Document profiles (plan 21 S7): what the firm records about a document.

A profile has two parts: the core facts every document has (name, class, status, the date
on its face, author) and the profile fields defined in ``profile_fields`` (ours and the
firm's own). Both are set at upload, start from the folder's defaults, and are edited here,
one document at a time or many at once. Every change is written to the document's history
and the audit trail with the old and new values.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.audit import events as audit
from app.documents.editing import record_event
from app.documents.version_state import sync_version_state
from app.firm import FirmError, emit, guard, lookups, one, profile_fields
from app.workspaces import require_document

CORE = ("title", "document_type", "status", "doc_date", "author_name")
MAX_TITLE = 500
MAX_BULK = 500
DEFAULT_CLASS = "Uploaded"   # a document nobody has classed yet
DEFAULT_STATUS = "Draft"


def _class_labels(conn) -> dict[str, str]:
    """lower(label) -> label for the firm's document classes (retired ones included)."""
    return {v.lower(): v for v in lookups.labels(conn, "document_class").values()}


def clean_class(conn, value: Any, previous: str | None = None) -> str:
    """A document class by its name or key. A class retired from the list stays valid on a document that has it."""
    if not isinstance(value, str) or not value.strip():
        raise FirmError(422, "Choose what kind of document this is")
    text = " ".join(value.split())
    if previous is not None and text == previous:
        return text
    rows = conn.execute(
        "SELECT value_key, label, active FROM lookup_values WHERE list_key = 'document_class' AND (lower(label) = lower(%s) OR value_key = %s)",
        (text, text.lower()),
    ).fetchall()
    for r in rows:
        if r["active"]:
            return r["label"]
    raise FirmError(422, f"'{text}' is not one of the firm's document classes")


def clean_status(conn, value: Any, previous: str | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FirmError(422, "Choose a status")
    text = " ".join(value.split())
    if previous is not None and text == previous:
        return text
    row = conn.execute(
        "SELECT label FROM lookup_values WHERE list_key = 'document_status' AND active AND (lower(label) = lower(%s) OR value_key = %s)",
        (text, text.lower()),
    ).fetchone()
    if row is None:
        raise FirmError(422, f"'{text}' is not one of the firm's document statuses")
    return row["label"]


def clean_date(value: Any, label: str) -> str | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        raise FirmError(422, f"{label}: enter a date as YYYY-MM-DD") from None


def clean_core(conn, changes: dict[str, Any], before: dict[str, Any] | None = None) -> dict[str, Any]:
    """The core fields in ``changes``, validated. ``before`` is the document being edited (None at upload)."""
    before = before or {}
    out: dict[str, Any] = {}
    for key, value in changes.items():
        if key == "title":
            text = " ".join(str(value or "").split())
            if not text or len(text) > MAX_TITLE:
                raise FirmError(422, f"A name is 1–{MAX_TITLE} characters")
            out[key] = text
        elif key == "document_type":
            out[key] = clean_class(conn, value, before.get("document_type"))
        elif key == "status":
            out[key] = clean_status(conn, value, before.get("status"))
        elif key == "doc_date":
            out[key] = clean_date(value, "Document date")
        elif key == "origin":
            from app.agents.origin import ORIGINS

            if value not in (None, "", *ORIGINS):
                raise FirmError(422, "Where it came from is one of: " + ", ".join(ORIGINS))
            out[key] = value or None
        elif key == "author_name":
            text = " ".join(str(value or "").split())
            if len(text) > 200:
                raise FirmError(422, "Author: at most 200 characters")
            out[key] = text or None
        else:
            raise FirmError(422, f"Cannot change {key}")
    return out


def for_upload(conn, given: dict[str, Any] | None) -> dict[str, Any]:
    """Validate what an uploader said about a batch: {document_type?, status?, doc_date?, author_name?, profile?}.

    Returned in the shape stored on the batch and applied to each document it creates."""
    given = dict(given or {})
    values = given.pop("profile", None)
    if "title" in given:
        raise FirmError(422, "A batch cannot give every file the same name")
    out = clean_core(conn, {k: v for k, v in given.items() if v not in (None, "")})
    out["profile"] = profile_fields.clean_values(conn, "document", values)
    return out


def folder_defaults(conn, kind: str, container_id: str | None, folder_path: str | None) -> dict[str, Any]:
    """What a document filed into this folder starts as: the nearest folder (itself, then its parents) that says."""
    out: dict[str, Any] = {"document_type": None, "profile": {}}
    if not container_id or not folder_path:
        return out
    parts = folder_path.split("/")
    paths = ["/".join(parts[:i]) for i in range(len(parts), 0, -1)]
    rows = {r["path"]: r for r in conn.execute(
        """SELECT path, default_class, default_profile FROM workspace_folders
           WHERE container_kind = %s AND container_id = %s AND path = ANY(%s)""", (kind, container_id, paths)).fetchall()}
    for path in paths:  # nearest first
        row = rows.get(path)
        if not row:
            continue
        if out["document_type"] is None and row["default_class"]:
            out["document_type"] = row["default_class"]
        for key, value in (row["default_profile"] or {}).items():
            out["profile"].setdefault(key, value)
    return out


def starting_values(conn, kind: str, container_id: str | None, folder_path: str | None, said: dict[str, Any] | None) -> dict[str, Any]:
    """A new document's class, status, date, author and profile: what the uploader said, over the folder's defaults."""
    said = said or {}
    folder = folder_defaults(conn, kind, container_id, folder_path)
    return {
        "document_type": said.get("document_type") or folder["document_type"] or DEFAULT_CLASS,
        "status": said.get("status") or DEFAULT_STATUS,
        "doc_date": said.get("doc_date"),
        "author_name": said.get("author_name"),
        "origin": said.get("origin"),
        "profile": {**folder["profile"], **(said.get("profile") or {})},
    }


def _row(conn, document_id: str) -> dict:
    row = one(conn, """SELECT document_id, doc_number, matter_id, title, document_type, status, doc_date, author_name, profile,
                              archived_at, home_kind, origin FROM documents WHERE document_id = %s""", (document_id,))
    if row is None:
        raise FirmError(404, "Document not found or access denied")
    return row


def _view(conn, row: dict) -> dict:
    return {
        "document_id": row["document_id"], "doc_number": row["doc_number"], "title": row["title"],
        "document_type": row["document_type"], "status": row["status"],
        "doc_date": row["doc_date"].isoformat() if row["doc_date"] else None, "author_name": row["author_name"],
        "origin": row.get("origin"),
        "profile": row["profile"] or {}, "profile_sections": profile_fields.sections(conn, "document", row["profile"]),
    }


@guard
def get_profile(conn, actor: str | None, document_id: str) -> dict:
    doc_id = document_id.upper()
    require_document(conn, actor, doc_id, "read", via="profile")
    return _view(conn, _row(conn, doc_id))


def _apply(conn, actor: str | None, doc_id: str, changes: dict[str, Any]) -> tuple[dict, dict]:
    """Change one document's profile inside the caller's transaction. Returns (row after, what changed)."""
    before = _row(conn, doc_id)
    if before["archived_at"] is not None:
        raise FirmError(409, "This document is in the trash; restore it before changing it")
    changes = dict(changes)
    values = changes.pop("profile", None)
    core = clean_core(conn, changes, before)
    core = {k: v for k, v in core.items() if (before[k].isoformat() if k == "doc_date" and before[k] else before[k]) != v}
    new_profile = None
    if values is not None:
        new_profile = profile_fields.clean_values(conn, "document", values, before["profile"] or {})
        if new_profile == (before["profile"] or {}):
            new_profile = None
    if not core and new_profile is None:
        return before, {}
    sets = [f"{k} = %({k})s" for k in core] + (["profile = %(profile_json)s::jsonb"] if new_profile is not None else [])
    conn.execute(f"UPDATE documents SET {', '.join(sets)}, updated_at = now() WHERE document_id = %(doc_id)s",
                 {**core, "doc_id": doc_id, "profile_json": profile_fields.to_json(new_profile or {})})
    if "status" in core:
        sync_version_state(conn, doc_id)
    diff: dict[str, dict] = {k: {"from": before[k], "to": v} for k, v in core.items()}
    if new_profile is not None:
        old = before["profile"] or {}
        for key in sorted(set(old) | set(new_profile)):
            if old.get(key) != new_profile.get(key):
                diff[f"profile.{key}"] = {"from": old.get(key), "to": new_profile.get(key)}
    record_event(conn, doc_id, actor, "profile.change", None, diff)
    emit(conn, "document.profile_changed", "document", doc_id, actor=actor, document_id=doc_id, matter_id=before["matter_id"],
         payload={"fields": sorted(diff)})
    return _row(conn, doc_id), diff


@guard
def update_profile(conn, actor: str | None, document_id: str, changes: dict[str, Any]) -> dict:
    """Change a document's name, class, status, date, author or profile fields (edit rights where it lives)."""
    doc_id = document_id.upper()
    require_document(conn, actor, doc_id, "edit", via="profile")
    with conn.transaction():
        after, diff = _apply(conn, actor, doc_id, changes)
    conn.commit()
    if diff:
        audit.record("document.profile_changed", member_id=actor, object_type="document", object_id=doc_id,
                     matter_id=after["matter_id"], detail={k: {"from": str(v["from"]), "to": str(v["to"])} for k, v in diff.items()})
    return _view(conn, after)


@guard
def bulk_update(conn, actor: str | None, document_ids: list[str], changes: dict[str, Any]) -> dict:
    """Give many documents the same values. Each document succeeds or fails on its own (no rights, in the
    trash…); the answer says which. A value that is itself invalid fails the whole request before anything changes."""
    ids = list(dict.fromkeys(d.upper() for d in document_ids if isinstance(d, str) and d.strip()))
    if not ids:
        raise FirmError(422, "Choose at least one document")
    if len(ids) > MAX_BULK:
        raise FirmError(422, f"At most {MAX_BULK} documents at a time")
    if "title" in changes:
        raise FirmError(422, "Documents cannot all be given the same name")
    if not changes:
        raise FirmError(422, "Nothing to change")
    # Validate the values once, against no particular document, so a typo is one clear error.
    probe = dict(changes)
    profile_fields.clean_values(conn, "document", probe.pop("profile", None))
    clean_core(conn, probe)
    results: list[dict] = []
    changed = 0
    for doc_id in ids:
        try:
            require_document(conn, actor, doc_id, "edit", via="profile.bulk")
            with conn.transaction():
                after, diff = _apply(conn, actor, doc_id, changes)
            conn.commit()
        except FirmError as exc:
            conn.rollback()
            results.append({"document_id": doc_id, "ok": False, "error": exc.detail})
            continue
        if diff:
            changed += 1
            audit.record("document.profile_changed", member_id=actor, object_type="document", object_id=doc_id,
                         matter_id=after["matter_id"],
                         detail={"bulk": True, **{k: {"from": str(v["from"]), "to": str(v["to"])} for k, v in diff.items()}})
        results.append({"document_id": doc_id, "ok": True, "changed": bool(diff)})
    return {"requested": len(ids), "changed": changed, "failed": sum(1 for r in results if not r["ok"]), "results": results}
