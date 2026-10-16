"""Resumable upload (plan 23, pile 1).

A large file is sent in numbered parts of a fixed size. The server keeps each part as it arrives and can
say which it has, so a sender that was cut off asks, then sends only what is missing. When every part is
in, the file is put together, checked against the hash the sender gave (when it gave one) and handed to the
ordinary upload path, so type checks, virus scan, text and indexing are the same as for any upload.

Parts live in the object store under ``staging/``, not on one server's disk, so any server can take the
next part. A session nobody finishes is removed after a day.
"""
from __future__ import annotations

import hashlib
import json
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.config import settings
from app.storage.tenant import current_tenant
from app.db.connection import connect
from app.ingest.upload_policy import ALLOWED, UploadRejected
from app.storage.object_store import get_object_store

MB = 1024 * 1024
PART_SIZE = 8 * MB
KEEP_FOR = timedelta(hours=24)
MAX_OPEN_PER_PERSON = 20


class SessionError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _key(session_id: str, part_no: int) -> str:
    return f"staging/{current_tenant()}/{session_id}/{part_no:06d}"


def _parts_wanted(size: int, part_size: int) -> int:
    return -(-size // part_size)


def _view(conn, session: dict) -> dict[str, Any]:
    have = [r["part_no"] for r in conn.execute("SELECT part_no FROM upload_session_parts WHERE session_id = %s ORDER BY part_no", (session["session_id"],))]
    total = _parts_wanted(session["size_bytes"], session["part_size"])
    done = set(have)
    return {"session_id": session["session_id"], "status": session["status"], "relative_path": session["relative_path"],
            "size_bytes": session["size_bytes"], "part_size": session["part_size"], "parts": total, "received": have,
            "missing": [n for n in range(total) if n not in done], "batch_id": session["batch_id"],
            "expires_at": session["expires_at"].isoformat()}


def _load(conn, session_id: str, member_id: str | None, *, lock: bool = False) -> dict:
    row = conn.execute("SELECT * FROM upload_sessions WHERE session_id = %s" + (" FOR UPDATE" if lock else ""), (session_id,)).fetchone()
    if row is None or row["created_by"] != member_id:
        raise SessionError(404, "Upload not found")
    return row


def _open(conn, session_id: str, member_id: str | None, *, lock: bool = False) -> dict:
    row = _load(conn, session_id, member_id, lock=lock)
    if row["status"] != "open":
        raise SessionError(409, "This upload was already finished" if row["status"] == "completed" else "This upload was cancelled")
    if row["expires_at"] < datetime.now(timezone.utc):
        raise SessionError(410, "This upload was left too long and has been cleared; start it again")
    return row


def sweep(conn) -> int:
    """Remove sessions nobody finished in time, with their parts. The caller commits."""
    store = get_object_store()
    stale = conn.execute("SELECT session_id FROM upload_sessions WHERE status = 'open' AND expires_at < now() LIMIT 50").fetchall()
    for row in stale:
        _drop_parts(conn, store, row["session_id"])
        conn.execute("UPDATE upload_sessions SET status = 'aborted', updated_at = now() WHERE session_id = %s", (row["session_id"],))
    return len(stale)


def _drop_parts(conn, store, session_id: str) -> None:
    for part in conn.execute("DELETE FROM upload_session_parts WHERE session_id = %s RETURNING storage_uri", (session_id,)).fetchall():
        try:
            store.delete(part["storage_uri"])
        except Exception:  # noqa: BLE001 - a part already gone is not a reason to fail
            pass


def start(*, member_id: str | None, container_kind: str, container_id: str, folder_prefix: str, relative_path: str,
          size_bytes: int, sha256: str | None = None, profile: dict | None = None) -> dict[str, Any]:
    """Open a session for one file. The caller has already checked the person may upload to this place."""
    rel = (relative_path or "").replace("\\", "/").lstrip("/")
    if not rel or any(part in ("..", "") for part in rel.split("/")):
        raise SessionError(422, "The file needs a name, and its path may not contain '..'")
    name = Path(rel).name
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED and ext != ".zip":
        raise SessionError(400, f"{name}: file type {ext or '(none)'} is not accepted")
    limit = settings.max_resumable_file_mb * MB
    if size_bytes <= 0:
        raise SessionError(400, f"{name}: file is empty")
    if size_bytes > limit:
        raise SessionError(413, f"{name}: larger than the {settings.max_resumable_file_mb} MB limit")
    said = (sha256 or "").strip().lower() or None
    if said and (len(said) != 64 or any(c not in "0123456789abcdef" for c in said)):
        raise SessionError(422, "sha256 must be 64 hexadecimal characters")
    session_id = "UPS-" + uuid.uuid4().hex[:16].upper()
    with connect() as conn:
        sweep(conn)
        open_now = conn.execute("SELECT count(*) AS n FROM upload_sessions WHERE created_by IS NOT DISTINCT FROM %s AND status = 'open'", (member_id,)).fetchone()["n"]
        if open_now >= MAX_OPEN_PER_PERSON:
            raise SessionError(429, "Too many unfinished uploads; finish or cancel some first")
        # The same file to the same place, started earlier and not finished: carry on with it.
        earlier = conn.execute(
            """SELECT * FROM upload_sessions WHERE created_by IS NOT DISTINCT FROM %s AND status = 'open' AND expires_at > now()
               AND container_kind = %s AND container_id = %s AND folder_prefix = %s AND relative_path = %s AND size_bytes = %s
               AND sha256 IS NOT DISTINCT FROM %s ORDER BY created_at DESC LIMIT 1""",
            (member_id, container_kind, container_id, folder_prefix, rel, size_bytes, said)).fetchone() if said else None
        if earlier:
            conn.commit()
            return {**_view(conn, earlier), "resumed": True}
        conn.execute(
            """INSERT INTO upload_sessions (session_id, created_by, container_kind, container_id, folder_prefix, relative_path, size_bytes,
                                            part_size, sha256, profile, expires_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)""",
            (session_id, member_id, container_kind, container_id, folder_prefix, rel, size_bytes, PART_SIZE, said,
             json.dumps(profile or {}, default=str), datetime.now(timezone.utc) + KEEP_FOR))
        conn.commit()
        return {**_view(conn, _load(conn, session_id, member_id)), "resumed": False}


def status(session_id: str, member_id: str | None) -> dict[str, Any]:
    with connect() as conn:
        return _view(conn, _load(conn, session_id, member_id))


def put_part(session_id: str, member_id: str | None, part_no: int, data: bytes, said_sha256: str | None = None) -> dict[str, Any]:
    """Keep one part. Sending the same part again replaces it, so a sender unsure whether a part arrived just resends."""
    with connect() as conn:
        session = _open(conn, session_id, member_id)
        total = _parts_wanted(session["size_bytes"], session["part_size"])
        if not 0 <= part_no < total:
            raise SessionError(422, f"This file has parts 0 to {total - 1}")
        expected = session["part_size"] if part_no < total - 1 else session["size_bytes"] - session["part_size"] * (total - 1)
        if len(data) != expected:
            raise SessionError(422, f"Part {part_no} must be {expected} bytes; {len(data)} arrived")
        digest = hashlib.sha256(data).hexdigest()
        if said_sha256 and said_sha256.strip().lower() != digest:
            raise SessionError(422, f"Part {part_no} was damaged on the way; send it again")
        uri = get_object_store().put(_key(session_id, part_no), data, content_type=None)
        conn.execute(
            """INSERT INTO upload_session_parts (session_id, part_no, size_bytes, sha256, storage_uri) VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (session_id, part_no) DO UPDATE SET size_bytes = EXCLUDED.size_bytes, sha256 = EXCLUDED.sha256,
                   storage_uri = EXCLUDED.storage_uri, received_at = now()""", (session_id, part_no, len(data), digest, uri))
        conn.execute("UPDATE upload_sessions SET updated_at = now(), expires_at = %s WHERE session_id = %s", (datetime.now(timezone.utc) + KEEP_FOR, session_id))
        conn.commit()
        return _view(conn, _load(conn, session_id, member_id))


def cancel(session_id: str, member_id: str | None) -> None:
    with connect() as conn:
        session = _load(conn, session_id, member_id, lock=True)
        if session["status"] == "open":
            _drop_parts(conn, get_object_store(), session_id)
            conn.execute("UPDATE upload_sessions SET status = 'aborted', updated_at = now() WHERE session_id = %s", (session_id,))
        conn.commit()


def assemble(session_id: str, member_id: str | None):
    """Put the parts together. Returns (session row, a seekable temporary file holding the whole file).

    Refuses when parts are missing or the whole does not hash to what the sender said. The session stays open
    so the missing or damaged part can be sent again.
    """
    store = get_object_store()
    with connect() as conn:
        session = _open(conn, session_id, member_id)
        view = _view(conn, session)
        if view["missing"]:
            raise SessionError(409, f"{len(view['missing'])} of {view['parts']} parts have not arrived yet")
        parts = conn.execute("SELECT part_no, storage_uri, sha256 FROM upload_session_parts WHERE session_id = %s ORDER BY part_no", (session_id,)).fetchall()
    whole = tempfile.SpooledTemporaryFile(max_size=32 * MB)  # noqa: SIM115 - handed to the caller, who closes it
    digest = hashlib.sha256()
    try:
        for part in parts:
            data = store.get(part["storage_uri"])
            if hashlib.sha256(data).hexdigest() != part["sha256"]:
                raise SessionError(409, f"Part {part['part_no']} did not keep; send it again")
            digest.update(data)
            whole.write(data)
        if session["sha256"] and digest.hexdigest() != session["sha256"]:
            raise SessionError(409, "The file that arrived is not the file that was sent (its hash differs); upload it again")
    except Exception:
        whole.close()
        raise
    whole.seek(0)
    return session, whole


def finished(session_id: str, batch_id: str) -> None:
    """The assembled file was handed over as a batch: the parts are no longer needed."""
    with connect() as conn:
        _drop_parts(conn, get_object_store(), session_id)
        conn.execute("UPDATE upload_sessions SET status = 'completed', batch_id = %s, updated_at = now() WHERE session_id = %s", (batch_id, session_id))
        conn.commit()


__all__ = ["PART_SIZE", "SessionError", "UploadRejected", "assemble", "cancel", "finished", "put_part", "start", "status", "sweep"]
