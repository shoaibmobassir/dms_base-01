"""Upload batch: folder-preserving ingest with object storage + per-file isolation.

FirmOS Immediate Next tasks 3–5:
  - deterministic storage keys
  - folder upload + manifest
  - async-style job with retries / one failure ≠ batch failure
"""
from __future__ import annotations

import io
import json
import logging
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO

from psycopg.rows import dict_row

from app.config import settings
from app.storage.tenant import current_tenant
from app.db.connection import connect
from app.documents import create_version
from app.documents.version_state import sync_version_state
from app.ingest.extractors.dispatch import extract_from_bytes
from app.ingest.jobs import complete_job, create_job, mark_item, register_items
from app.ingest.upload_policy import ScannedFile, UploadRejected, hash_and_measure, scan_for_malware
from app.storage.object_store import (
    get_object_store,
    guess_mime,
    put_blob,
)

log = logging.getLogger(__name__)

TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".html", ".xml"}
PDF_EXTENSIONS = {".pdf"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_upload_batch(
    *,
    matter_id: str | None = None,
    files: list[tuple[str, bytes | BinaryIO]],
    client_id: str | None = None,
    tenant_id: str | None = None,
    created_by: str | None = None,
    container_kind: str = "matter",
    container_id: str | None = None,
    folder_prefix: str = "",
    profile: dict | None = None,
    max_file_bytes: int | None = None,
) -> dict:
    """
    Persist raw files to object storage, create upload_batches + ingest_job.

    The batch's workspace becomes each new document's home: a matter (``matter_id``), a project or the
    uploader's library (``container_kind`` / ``container_id``). ``folder_prefix`` is the workspace folder the
    files were dropped into. Bytes are stored once per content hash (``put_blob``).

    ``files``: list of (relative_path, bytes or a seekable binary file). Paths preserve
    folder hierarchy. Every file is checked (type from its bytes, size, count, batch
    total) before anything is stored; files are then streamed, never read whole.
    Raises ``UploadRejected`` for policy violations, ``ValueError`` for a bad matter.
    """
    if not files:
        raise ValueError("No files provided")
    if len(files) > settings.max_upload_files:
        raise UploadRejected(f"At most {settings.max_upload_files} files per batch")

    mb = 1024 * 1024
    staged: list[tuple[str, BinaryIO, ScannedFile]] = []
    total = 0
    for rel_path, data in files:
        fileobj: BinaryIO = io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else data
        rel = rel_path.replace("\\", "/").lstrip("/")
        if any(part == ".." for part in rel.split("/")):
            raise UploadRejected(f"{rel_path}: path may not contain '..'")
        scanned = hash_and_measure(Path(rel).name, fileobj, max_file_bytes or settings.max_upload_file_mb * mb)
        total += scanned.size
        if total > settings.max_upload_batch_mb * mb:
            raise UploadRejected(f"Batch is larger than the {settings.max_upload_batch_mb} MB limit")
        staged.append((rel, fileobj, scanned))

    tenant = tenant_id or current_tenant()
    store = get_object_store()
    batch_id = f"BAT-{uuid.uuid4().hex[:10].upper()}"
    if container_kind == "matter":
        container_id = container_id or matter_id
        matter_id = container_id
    elif container_kind in ("project", "library", "firm"):
        matter_id = None
        if not container_id:
            raise ValueError(f"A {container_kind} upload needs its {container_kind} id")
    else:
        raise ValueError(f"Unknown workspace kind: {container_kind}")

    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            if container_kind == "matter":
                cur.execute(
                    "SELECT matter_id, client_id, title FROM matters WHERE matter_id = %(mid)s",
                    {"mid": matter_id},
                )
                matter = cur.fetchone()
                if not matter:
                    raise ValueError(f"Matter not found: {matter_id}")
                client = client_id or matter["client_id"] or "CLIENT-UNKNOWN"
            elif container_kind == "project":
                cur.execute("SELECT project_id FROM projects WHERE project_id = %(p)s", {"p": container_id})
                if not cur.fetchone():
                    raise ValueError(f"Project not found: {container_id}")
                client = client_id
            else:
                client = client_id

            job_id = create_job(conn, f"upload://{batch_id}", len(files), workers=1)

            cur.execute(
                """
                INSERT INTO upload_batches (
                    batch_id, tenant_id, matter_id, client_id, status,
                    total_files, ingest_job_id, created_by, created_at, manifest,
                    container_kind, container_id, folder_prefix, profile
                ) VALUES (
                    %(bid)s, %(tid)s, %(mid)s, %(cid)s, 'pending',
                    %(n)s, %(jid)s, %(by)s, %(ts)s, %(manifest)s::jsonb,
                    %(ckind)s, %(cont)s, %(prefix)s, %(profile)s::jsonb
                )
                """,
                {
                    "ckind": container_kind,
                    "cont": container_id,
                    "prefix": folder_prefix,
                    "bid": batch_id,
                    "tid": tenant,
                    "mid": matter_id,
                    "cid": client,
                    "n": len(staged),
                    "jid": job_id,
                    "by": created_by,
                    "ts": _now(),
                    "manifest": "[]",
                    "profile": json.dumps(profile or {}, default=str),
                },
            )

            manifest_entries: list[dict] = []
            source_uris: list[str] = []

            for rel, fileobj, scanned in staged:
                name = Path(rel).name
                sha = scanned.sha256
                mime = guess_mime(name)
                provisional_doc = f"DOC-{uuid.uuid4().hex[:10].upper()}"
                # Stored once per content: a file already uploaded anywhere is not written again.
                uri, _written = put_blob(store, tenant_id=tenant, content_sha256=sha, filename=name,
                                         fileobj=fileobj, content_type=mime)
                key = uri
                cur.execute(
                    """INSERT INTO blobs (content_sha256, storage_uri, byte_size, mime_type)
                       VALUES (%s, %s, %s, %s) ON CONFLICT (firm_id, content_sha256) DO NOTHING""",
                    (sha, uri, scanned.size, mime),
                )
                entry = {
                    "relative_path": rel,
                    "filename": name,
                    "storage_uri": uri,
                    "storage_key": key,
                    "content_sha256": sha,
                    "size_bytes": scanned.size,
                    "mime_type": mime,
                    "provisional_document_id": provisional_doc,
                    "status": "pending",
                }
                manifest_entries.append(entry)
                source_uris.append(uri)

                cur.execute(
                    """
                    INSERT INTO upload_batch_files (
                        batch_id, relative_path, storage_uri, content_sha256,
                        size_bytes, mime_type, status, provisional_document_id
                    ) VALUES (
                        %(bid)s, %(rel)s, %(uri)s, %(sha)s,
                        %(sz)s, %(mime)s, 'pending', %(pdid)s
                    )
                    """,
                    {
                        "bid": batch_id,
                        "rel": rel,
                        "uri": uri,
                        "sha": sha,
                        "sz": scanned.size,
                        "mime": mime,
                        "pdid": provisional_doc,
                    },
                )

            cur.execute(
                "UPDATE upload_batches SET manifest = %(m)s::jsonb WHERE batch_id = %(bid)s",
                {"m": json.dumps(manifest_entries), "bid": batch_id},
            )
            register_items(conn, job_id, source_uris)
            conn.commit()

    return {
        "batch_id": batch_id,
        "ingest_job_id": job_id,
        "container_kind": container_kind,
        "container_id": container_id,
        "folder_prefix": folder_prefix,
        "matter_id": matter_id,
        "client_id": client,
        "tenant_id": tenant,
        "status": "pending",
        "total_files": len(staged),
        "files": [
            {
                "relative_path": e["relative_path"],
                "storage_uri": e["storage_uri"],
                "content_sha256": e["content_sha256"],
                "size_bytes": e["size_bytes"],
                "mime_type": e["mime_type"],
            }
            for e in manifest_entries
        ],
    }


def get_upload_batch(batch_id: str) -> dict | None:
    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM upload_batches WHERE batch_id = %(bid)s", {"bid": batch_id})
            batch = cur.fetchone()
            if not batch:
                return None
            cur.execute(
                """
                SELECT relative_path, storage_uri, content_sha256, size_bytes,
                       mime_type, status, document_id, version_id, error, processed_at, version_match
                FROM upload_batch_files
                WHERE batch_id = %(bid)s
                ORDER BY relative_path
                """,
                {"bid": batch_id},
            )
            files = list(cur.fetchall())
            out = dict(batch)
            out["files"] = files
            return out


def _match_returning_file(conn, home_kind, home_id, f, rel, data, text, created_by, batch_id, job_id, uri):
    """Plan 40 V6 on one uploaded file. Returns "handled" when the file was added to (or is the same text as) a stored
    document, a suggestion dict when a stored document is likely but not certain, else None."""
    from app.documents import version_match as VM

    if not settings.upload_version_match:
        return None
    try:
        lib = VM.library(conn, home_kind, home_id)
        m = VM.match(lib, data, text)
    except Exception:  # noqa: BLE001 - matching is advice; the file is still filed
        log.exception("version match failed: %s", rel)
        return None
    if m.document_id is None:
        return None
    info = {**m.as_dict(), "action": "suggested"}
    if m.band == "auto" and m.relation in ("same_as_current", "older_version"):
        info["action"] = "same_text"
        conn.execute(
            """UPDATE upload_batch_files SET status = 'skipped', document_id = %s, version_id = %s, error = %s,
                      version_match = %s::jsonb, processed_at = %s WHERE batch_id = %s AND relative_path = %s""",
            (m.document_id, m.version_id, f"same text as a stored version of {m.title or m.document_id}",
             json.dumps(info), _now(), batch_id, rel))
        conn.commit()
        mark_item(conn, job_id, uri, "skipped", document_id=m.document_id, sha=f["content_sha256"])
        return "handled"
    if m.band == "auto":
        added = add_as_version(conn, m.document_id, created_by, f.get("filename") or Path(rel).name, data,
                               f"Returned file {Path(rel).name} recognised as a version ({m.reason})")
        if isinstance(added, dict):
            info["action"] = "added_as_version"
            conn.execute(
                """UPDATE upload_batch_files SET status = 'indexed', document_id = %s, version_id = %s, error = NULL,
                          version_match = %s::jsonb, processed_at = %s WHERE batch_id = %s AND relative_path = %s""",
                (m.document_id, added["version_id"], json.dumps(info), _now(), batch_id, rel))
            conn.commit()
            mark_item(conn, job_id, uri, "indexed", document_id=m.document_id, sha=f["content_sha256"])
            return "handled"
        info["why_not_added"] = added       # e.g. checked out, newer version saved, no edit right: the lawyer decides
    return info


def add_as_version(conn, document_id: str, member_id: str | None, filename: str, data: bytes, note: str):
    """The file as the document's next version, through the same checks as a manual upload (edit right, check-out,
    stale copy, tracked changes imported). Returns the new version, or the reason it could not be added."""
    from app.documents.editing import EditError, upload_version

    row = conn.execute("SELECT current_version_id FROM documents WHERE document_id = %s", (document_id,)).fetchone()
    try:
        return upload_version(conn, document_id, member_id, filename, data, row["current_version_id"] if row else None,
                              note=note)
    except EditError as exc:
        conn.rollback()
        return exc.detail
    except Exception as exc:  # noqa: BLE001 - never lose the upload: it is filed as a new document instead
        conn.rollback()
        log.exception("adding a returned file as a version failed: %s", document_id)
        return f"could not be added automatically ({type(exc).__name__})"


def accept_suggested_version(batch_id: str, relative_path: str, member_id: str | None) -> dict:
    """The lawyer confirms a suggested match: the file becomes the matched document's next version and the separate
    copy filed from it is taken back out (withdrawn, or archived with the reason)."""
    from app.documents.archive import ArchiveError, archive_document, withdraw_addition

    with connect() as conn:
        row = conn.execute(
            """SELECT storage_uri, document_id, version_match, relative_path FROM upload_batch_files
               WHERE batch_id = %s AND relative_path = %s""", (batch_id, relative_path)).fetchone()
        vm = (row or {}).get("version_match") or {}
        if not row or vm.get("action") != "suggested" or not vm.get("document_id"):
            raise ValueError("No suggested version for this file")
        data = get_object_store().get(row["storage_uri"])
        added = add_as_version(conn, vm["document_id"], member_id, Path(relative_path).name, data,
                               f"Returned file {Path(relative_path).name}, confirmed as a version by the uploader")
        if not isinstance(added, dict):
            raise PermissionError(str(added))
        separate = row["document_id"]
        if separate and separate != vm["document_id"]:
            try:
                withdraw_addition(conn, member_id, separate)
            except ArchiveError:
                try:
                    archive_document(conn, member_id, separate, f"Added as a version of {vm['document_id']}")
                except ArchiveError:
                    log.warning("separate copy %s left in place after confirming a version", separate)
        vm = {**vm, "action": "added_as_version", "confirmed_by": member_id, "separate_copy": separate}
        conn.execute(
            """UPDATE upload_batch_files SET document_id = %s, version_id = %s, version_match = %s::jsonb
               WHERE batch_id = %s AND relative_path = %s""",
            (vm["document_id"], added["version_id"], json.dumps(vm), batch_id, relative_path))
        conn.commit()
    return {"document_id": vm["document_id"], "version_id": added["version_id"],
            "version_number": added.get("version_number"), "separate_copy": separate}


def _extract_document(filename: str, data: bytes):
    """Return a page-aware ExtractedDocument for any accepted file type. Pictures are read in the
    languages the firm chose (Admin → Settings), limited to what this server's OCR has."""
    languages = None
    if Path(filename).suffix.lower() in {".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
        try:
            from app.firm import settings as firm_settings

            with connect() as conn:
                languages = firm_settings.get(conn, "documents.ocr_languages")
        except Exception:  # noqa: BLE001 - settings table not there yet: read in English
            languages = None
    return extract_from_bytes(filename, data, ocr_languages=languages)


def process_upload_batch(batch_id: str, *, created_by: str | None = None) -> dict:
    """Process each file independently: extract → document → version → blocks."""
    batch = get_upload_batch(batch_id)
    if not batch:
        raise ValueError(f"Batch not found: {batch_id}")

    store = get_object_store()
    matter_id = batch["matter_id"]
    client_id = batch["client_id"]
    job_id = batch["ingest_job_id"]
    home_kind = batch.get("container_kind") or "matter"
    home_id = batch.get("container_id") or matter_id
    prefix = (batch.get("folder_prefix") or "").strip("/")
    indexed = 0
    failed = 0
    skipped = 0
    errors: list[dict] = []
    indexed_docs: list[str] = []

    with connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "UPDATE upload_batches SET status = 'running', updated_at = %(ts)s WHERE batch_id = %(bid)s",
                {"ts": _now(), "bid": batch_id},
            )
            conn.commit()

    for f in batch["files"]:
        rel = f["relative_path"]
        uri = f["storage_uri"]
        if f["status"] in ("indexed", "skipped", "quarantined"):
            skipped += 1
            continue
        with connect() as conn:  # heartbeat: a live worker keeps its batch claimed
            conn.execute("UPDATE upload_batches SET updated_at = %s WHERE batch_id = %s", (_now(), batch_id))
            conn.commit()
        try:
            data = store.get(uri)
            signature = scan_for_malware(data)  # raises if the scanner is unavailable
            if signature:
                with connect() as conn:
                    conn.execute(
                        """
                        UPDATE upload_batch_files
                        SET status = 'quarantined', error = %(err)s, processed_at = %(ts)s
                        WHERE batch_id = %(bid)s AND relative_path = %(rel)s
                        """,
                        {"err": f"malware detected: {signature}", "ts": _now(), "bid": batch_id, "rel": rel},
                    )
                    conn.commit()
                    mark_item(conn, job_id, uri, "failed", error=f"quarantined: {signature}")
                log.warning("upload quarantined: batch=%s file=%s signature=%s", batch_id, rel, signature)
                failed += 1
                errors.append({"relative_path": rel, "error": "quarantined: malware detected"})
                continue
            extracted = _extract_document(f.get("filename") or Path(rel).name, data)
            text, page_count = extracted.text, extracted.page_count
            folder_path = str(Path(rel).parent).replace("\\", "/")
            if folder_path in (".", ""):
                folder_path = ""
            folder_path = "/".join(p for p in (prefix, folder_path) if p)

            with connect() as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    # Duplicate detection by content hash within the workspace (its home documents)
                    cur.execute(
                        """
                        SELECT document_id, archived_at IS NOT NULL AS archived FROM documents
                        WHERE content_sha256 = %(sha)s
                          AND CASE WHEN %(kind)s = 'matter' THEN home_kind = 'matter' AND matter_id = %(hid)s
                                   ELSE home_kind = %(kind)s AND home_id = %(hid)s END
                        LIMIT 1
                        """,
                        {"kind": home_kind, "hid": home_id, "sha": f["content_sha256"]},
                    )
                    existing = cur.fetchone()
                    if existing:
                        cur.execute(
                            """
                            UPDATE upload_batch_files
                            SET status = 'skipped', document_id = %(did)s,
                                error = %(why)s, processed_at = %(ts)s
                            WHERE batch_id = %(bid)s AND relative_path = %(rel)s
                            """,
                            {
                                # An archived copy (one taken back out, say) is still this matter's: say so, it is not readable.
                                "why": "duplicate of an archived document" if existing.get("archived") else "duplicate content_sha256",
                                "did": existing["document_id"],
                                "ts": _now(),
                                "bid": batch_id,
                                "rel": rel,
                            },
                        )
                        conn.commit()
                        mark_item(conn, job_id, uri, "skipped", document_id=existing["document_id"], sha=f["content_sha256"])
                        skipped += 1
                        continue

                    # A returning file (re-saved, emailed, marked up, renamed, printed to PDF): which stored document is it
                    # a version of? Certain → the next version of that document; likely → filed, with a suggestion.
                    returned = _match_returning_file(conn, home_kind, home_id, f, rel, data, text, created_by,
                                                     batch_id, job_id, uri)
                    if returned == "handled":
                        skipped += 1
                        continue
                    suggestion = returned

                    folder_id = None
                    doc_id = f.get("provisional_document_id") or f"DOC-{uuid.uuid4().hex[:10].upper()}"
                    # upload_batch_files may not have provisional in SELECT — use from earlier
                    cur.execute(
                        "SELECT provisional_document_id FROM upload_batch_files WHERE batch_id=%(b)s AND relative_path=%(r)s",
                        {"b": batch_id, "r": rel},
                    )
                    prow = cur.fetchone()
                    if prow and prow.get("provisional_document_id"):
                        doc_id = prow["provisional_document_id"]

                    title = Path(rel).name
                    # Matter code, client and uploader name so the document lists like any other.
                    cur.execute(
                        """
                        SELECT (SELECT matter_code FROM matters WHERE matter_id = %(mid)s) AS matter_code,
                               (SELECT name FROM members WHERE member_id = %(by)s) AS author
                        """,
                        {"mid": matter_id, "by": created_by},
                    )
                    meta = cur.fetchone() or {}
                    # Class, status, date and profile fields: what the uploader said, over the folder's defaults.
                    from app.documents import profile as doc_profile

                    start = doc_profile.starting_values(conn, home_kind, home_id, folder_path, batch.get("profile"))
                    cur.execute(
                        """
                        INSERT INTO documents (
                            document_id, matter_id, matter_code, client_id, title, document_type, body,
                            author_id, author_name, doc_date,
                            status, version, content_sha256, mime_type, folder_id,
                            folder_path, ingest_job_id, ingested_at, source_uri,
                            home_kind, home_id, profile, origin
                        ) VALUES (
                            %(did)s, %(mid)s, %(mcode)s, %(cid)s, %(title)s, %(dtype)s, %(body)s,
                            %(author_id)s, %(author)s, coalesce(%(doc_date)s::date, CURRENT_DATE),
                            %(status)s, 'v1.0', %(sha)s, %(mime)s, %(fid)s,
                            %(fpath)s, %(jid)s, %(ts)s, %(uri)s,
                            %(home_kind)s, %(home_id)s, %(profile)s::jsonb, %(origin)s
                        )
                        """,
                        {
                            "home_kind": home_kind,
                            "home_id": None if home_kind == "matter" else home_id,
                            "mcode": meta.get("matter_code"),
                            "cid": client_id,
                            "author_id": created_by if meta.get("author") else None,
                            "author": start["author_name"] or meta.get("author"),
                            "doc_date": start["doc_date"],
                            "status": start["status"],
                            "profile": json.dumps(start["profile"], default=str),
                            "origin": start.get("origin"),
                            "did": doc_id,
                            "mid": matter_id,
                            "title": title,
                            "dtype": start["document_type"],
                            "body": text[:500000],
                            "sha": f["content_sha256"],
                            "mime": extracted.mime_type or f["mime_type"],
                            "fid": folder_id,
                            "fpath": folder_path,
                            "jid": job_id,
                            "ts": _now(),
                            "uri": uri,
                        },
                    )
                    conn.commit()

            version = create_version(
                document_id=doc_id,
                body=text[:500000],
                title=title,
                author_name=meta.get("author") or created_by or "upload",
                source="upload",
                version_status="draft",
                change_summary=f"Uploaded from {rel}",
                storage_uri=uri,
                page_spans=extracted.pages,
                folder_path=folder_path,
                file_sha256=f["content_sha256"],
                audit_event={"action": "document.version.upload", "member_id": created_by,
                             "detail": {"filename": rel, "batch": True}},
            )
            # Who added it: the version history credits them, and only they may take it back out soon after (plan 29 W6).
            if created_by:
                with connect() as conn:
                    conn.execute("UPDATE document_versions SET created_by_member_id = %s WHERE version_id = %s AND created_by_member_id IS NULL",
                                 (created_by, version["version_id"]))
                    conn.commit()
            # A first version marks the document a draft; a status the uploader gave (Final, Executed, Filed…) stands.
            said_status = (batch.get("profile") or {}).get("status")
            if said_status:
                with connect() as conn:
                    conn.execute("UPDATE documents SET status = %s WHERE document_id = %s", (said_status, doc_id))
                    sync_version_state(conn, doc_id)
                    conn.commit()

            with connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE document_versions
                        SET page_count = %(pc)s,
                            file_size_bytes = %(sz)s,
                            mime_type = %(mime)s
                        WHERE version_id = %(vid)s
                        """,
                        {
                            "pc": page_count,
                            "mime": f["mime_type"],
                            "sz": f["size_bytes"],
                            "vid": version["version_id"],
                        },
                    )
                    cur.execute(
                        """
                        UPDATE upload_batch_files
                        SET status = 'indexed', document_id = %(did)s,
                            version_id = %(vid)s, processed_at = %(ts)s, error = NULL,
                            version_match = %(vm)s::jsonb
                        WHERE batch_id = %(bid)s AND relative_path = %(rel)s
                        """,
                        {
                            "vm": json.dumps(suggestion) if suggestion else None,
                            "did": doc_id,
                            "vid": version["version_id"],
                            "ts": _now(),
                            "bid": batch_id,
                            "rel": rel,
                        },
                    )
                    conn.commit()
                mark_item(
                    conn,
                    job_id,
                    uri,
                    "indexed",
                    document_id=doc_id,
                    sha=f["content_sha256"],
                )
            indexed += 1
            indexed_docs.append(doc_id)
        except Exception as exc:  # noqa: BLE001 — isolate per file
            log.exception("upload batch file failed: %s", rel)
            failed += 1
            # What a person is told (F12): plain words and what to do, never a parser's own message. The exception itself
            # is in the server log under this batch's id, for support.
            err = ("This file could not be read: it may be damaged, protected, or not a valid "
                   f"{(Path(rel).suffix.lstrip('.') or 'document').upper()} file. Open it in its own program, save a fresh copy and upload that. "
                   f"(Reference {batch_id})")
            errors.append({"relative_path": rel, "error": err, "code": "unreadable_file"})
            with connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE upload_batch_files
                        SET status = 'failed', error = %(err)s, processed_at = %(ts)s
                        WHERE batch_id = %(bid)s AND relative_path = %(rel)s
                        """,
                        {"err": err, "ts": _now(), "bid": batch_id, "rel": rel},
                    )
                    conn.commit()
                mark_item(conn, job_id, uri, "failed", error=err)

    # Vectors for the new chunks, so uploads are found by semantic retrieval too.
    semantic_pending = False
    if indexed_docs:
        try:
            from app.embeddings.pending import embed_pending_chunks

            embed_pending_chunks(indexed_docs)
        except Exception:  # noqa: BLE001 — keyword search still works; embed.py can backfill
            # Not hidden (F15): the files are filed and found by their words, but search by meaning is not ready for them.
            semantic_pending = True
            log.exception("embedding uploaded chunks failed for batch %s", batch_id)

    status = "completed" if failed == 0 else ("completed_with_errors" if indexed else "failed")
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE upload_batches
                SET status = %(st)s, processed_files = %(ok)s, failed_files = %(fail)s,
                    updated_at = %(ts)s, error_summary = %(err)s
                WHERE batch_id = %(bid)s
                """,
                {
                    "st": status,
                    "ok": indexed,
                    "fail": failed,
                    "ts": _now(),
                    "err": None if not errors else json.dumps(errors[:20]),
                    "bid": batch_id,
                },
            )
            # Tell the workspace's people (the live-update stream filters who may know): their explorer refreshes
            # without a reload (UX audit CO-2).
            try:
                from app.firm import emit

                cur.execute("SELECT container_kind, container_id, matter_id, created_by FROM upload_batches WHERE batch_id = %s",
                            (batch_id,))
                b = cur.fetchone()
                if b and indexed:
                    b = dict(b) if not isinstance(b, dict) else b
                    kind = b["container_kind"] or "matter"
                    emit(conn, "workspace.uploaded", kind, b["container_id"] or b["matter_id"] or "",
                         actor=b["created_by"], matter_id=b["matter_id"] if kind == "matter" else None,
                         payload={"batch_id": batch_id, "files": indexed})
            except Exception:  # never fail an upload over a notification
                log.exception("could not record the upload event for batch %s", batch_id)
            conn.commit()
        complete_job(conn, job_id, json.dumps(errors[:10]) if errors else None)

    return {
        "batch_id": batch_id,
        "status": status,
        "indexed": indexed,
        "skipped": skipped,
        "failed": failed,
        "errors": errors[:20],
        # True when the documents are filed and searchable by their words but not yet by meaning (the embedding step
        # failed); they are picked up by the next embedding run. The caller should say so rather than "all done".
        "semantic_pending": semantic_pending,
        "batch": get_upload_batch(batch_id),
    }
