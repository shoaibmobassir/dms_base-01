"""Archive a document: a soft delete. Nothing is erased; the document, its versions and history stay.

Archiving compiles an empty visibility list (migration 20261003d), so the document disappears from
lists, search and retrieval for everyone. People with manage access to the document archive it;
a firm administrator (``users.manage``) sees the archive and restores from it, and the person who archived a
document can put it back (an undo for their own step).
"""
from __future__ import annotations

from typing import Any

from app import access
from app.audit import events as audit
from app.documents.editing import record_event


class ArchiveError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _doc(conn, document_id: str) -> dict:
    row = conn.execute("SELECT document_id, matter_id, title, current_version_id, archived_at, archived_by FROM documents WHERE document_id = %s",
                       (document_id,)).fetchone()
    if row is None:
        raise ArchiveError(404, "Document not found or access denied")
    return row


def archive_document(conn, member_id: str | None, document_id: str, reason: str) -> dict[str, Any]:
    reason = (reason or "").strip()
    if len(reason) < 3 or len(reason) > 500:
        raise ArchiveError(422, "Say why in a few words (at most 500 characters)")
    doc = _doc(conn, document_id)
    try:
        access.require_document_level(conn, member_id, document_id, "manage", via="archive")
    except access.AccessError as exc:
        raise ArchiveError(exc.status, "Document not found or access denied" if exc.status == 404
                           else "Only someone who manages this document can archive it") from exc
    if doc["archived_at"] is not None:
        raise ArchiveError(409, "Already archived")
    from app import records
    from app.documents import checkout

    if doc.get("record_at") or records.is_record(conn, document_id):
        raise ArchiveError(409, "This document was declared a record, so it cannot be archived")
    try:
        records.require_not_held(conn, doc.get("matter_id"), "archiving its documents")
    except records.RecordsError as exc:
        raise ArchiveError(exc.status, exc.detail) from exc
    held = checkout.blocked_by(conn, document_id, member_id)
    if held:
        raise ArchiveError(409, f"{held['name']} has this document checked out; release the check-out first")
    conn.execute("DELETE FROM document_checkouts WHERE document_id = %s", (document_id,))  # the archiver's own
    conn.execute("UPDATE documents SET archived_at = now(), archived_by = %s, archive_reason = %s WHERE document_id = %s",
                 (member_id, reason, document_id))
    record_event(conn, document_id, member_id, "archive", doc["current_version_id"], {"reason": reason})
    conn.commit()
    audit.record("document.archive", member_id=member_id, object_type="document", object_id=document_id,
                 matter_id=doc["matter_id"], detail={"reason": reason})
    return {"document_id": document_id, "archived": True}


WITHDRAW_MINUTES = 30


def withdraw_addition(conn, member_id: str | None, document_id: str) -> dict[str, Any]:
    """Undo for adding a document by mistake (the wrong matter, the wrong file): the person who added it, soon after
    and before anyone else has worked on it, takes it back out. It is archived, not erased, and they can restore it.
    Anything later (another version, someone else's step, a record, a hold) needs the matter's managers."""
    doc = _doc(conn, document_id)
    try:
        access.require_document_level(conn, member_id, document_id, "edit", via="withdraw")
    except access.AccessError as exc:
        raise ArchiveError(exc.status, "Document not found or access denied" if exc.status == 404
                           else "You can no longer change this document") from exc
    if doc["archived_at"] is not None:
        raise ArchiveError(409, "Already taken out")
    versions = conn.execute(
        """SELECT count(*) AS n, min(created_by_member_id) AS who,
                  bool_or(created_at < now() - make_interval(mins => %s)) AS old
           FROM document_versions WHERE document_id = %s AND deleted_at IS NULL""",
        (WITHDRAW_MINUTES, document_id),
    ).fetchone()
    if not versions or versions["n"] != 1 or versions["who"] != member_id or versions["old"]:
        raise ArchiveError(409, f"Only the person who added a document can take it back out, within {WITHDRAW_MINUTES} minutes "
                                "and before a new version; ask someone who manages the matter to archive it")
    others = conn.execute("SELECT 1 FROM document_events WHERE document_id = %s AND member_id IS DISTINCT FROM %s LIMIT 1",
                          (document_id, member_id)).fetchone()
    if others:
        raise ArchiveError(409, "Someone else has already worked on this document; ask someone who manages the matter to archive it")
    from app import records

    if records.is_record(conn, document_id):
        raise ArchiveError(409, "This document was declared a record, so it cannot be taken out")
    try:
        records.require_not_held(conn, doc.get("matter_id"), "taking documents out")
    except records.RecordsError as exc:
        raise ArchiveError(exc.status, exc.detail) from exc
    reason = "Added by mistake; taken back out by the person who added it"
    conn.execute("DELETE FROM document_checkouts WHERE document_id = %s", (document_id,))
    conn.execute("UPDATE documents SET archived_at = now(), archived_by = %s, archive_reason = %s WHERE document_id = %s",
                 (member_id, reason, document_id))
    record_event(conn, document_id, member_id, "withdraw", doc["current_version_id"], {"reason": reason})
    conn.commit()
    audit.record("document.withdraw", member_id=member_id, object_type="document", object_id=document_id,
                 matter_id=doc["matter_id"], detail={"reason": reason})
    return {"document_id": document_id, "archived": True, "withdrawn": True}


def _require_admin(conn, member_id: str | None) -> None:
    try:
        access.require_permission(conn, member_id, "users.manage")
    except access.AccessError as exc:
        raise ArchiveError(exc.status, exc.detail) from exc


def restore_document(conn, member_id: str | None, document_id: str) -> dict[str, Any]:
    doc = _doc(conn, document_id)
    # Whoever archived it may undo it; anyone else needs the administrator's right (and learns nothing else).
    if member_id is None or doc.get("archived_by") != member_id or doc["archived_at"] is None:
        _require_admin(conn, member_id)
    if doc["archived_at"] is None:
        raise ArchiveError(409, "This document is not archived")
    conn.execute("UPDATE documents SET archived_at = NULL, archived_by = NULL, archive_reason = NULL WHERE document_id = %s", (document_id,))
    record_event(conn, document_id, member_id, "restore", doc["current_version_id"], {})
    conn.commit()
    audit.record("document.restore", member_id=member_id, object_type="document", object_id=document_id, matter_id=doc["matter_id"])
    return {"document_id": document_id, "archived": False}


def list_archived(conn, member_id: str | None) -> list[dict[str, Any]]:
    _require_admin(conn, member_id)
    return conn.execute(
        """SELECT d.document_id, d.title, d.matter_id, m.title AS matter_title, d.archived_at, d.archive_reason,
                  mem.name AS archived_by_name
           FROM documents d LEFT JOIN matters m ON m.matter_id = d.matter_id LEFT JOIN members mem ON mem.member_id = d.archived_by
           WHERE d.archived_at IS NOT NULL ORDER BY d.archived_at DESC LIMIT 200""").fetchall()
