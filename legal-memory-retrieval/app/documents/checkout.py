"""Check-out and check-in, and the marks a version can carry (plan 21, S9).

Check-out is a person's claim on a document while they work on it outside the system: it lasts days, not
minutes, and survives closing the browser. (The short-lived editing lock in ``editing.py`` is a different
thing: it stops two open editor windows from saving over each other.) While a document is checked out,
only the holder can save a new version; everyone else can still read it.

A version can be marked **official** (the one the matter relies on; at most one per document) and
**locked** (kept exactly as it is: it cannot be deleted until unlocked).
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from app import access
from app.audit import events as audit
from app.documents.editing import EditError, _document, _lock_row, _member_name, _now, _one, _require, record_event
from app.firm import settings as firm_settings

MAX_DAYS = 90


def _row(conn, document_id: str) -> dict | None:
    return _one(conn, """
        SELECT c.document_id, c.member_id, m.name, c.base_version_id, c.note, c.checked_out_at, c.due_at,
               c.due_at < now() AS overdue
        FROM document_checkouts c JOIN members m USING (member_id) WHERE c.document_id = %s""", (document_id,))


def status(conn, document_id: str, member_id: str | None) -> dict:
    """Who has the document checked out (or nobody), and what this person may do about it."""
    doc = _document(conn, document_id)
    level = _require(conn, member_id, doc, "read")
    held = _row(conn, document_id)
    mine = bool(held) and held["member_id"] == member_id
    oversight = member_id is not None and access.document_access(conn, member_id, doc["document_id"]).get("privileged", False)
    return {
        "checkout": held,
        "mine": mine,
        "can_check_out": held is None and level in ("edit", "manage") and member_id is not None,
        "can_release": bool(held) and not mine and _may_release(conn, member_id, level),
        "can_edit": level in ("edit", "manage"),
        # Edit rights, and nobody else holds the check-out: what the page may offer right now.
        "can_edit_now": level in ("edit", "manage") and (held is None or mine),
        "can_manage": level == "manage",
        # Readable only through Risk & compliance's oversight of private files (every opening is audited).
        "oversight": bool(oversight),
        # The firm's rule: a new version must say what changed.
        "note_required": bool(firm_settings.get(conn, "documents.require_version_comment")),
    }


def _may_release(conn, member_id: str | None, level: str) -> bool:
    return level == "manage" or access.has_permission(conn, member_id, "documents.release_checkout")


def blocked_by(conn, document_id: str, member_id: str | None) -> dict | None:
    """The check-out that stops this person saving a new version, if any."""
    held = _row(conn, document_id)
    return held if held and held["member_id"] != member_id else None


def require_free(conn, document_id: str, member_id: str | None) -> None:
    """Refuse a write to a document someone else has checked out."""
    held = blocked_by(conn, document_id, member_id)
    if held:
        since = held["checked_out_at"].date().isoformat()
        raise EditError(409, f"{held['name']} has this document checked out since {since}",
                        {"checkout": held, "reason": "checked_out"})


def check_out(conn, document_id: str, member_id: str | None, note: str = "", days: int | None = None) -> dict:
    """Claim the document. Checking out a document you already hold updates the note and the due date."""
    doc = _document(conn, document_id)
    _require(conn, member_id, doc, "edit")
    if member_id is None:
        raise EditError(400, "Sign in to check documents out")
    require_free(conn, document_id, member_id)
    from app import records

    if records.is_record(conn, document_id):
        raise EditError(409, "This document was declared a record, so it cannot be checked out for changes", {"reason": "record"})
    editing_now = _lock_row(conn, document_id)
    if editing_now and editing_now["member_id"] != member_id:
        raise EditError(409, f"{editing_now['name']} is editing this document right now", {"reason": "held"})
    if days is None:
        days = int(firm_settings.get(conn, "checkout.default_days"))
    if not 1 <= int(days) <= MAX_DAYS:
        raise EditError(422, f"A document can be checked out for 1 to {MAX_DAYS} days")
    note = (note or "").strip()[:500]
    due = _now() + timedelta(days=int(days))
    again = _row(conn, document_id) is not None
    conn.execute(
        """INSERT INTO document_checkouts (document_id, member_id, base_version_id, note, due_at)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (document_id) DO UPDATE SET note = EXCLUDED.note, due_at = EXCLUDED.due_at, reminded_at = NULL""",
        (document_id, member_id, doc["current_version_id"], note, due),
    )
    if not again:
        record_event(conn, document_id, member_id, "checkout", doc["current_version_id"], {"note": note, "due_at": due.isoformat()})
    conn.commit()
    if not again:
        audit.record("document.checkout", member_id=member_id, object_type="document", object_id=document_id,
                     matter_id=doc["matter_id"], detail={"due_at": due.isoformat(), "note": note})
    return status(conn, document_id, member_id)


def _mine(conn, document_id: str, member_id: str | None) -> dict:
    held = _row(conn, document_id)
    if held is None:
        raise EditError(409, "This document is not checked out", {"reason": "not_checked_out"})
    if held["member_id"] != member_id:
        raise EditError(409, f"{held['name']} has this document checked out, not you", {"checkout": held, "reason": "checked_out"})
    return held


def check_in(conn, document_id: str, member_id: str | None, filename: str, data: bytes, note: str = "",
             label: str | None = None, keep: bool = False) -> dict:
    """Hand the document back with the edited file, which becomes the next version. ``keep``: stay checked out."""
    from app.documents import editing

    doc = _document(conn, document_id)
    _require(conn, member_id, doc, "edit")
    _mine(conn, document_id, member_id)
    version = editing.upload_version(conn, document_id, member_id, filename, data, None, note, label)
    if not keep:
        conn.execute("DELETE FROM document_checkouts WHERE document_id = %s", (document_id,))
        record_event(conn, document_id, member_id, "checkin", version["version_id"], {"note": note})
        audit.record_in(conn, "document.checkin", member_id=member_id, object_type="document", object_id=document_id,
                              matter_id=doc["matter_id"], detail={"version_id": version["version_id"]})
        conn.commit()
    return {**version, **status(conn, document_id, member_id)}


def cancel(conn, document_id: str, member_id: str | None) -> dict:
    """Give up your own check-out without a new version (nothing changed, or the work is abandoned)."""
    doc = _document(conn, document_id)
    _require(conn, member_id, doc, "read")  # a person moved off the team can still hand a document back
    _mine(conn, document_id, member_id)
    conn.execute("DELETE FROM document_checkouts WHERE document_id = %s", (document_id,))
    record_event(conn, document_id, member_id, "checkout.cancel")
    audit.record_in(conn, "document.checkout.cancel", member_id=member_id, object_type="document", object_id=document_id, matter_id=doc["matter_id"])
    conn.commit()
    return status(conn, document_id, member_id)


def release(conn, document_id: str, member_id: str | None, reason: str) -> dict:
    """End someone else's check-out (they are away, or have left). For those who manage the matter, and
    holders of ``documents.release_checkout``. Whatever the holder edited outside the system is not here:
    the reason is recorded so they can be told."""
    doc = _document(conn, document_id)
    level = _require(conn, member_id, doc, "read")
    held = _row(conn, document_id)
    if held is None:
        raise EditError(409, "This document is not checked out", {"reason": "not_checked_out"})
    if held["member_id"] == member_id:
        return cancel(conn, document_id, member_id)
    if not _may_release(conn, member_id, level):
        raise EditError(403, "Only someone who manages this matter, or an administrator, can release another person's check-out")
    why = (reason or "").strip()
    if len(why) < 3:
        raise EditError(422, "Say why the check-out is being released")
    conn.execute("DELETE FROM document_checkouts WHERE document_id = %s", (document_id,))
    record_event(conn, document_id, member_id, "checkout.release", detail={"from_member_id": held["member_id"], "reason": why[:500]})
    audit.record_in(conn, "document.checkout.release", member_id=member_id, object_type="document", object_id=document_id,
                          matter_id=doc["matter_id"], detail={"from_member_id": held["member_id"], "reason": why[:500],
                                                              "checked_out_at": held["checked_out_at"].isoformat()})
    conn.commit()
    return status(conn, document_id, member_id)


def listing(conn, member_id: str | None, scope: str = "mine", overdue_only: bool = False) -> list[dict]:
    """Checked-out documents: ``mine``, or ``all`` the caller can read (to chase or release them)."""
    from app.api.acl import doc_acl

    if scope not in ("mine", "all"):
        raise EditError(422, "scope must be mine or all")
    where = ["d.archived_at IS NULL"]
    if scope == "mine":
        where.append("c.member_id = %(member_id)s")
    else:
        where.append(doc_acl("d"))
    if overdue_only:
        where.append("c.due_at < now()")
    rows = conn.execute(
        f"""SELECT c.document_id, d.title, d.doc_number, d.matter_id, mt.matter_number, mt.title AS matter_title,
                   c.member_id, m.name, c.note, c.checked_out_at, c.due_at, c.due_at < now() AS overdue
            FROM document_checkouts c JOIN documents d USING (document_id) JOIN members m ON m.member_id = c.member_id
            LEFT JOIN matters mt ON mt.matter_id = d.matter_id
            LEFT JOIN permissions p ON p.matter_id = d.matter_id
            WHERE {' AND '.join(where)} ORDER BY c.due_at LIMIT 500""",
        {"member_id": member_id}).fetchall()
    return [dict(r) for r in rows]


# ── marks on a version ───────────────────────────────────────────────────────

def _version(conn, document_id: str, version_id: str) -> dict:
    ver = _one(conn, "SELECT version_id, version_number, deleted_at, is_official, locked_at FROM document_versions "
                     "WHERE document_id = %s AND version_id = %s FOR UPDATE", (document_id, version_id))
    if ver is None:
        raise EditError(404, "Version not found")
    if ver["deleted_at"] is not None:
        raise EditError(409, "This version was deleted")
    return ver


def set_official(conn, document_id: str, member_id: str | None, version_id: str | None) -> dict[str, Any]:
    """Mark one version as the official one (or none). Earlier marks move: a document has at most one."""
    doc = _document(conn, document_id)
    _require(conn, member_id, doc, "edit")
    before = _one(conn, "SELECT version_id FROM document_versions WHERE document_id = %s AND is_official", (document_id,))
    if version_id:
        _version(conn, document_id, version_id)
    conn.execute("UPDATE document_versions SET is_official = false WHERE document_id = %s AND is_official", (document_id,))
    if version_id:
        conn.execute("UPDATE document_versions SET is_official = true WHERE document_id = %s AND version_id = %s", (document_id, version_id))
    record_event(conn, document_id, member_id, "version.official" if version_id else "version.official.clear", version_id,
                 {"previous_version_id": before["version_id"] if before else None})
    audit.record_in(conn, "document.version.official", member_id=member_id, object_type="document", object_id=document_id,
                          matter_id=doc["matter_id"], detail={"version_id": version_id, "previous_version_id": before["version_id"] if before else None})
    conn.commit()
    return {"document_id": document_id, "official_version_id": version_id}


def lock_version(conn, document_id: str, member_id: str | None, version_id: str, reason: str) -> dict[str, Any]:
    """Keep a version exactly as it is (signed, filed, sent): it cannot be deleted until it is unlocked."""
    doc = _document(conn, document_id)
    _require(conn, member_id, doc, "manage")
    ver = _version(conn, document_id, version_id)
    if ver["locked_at"] is not None:
        raise EditError(409, "This version is already locked")
    why = (reason or "").strip()[:500]
    conn.execute("UPDATE document_versions SET locked_at = now(), locked_by = %s, lock_reason = %s WHERE version_id = %s",
                 (member_id, why, version_id))
    record_event(conn, document_id, member_id, "version.lock", version_id, {"reason": why})
    audit.record_in(conn, "document.version.lock", member_id=member_id, object_type="document", object_id=document_id,
                          matter_id=doc["matter_id"], detail={"version_id": version_id, "reason": why})
    conn.commit()
    return {"document_id": document_id, "version_id": version_id, "locked": True}


def unlock_version(conn, document_id: str, member_id: str | None, version_id: str, reason: str) -> dict[str, Any]:
    doc = _document(conn, document_id)
    _require(conn, member_id, doc, "manage")
    ver = _version(conn, document_id, version_id)
    if ver["locked_at"] is None:
        raise EditError(409, "This version is not locked")
    why = (reason or "").strip()
    if len(why) < 3:
        raise EditError(422, "Say why this version is being unlocked")
    conn.execute("UPDATE document_versions SET locked_at = NULL, locked_by = NULL, lock_reason = NULL WHERE version_id = %s", (version_id,))
    record_event(conn, document_id, member_id, "version.unlock", version_id, {"reason": why[:500]})
    audit.record_in(conn, "document.version.unlock", member_id=member_id, object_type="document", object_id=document_id,
                          matter_id=doc["matter_id"], detail={"version_id": version_id, "reason": why[:500]})
    conn.commit()
    return {"document_id": document_id, "version_id": version_id, "locked": False}


__all__ = ["blocked_by", "cancel", "check_in", "check_out", "listing", "lock_version", "release", "require_free",
           "set_official", "status", "unlock_version", "_member_name"]
