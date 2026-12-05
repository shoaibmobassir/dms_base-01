"""Content-addressed blobs (plan 22, W0): the same bytes are stored once; collected when nothing uses them.

A blob is referenced by any version (its stored or raw file), a document's source, or an upload batch file.
Collection waits a grace period so an upload that has stored its bytes but not yet written its rows is never
collected underneath it.
"""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from datetime import timedelta

from app.storage.object_store import content_sha256_bytes, get_object_store, guess_mime, put_blob

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class StoredFile:
    storage_uri: str
    sha256: str
    size: int


def store_file(filename: str, data: bytes, content_type: str | None = None) -> StoredFile:
    """Store a version's file under its content hash and register the blob (plan 38, phase 1).

    The key is the hash of the bytes, so what a key holds can never change: two saves of one document at the same
    moment cannot overwrite each other's file, and a restore reuses the bytes it restores. The blob row is
    committed on its own connection at once, so a save that fails after this point leaves a blob that ``collect``
    removes after its grace period instead of an object nothing knows about.
    """
    from app.db.connection import connect
    from app.storage.tenant import current_tenant

    sha = content_sha256_bytes(data)
    mime = content_type or guess_mime(filename)
    uri, _ = put_blob(get_object_store(), tenant_id=current_tenant(), content_sha256=sha, filename=filename,
                      fileobj=io.BytesIO(data), content_type=mime)
    with connect() as conn:
        row = conn.execute("""INSERT INTO blobs (content_sha256, storage_uri, byte_size, mime_type)
                              VALUES (%s, %s, %s, %s) ON CONFLICT (firm_id, content_sha256) DO NOTHING
                              RETURNING storage_uri""", (sha, uri, len(data), mime)).fetchone()
        if row is None:
            # The same bytes were stored before: everything that holds them should name one address, the one the
            # blob row records, so cleanup sees every use. If that file has gone, the row takes the new address.
            known = conn.execute("SELECT storage_uri FROM blobs WHERE content_sha256 = %s", (sha,)).fetchone()
            if known and known["storage_uri"] != uri:
                try:
                    get_object_store().get(known["storage_uri"])
                    uri = known["storage_uri"]
                except FileNotFoundError:
                    conn.execute("UPDATE blobs SET storage_uri = %s WHERE content_sha256 = %s", (uri, sha))
        conn.commit()
    return StoredFile(storage_uri=uri, sha256=sha, size=len(data))

_REFERENCED = """
    EXISTS (SELECT 1 FROM document_versions v WHERE v.storage_uri = b.storage_uri OR v.source_storage_uri = b.storage_uri)
    OR EXISTS (SELECT 1 FROM documents d WHERE d.source_uri = b.storage_uri)
    OR EXISTS (SELECT 1 FROM upload_batch_files f WHERE f.storage_uri = b.storage_uri)
    OR EXISTS (SELECT 1 FROM web_snapshots w WHERE w.storage_uri = b.storage_uri)
"""


def is_referenced(conn, storage_uri: str) -> bool:
    row = conn.execute(f"SELECT ({_REFERENCED}) AS used FROM (SELECT %s::text AS storage_uri) b", (storage_uri,)).fetchone()
    return bool(row["used"])


def collect(conn, *, grace: timedelta = timedelta(hours=24), only: list[str] | None = None, dry_run: bool = False) -> list[str]:
    """Delete blobs nothing references, older than ``grace`` (or only the given hashes). Returns hashes removed."""
    params: dict = {"grace": grace, "only": only}
    rows = conn.execute(
        f"""SELECT b.content_sha256, b.storage_uri FROM blobs b
            WHERE b.created_at < now() - %(grace)s
              AND (%(only)s::text[] IS NULL OR b.content_sha256 = ANY(%(only)s))
              AND NOT ({_REFERENCED})""", params).fetchall()
    if dry_run:
        return [r["content_sha256"] for r in rows]
    store = get_object_store()
    removed = []
    for r in rows:
        try:
            store.delete(r["storage_uri"])
        except FileNotFoundError:
            pass
        except Exception:  # noqa: BLE001 — keep the row so a later run retries
            log.exception("blob delete failed: %s", r["storage_uri"])
            continue
        conn.execute("DELETE FROM blobs WHERE content_sha256 = %s", (r["content_sha256"],))
        removed.append(r["content_sha256"])
    conn.commit()
    return removed
