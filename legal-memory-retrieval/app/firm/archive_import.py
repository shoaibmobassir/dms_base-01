"""Bringing a firm's old documents in (plan 21, S15b).

A firm arrives with years of files in folders, one folder per matter more or less. The import takes a zip of
such folders and works in three steps so nothing lands in the wrong file:

1. **Plan** (changes nothing): read the zip's listing, take each top folder as one matter's documents, and
   propose the matter by its number, its reference or its name. Say what cannot be imported and why.
2. **Map**: an administrator confirms or corrects each folder's matter, or leaves a folder out.
3. **Run**: each folder's files go through the normal upload path (type checks, virus scan, text, indexing,
   duplicate detection) into its matter, keeping their sub-folders and their dates.

An import may file into closed matters: bringing closed files in is what it is for. It is for administrators
(``settings.manage``), and every matter touched gets an audit entry.
"""
from __future__ import annotations

import io
import json
import logging
import re
import contextvars
import threading
import uuid
import zipfile
from datetime import date
from pathlib import PurePosixPath
from typing import Any

from app import access
from app.audit import events as audit
from app.config import settings
from app.db.connection import connect

log = logging.getLogger(__name__)

PERMISSION = "settings.manage"
MAX_ENTRIES = 20_000
SKIP_NAMES = {".ds_store", "thumbs.db", "desktop.ini"}
ROOT = "(files at the top of the zip)"
_NUMBERISH = re.compile(r"\d[\d]*(?:[-/.]\d+)+|\b[A-Z]{2,6}(?:/[A-Z0-9]{2,8}){2,4}\b|\bMTR-\d{4}-\d+\b", re.I)


class ImportError_(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _admin(conn, actor: str | None) -> None:
    if not access.has_permission(conn, actor, PERMISSION):
        raise ImportError_(403, "Importing a document archive is for administrators")


def _store():
    from app.storage.object_store import get_object_store

    return get_object_store()


def _key(import_id: str) -> str:
    return f"imports/{import_id}/archive.zip"


def _entries(archive: zipfile.ZipFile) -> list[tuple[zipfile.ZipInfo, list[str]]]:
    out = []
    for info in archive.infolist():
        if info.is_dir():
            continue
        parts = [p for p in info.filename.replace("\\", "/").split("/") if p]
        if not parts or any(p in (".", "..") for p in parts) or info.filename.startswith(("/", "\\")):
            continue
        if parts[0] == "__MACOSX" or parts[-1].lower() in SKIP_NAMES or parts[-1].startswith("._"):
            continue
        out.append((info, parts))
    return out


def _groups(entries: list[tuple[zipfile.ZipInfo, list[str]]]) -> dict[str, list[tuple[zipfile.ZipInfo, list[str]]]]:
    """Entries by the folder that stands for one matter, each with its path below that folder.

    A zip that is one folder of folders ("Archive/Acme lease/…") is read one level down.
    """
    tops = {parts[0] for _info, parts in entries if len(parts) > 1}
    loose = [e for e in entries if len(e[1]) == 1]
    if len(tops) == 1 and not loose and all(len(parts) > 2 for _info, parts in entries):
        entries = [(info, parts[1:]) for info, parts in entries]
    groups: dict[str, list[tuple[zipfile.ZipInfo, list[str]]]] = {}
    for info, parts in entries:
        folder, rest = (parts[0], parts[1:]) if len(parts) > 1 else (ROOT, parts)
        groups.setdefault(folder, []).append((info, rest))
    return groups


def _why_not(info: zipfile.ZipInfo, name: str) -> str | None:
    from app.ingest.upload_policy import ALLOWED

    ext = PurePosixPath(name).suffix.lower()
    if info.flag_bits & 0x1:
        return "password-protected"
    if ext == ".zip":
        return "a zip inside the zip is not unpacked"
    if ext not in ALLOWED:
        return f"file type {ext or '(none)'} is not accepted"
    if info.file_size == 0:
        return "empty file"
    if info.file_size > settings.max_upload_file_mb * 1024 * 1024:
        return f"larger than {settings.max_upload_file_mb} MB"
    return None


def _suggest(conn, folder: str) -> list[dict]:
    """Matters this folder could be, best first: by a number or reference in its name, then by its name."""
    if folder == ROOT:
        return []
    tokens = [t.upper().rstrip(".") for t in _NUMBERISH.findall(folder)]
    rows: list[dict] = []
    if tokens:
        rows = [dict(r, score=1.0, by="number") for r in conn.execute(
            """SELECT matter_id, matter_number, matter_code, title, client_name, status FROM matters
               WHERE upper(matter_number) = ANY(%(t)s) OR upper(matter_code) = ANY(%(t)s) OR upper(matter_id) = ANY(%(t)s) LIMIT 3""", {"t": tokens}).fetchall()]
    if not rows:
        name = re.sub(r"[_\-.]+", " ", folder).strip()
        rows = [dict(r, by="name") for r in conn.execute(
            """SELECT matter_id, matter_number, matter_code, title, client_name, status,
                      greatest(similarity(lower(title), lower(%(n)s)), similarity(lower(coalesce(client_name, '') || ' ' || title), lower(%(n)s))) AS score
               FROM matters WHERE similarity(lower(title), lower(%(n)s)) > 0.3
                  OR similarity(lower(coalesce(client_name, '') || ' ' || title), lower(%(n)s)) > 0.3
               ORDER BY score DESC LIMIT 3""", {"n": name}).fetchall()]
    return [{**r, "score": round(float(r["score"]), 2)} for r in rows]


def _view(conn, row: dict) -> dict:
    out = {k: row[k] for k in ("import_id", "name", "status", "created_by", "created_at", "started_at", "finished_at", "error")}
    out["folders"] = row["plan"]["folders"]
    out["totals"] = row["plan"]["totals"]
    out["report"] = row["report"]
    # People see a matter by its number and name, never by its internal key.
    ids = [f["matter_id"] for f in out["folders"] if f["matter_id"]] + [r["matter_id"] for r in (out["report"] or [])]
    names = {r["matter_id"]: r for r in conn.execute(
        "SELECT matter_id, matter_number, matter_code, title, client_name, status FROM matters WHERE matter_id = ANY(%s)", (ids,)).fetchall()} if ids else {}
    for item in [*out["folders"], *(out["report"] or [])]:
        m = names.get(item.get("matter_id"))
        item["matter"] = {"matter_number": m["matter_number"] or m["matter_code"], "title": m["title"], "client_name": m["client_name"], "status": m["status"]} if m else None
    return out


def find_matters(conn, actor: str | None, q: str) -> list[dict]:
    """Matters to map a folder to, by number, reference, name or client. Every matter of the firm: an import files
    into matters the administrator has no place on (they see that a matter exists, not what is in it)."""
    _admin(conn, actor)
    needle = (q or "").strip()
    if len(needle) < 2:
        return []
    return [dict(r) for r in conn.execute(
        """SELECT matter_id, coalesce(matter_number, matter_code) AS matter_number, title, client_name, status FROM matters
           WHERE matter_number ILIKE %(q)s OR matter_code ILIKE %(q)s OR title ILIKE %(q)s OR client_name ILIKE %(q)s
           ORDER BY (matter_number ILIKE %(start)s) DESC, opened_date DESC NULLS LAST LIMIT 12""",
        {"q": f"%{needle}%", "start": f"{needle}%"}).fetchall()]


def plan(conn, actor: str | None, name: str, data: bytes) -> dict:
    """Read the zip and propose a matter for each folder. Nothing is filed."""
    _admin(conn, actor)
    limit = settings.max_upload_batch_mb * 1024 * 1024
    if not data:
        raise ImportError_(422, "Choose a zip file")
    if len(data) > limit:
        raise ImportError_(413, f"The zip is larger than {settings.max_upload_batch_mb} MB; bring a larger archive in as several zips, or from a server folder")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ImportError_(422, "That is not a readable zip file") from exc
    entries = _entries(archive)
    if not entries:
        raise ImportError_(422, "The zip holds no files")
    if len(entries) > MAX_ENTRIES:
        raise ImportError_(422, f"The zip holds {len(entries)} files; at most {MAX_ENTRIES} in one import")
    if sum(i.file_size for i, _ in entries) > limit * 8:
        raise ImportError_(413, "The zip unpacks to far more than its size; it was refused")
    folders = []
    for folder, items in sorted(_groups(entries).items(), key=lambda kv: (kv[0] == ROOT, kv[0].lower())):
        left = [{"path": "/".join(rest), "reason": why} for info, rest in items for why in [_why_not(info, rest[-1])] if why]
        good = len(items) - len(left)
        candidates = _suggest(conn, folder)
        best = candidates[0] if candidates and (candidates[0]["score"] >= 0.55 or candidates[0]["by"] == "number") else None
        folders.append({
            "folder": folder, "files": good, "bytes": sum(info.file_size for info, rest in items if not _why_not(info, rest[-1])),
            "left_out": left[:200], "left_out_count": len(left), "candidates": candidates,
            # A confident match is proposed; anything less is left for a person to choose.
            "matter_id": best["matter_id"] if best else None, "confident": bool(best and (best["by"] == "number" or best["score"] >= 0.8)),
        })
    import_id = "IMP-" + uuid.uuid4().hex[:12].upper()
    _store().put(_key(import_id), data, content_type="application/zip")
    totals = {"folders": len(folders), "files": sum(f["files"] for f in folders), "left_out": sum(f["left_out_count"] for f in folders),
              "matched": sum(1 for f in folders if f["matter_id"])}
    conn.execute("INSERT INTO archive_imports (import_id, name, created_by, plan) VALUES (%s, %s, %s, %s::jsonb)",
                 (import_id, (name or "archive.zip")[:200], actor, json.dumps({"folders": folders, "totals": totals}, default=str)))
    conn.commit()
    audit.record("import.archive.plan", member_id=actor, object_type="archive_import", object_id=import_id, detail=totals)
    return get(conn, actor, import_id)


def get(conn, actor: str | None, import_id: str) -> dict:
    _admin(conn, actor)
    row = conn.execute("SELECT * FROM archive_imports WHERE import_id = %s", (import_id,)).fetchone()
    if row is None:
        raise ImportError_(404, "Import not found")
    return _view(conn, dict(row))


def recent(conn, actor: str | None) -> list[dict]:
    _admin(conn, actor)
    return [{k: r[k] for k in ("import_id", "name", "status", "created_at", "finished_at")} | {"totals": r["plan"]["totals"]}
            for r in conn.execute("SELECT * FROM archive_imports ORDER BY created_at DESC LIMIT 20").fetchall()]


def set_mapping(conn, actor: str | None, import_id: str, mapping: dict[str, str | None]) -> dict:
    """Say which matter each folder belongs to (None leaves the folder out)."""
    _admin(conn, actor)
    row = conn.execute("SELECT * FROM archive_imports WHERE import_id = %s FOR UPDATE", (import_id,)).fetchone()
    if row is None:
        raise ImportError_(404, "Import not found")
    if row["status"] != "planned":
        raise ImportError_(409, "This import has already been run")
    plan_ = row["plan"]
    known = {f["folder"] for f in plan_["folders"]}
    unknown = [f for f in mapping if f not in known]
    if unknown:
        raise ImportError_(422, f"Not a folder of this zip: {unknown[0]}")
    wanted = {m for m in mapping.values() if m}
    found = {r["matter_id"] for r in conn.execute("SELECT matter_id FROM matters WHERE matter_id = ANY(%s)", (list(wanted),)).fetchall()}
    missing = wanted - found
    if missing:
        raise ImportError_(404, f"Unknown matter: {sorted(missing)[0]}")
    for f in plan_["folders"]:
        if f["folder"] in mapping:
            f["matter_id"] = mapping[f["folder"]] or None
            f["confident"] = bool(f["matter_id"])
    plan_["totals"]["matched"] = sum(1 for f in plan_["folders"] if f["matter_id"])
    conn.execute("UPDATE archive_imports SET plan = %s::jsonb WHERE import_id = %s", (json.dumps(plan_, default=str), import_id))
    conn.commit()
    return get(conn, actor, import_id)


def start(conn, actor: str | None, import_id: str, wait: bool = False) -> dict:
    """File every mapped folder into its matter. Returns at once (the import runs on) unless ``wait``."""
    _admin(conn, actor)
    row = conn.execute("SELECT status, plan FROM archive_imports WHERE import_id = %s FOR UPDATE", (import_id,)).fetchone()
    if row is None:
        raise ImportError_(404, "Import not found")
    if row["status"] != "planned":
        raise ImportError_(409, "This import has already been run")
    if not any(f["matter_id"] and f["files"] for f in row["plan"]["folders"]):
        raise ImportError_(422, "No folder with files is mapped to a matter yet")
    conn.execute("UPDATE archive_imports SET status = 'running', started_at = now() WHERE import_id = %s", (import_id,))
    conn.commit()
    if wait:
        _run(import_id, actor)
    else:
        threading.Thread(target=contextvars.copy_context().run, args=(_run, import_id, actor), name=f"archive-import-{import_id}", daemon=True).start()
    return get(conn, actor, import_id)


def _run(import_id: str, actor: str | None) -> None:
    from app.ingest.upload_batch import create_upload_batch, process_upload_batch
    from app.ingest.upload_policy import UploadRejected, check_type

    report: list[dict[str, Any]] = []
    try:
        with connect() as conn:
            plan_ = conn.execute("SELECT plan FROM archive_imports WHERE import_id = %s", (import_id,)).fetchone()["plan"]
        archive = zipfile.ZipFile(io.BytesIO(_store().get(_key(import_id))))
        groups = _groups(_entries(archive))
        per_batch = max(1, min(settings.max_upload_files, 200))
        budget = settings.max_upload_batch_mb * 1024 * 1024 // 2
        for f in plan_["folders"]:
            if not f["matter_id"] or not f["files"]:
                continue
            result = {"folder": f["folder"], "matter_id": f["matter_id"], "filed": 0, "already_there": 0, "failed": 0, "left_out": f["left_out_count"], "problems": []}
            pending: list[tuple[str, io.BytesIO]] = []
            dates: dict[str, date] = {}
            size = 0

            def flush() -> None:
                nonlocal pending, size
                if not pending:
                    return
                try:
                    batch = create_upload_batch(matter_id=f["matter_id"], files=pending, created_by=actor, profile={"imported_via": import_id})
                    process_upload_batch(batch["batch_id"], created_by=actor)
                    with connect() as conn:
                        for row in conn.execute("SELECT relative_path, status, document_id, error FROM upload_batch_files WHERE batch_id = %s", (batch["batch_id"],)).fetchall():
                            if row["status"] == "indexed":
                                result["filed"] += 1
                                # A migrated document keeps the date it carried in the archive, not the day it was imported.
                                when = dates.get(row["relative_path"])
                                if when and row["document_id"]:
                                    conn.execute("UPDATE documents SET doc_date = %s WHERE document_id = %s AND NOT EXISTS (SELECT 1 FROM emails e WHERE e.document_id = documents.document_id)",
                                                 (when, row["document_id"]))
                            elif row["status"] == "skipped":
                                result["already_there"] += 1
                            else:
                                result["failed"] += 1
                                result["problems"].append({"path": row["relative_path"], "reason": row["error"] or row["status"]})
                        conn.commit()
                except (UploadRejected, ValueError) as exc:
                    result["failed"] += len(pending)
                    result["problems"].append({"path": pending[0][0], "reason": str(exc)})
                pending, size = [], 0

            for info, rest in groups.get(f["folder"], []):
                path = "/".join(rest)
                if _why_not(info, rest[-1]):
                    continue
                try:
                    with archive.open(info) as src:
                        data = src.read(settings.max_upload_file_mb * 1024 * 1024 + 1)
                    check_type(rest[-1], data[:8192])
                except UploadRejected as exc:
                    result["left_out"] += 1
                    result["problems"].append({"path": path, "reason": str(exc).split(": ", 1)[-1]})
                    continue
                except Exception as exc:  # noqa: BLE001 - a damaged entry must not stop the rest
                    result["failed"] += 1
                    result["problems"].append({"path": path, "reason": f"could not be read from the zip ({exc.__class__.__name__})"})
                    continue
                try:
                    dates[path] = date(*info.date_time[:3])
                except ValueError:
                    pass
                pending.append((path, io.BytesIO(data)))
                size += len(data)
                if len(pending) >= per_batch or size >= budget:
                    flush()
            flush()
            result["problems"] = result["problems"][:200]
            report.append(result)
            audit.record("import.archive.filed", member_id=actor, object_type="matter", object_id=f["matter_id"], matter_id=f["matter_id"],
                         detail={"import_id": import_id, "folder": f["folder"], "filed": result["filed"], "already_there": result["already_there"], "failed": result["failed"]})
            with connect() as conn:
                conn.execute("UPDATE archive_imports SET report = %s::jsonb WHERE import_id = %s", (json.dumps(report, default=str), import_id))
                conn.commit()
        with connect() as conn:
            conn.execute("UPDATE archive_imports SET status = 'done', finished_at = now(), report = %s::jsonb WHERE import_id = %s",
                         (json.dumps(report, default=str), import_id))
            conn.commit()
        try:
            _store().delete(_key(import_id))   # the documents live in their matters now
        except Exception:  # noqa: BLE001
            log.warning("could not remove the zip of import %s", import_id, exc_info=True)
    except Exception as exc:  # noqa: BLE001
        log.exception("archive import %s failed", import_id)
        with connect() as conn:
            conn.execute("UPDATE archive_imports SET status = 'failed', finished_at = now(), error = %s, report = %s::jsonb WHERE import_id = %s",
                         (f"{exc.__class__.__name__}: {exc}"[:500], json.dumps(report, default=str), import_id))
            conn.commit()
