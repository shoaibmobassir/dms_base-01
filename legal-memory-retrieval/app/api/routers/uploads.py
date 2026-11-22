"""Upload batch API — folder-preserving multi-file ingest (FirmOS)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.api.acl import ACL_CLAUSE
from app.audit import events as audit
from app.auth.deps import resolve_member
from app.config import settings
from app.db.connection import connect
from app.ingest.upload_batch import create_upload_batch, get_upload_batch, process_upload_batch
from app.ingest.upload_policy import UploadRejected, expand_zip, is_zip_upload

router = APIRouter(tags=["uploads"])

SERVICE = "uploads"


def _custodian(matter_id: str, member_id: str | None) -> bool:
    """Records management adding to a closed file (the signed copy that arrived late, the court's final order)
    without reopening the matter. Not for a matter whose documents were destroyed."""
    from app import access
    from app.records import PERMISSION

    if member_id is None:
        return False
    with connect() as conn:
        if not access.has_permission(conn, member_id, PERMISSION):
            return False
        row = conn.execute("SELECT status, disposition_status FROM matters WHERE matter_id = %s", (matter_id,)).fetchone()
    if row is None or row["status"] not in access.FROZEN:
        return False
    if row["disposition_status"] == "destroyed":
        raise HTTPException(status_code=409, detail="This matter's documents were destroyed at the end of its retention period; nothing can be added to it")
    audit.record("records.file_closed", member_id=member_id, object_type="matter", object_id=matter_id, matter_id=matter_id)
    return True


def _require_matter_access(matter_id: str, member_id: str | None) -> None:
    if _custodian(matter_id, member_id):
        return
    with connect() as conn:
        row = conn.execute(
            f"""
            SELECT 1 FROM matters m LEFT JOIN permissions p ON p.matter_id = m.matter_id
            WHERE m.matter_id = %(matter_id)s AND {ACL_CLAUSE}
            """,
            {"matter_id": matter_id, "member_id": member_id},
        ).fetchone()
    if row is None:
        audit.record("matter.access", member_id=member_id, outcome="denied", object_type="matter", object_id=matter_id)
        raise HTTPException(status_code=404, detail="Matter not found or access denied")
    from app import access
    from app.firm.matters import filing_block

    with connect() as conn:
        blocked = filing_block(conn, matter_id)
        if blocked:
            raise HTTPException(status_code=409, detail=blocked)
        if access.LEVELS.index(access.matter_level(conn, member_id, matter_id)) < access.LEVELS.index("edit"):
            raise HTTPException(status_code=403, detail="You can read this matter but not add documents to it. Ask its lead to add you to the team.")


def _require_workspace(kind: str, container_id: str, member_id: str | None) -> None:
    """Uploading into a workspace: a matter the member can see (as before), a project where they are an
    editor or owner, or their own library."""
    if kind == "matter":
        _require_matter_access(container_id, member_id)
        return
    from app import access

    with connect() as conn:
        level = access.container_level(conn, member_id, kind, container_id)
        archived = (conn.execute("SELECT archived_at FROM projects WHERE project_id = %s", (container_id,)).fetchone()
                    if kind == "project" else None)
    if level == "none":
        raise HTTPException(status_code=404, detail="Workspace not found or access denied")
    if access.LEVELS.index(level) < access.LEVELS.index("edit"):
        raise HTTPException(status_code=403, detail="Requires edit access to this workspace")
    if archived and archived["archived_at"] is not None:
        raise HTTPException(status_code=409, detail="This project is archived; restore it first")


def _owned_batch(batch_id: str, member_id: str | None) -> dict:
    """A batch is visible only to the member who created it (and who can still reach its workspace)."""
    batch = get_upload_batch(batch_id)
    if not batch or batch.get("created_by") != member_id:
        raise HTTPException(status_code=404, detail="Batch not found")
    kind = batch.get("container_kind") or "matter"
    _require_workspace(kind, batch.get("container_id") or batch["matter_id"], member_id)
    return batch


@router.get("/health")
def uploads_health() -> dict:
    return {"service": SERVICE, "status": "ok"}


@router.post("/batches")
def create_batch(
    matter_id: Optional[str] = Form(default=None),
    client_id: Optional[str] = Form(default=None),
    files: list[UploadFile] = File(...),
    relative_paths: Optional[list[str]] = Form(default=None),
    container_kind: str = Form(default="matter"),
    container_id: Optional[str] = Form(default=None),
    folder_prefix: str = Form(default=""),
    # What these files are, as JSON: {"document_type", "status", "doc_date", "author_name", "profile": {field: value}}.
    profile: Optional[str] = Form(default=None),
    # Email in this upload: who can read it once filed. inherit (its folder's readers), participants, or me.
    email_access: Optional[str] = Form(default=None, pattern="^(inherit|participants|me)$"),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    """
    Upload one or more files preserving folder hierarchy.

    Pass ``relative_paths`` aligned with ``files`` (e.g. ``Agreements/SPA.pdf``).
    If omitted, uses each file's ``filename``. Files are streamed from the request's
    spooled temp files to object storage; the whole request is size-capped by
    ``UploadLimitMiddleware`` before parsing.
    """
    if not files:
        raise HTTPException(status_code=400, detail="No files uploaded")
    if member_id:
        from app import usage
        from app.db.connection import connect as _connect

        with _connect() as conn:
            usage.count(conn, member_id, "uploads", len(files))     # daily file limit (plan 36)
    if container_kind not in ("matter", "project", "library", "firm"):
        raise HTTPException(status_code=422, detail="container_kind must be matter, project, library or firm")
    if container_kind == "firm":
        container_id = "templates"
    if container_kind == "matter":
        container_id = container_id or matter_id
    elif container_kind == "library":
        container_id = container_id or member_id
    if not container_id:
        raise HTTPException(status_code=422, detail="Choose where to upload: a matter, a project or your library")
    from app.firm import FirmError
    from app.workspaces import clean_path

    try:
        folder_prefix = clean_path(folder_prefix)
    except FirmError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    _require_workspace(container_kind, container_id, member_id)
    matter_id = container_id if container_kind == "matter" else None
    said = None
    if profile:
        import json as _json

        from app.documents import profile as doc_profile

        try:
            raw = _json.loads(profile)
            if not isinstance(raw, dict):
                raise ValueError
        except ValueError:
            raise HTTPException(status_code=422, detail="profile must be a JSON object") from None
        try:
            with connect() as conn:
                said = doc_profile.for_upload(conn, raw)
        except FirmError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc

    if email_access:
        said = {**(said or {}), "email_access": email_access}

    payloads = []
    left_out: list[dict] = []
    for i, uf in enumerate(files):
        if relative_paths and i < len(relative_paths) and relative_paths[i]:
            rel = relative_paths[i]
        else:
            rel = uf.filename or f"file_{i}"
        if is_zip_upload(rel):
            # A zip is unpacked here: its files are filed under a folder named after it, keeping their folders.
            try:
                inside, skipped = expand_zip(rel, uf.file, max_file_bytes=settings.max_upload_file_mb * 1024 * 1024,
                                             max_total_bytes=settings.max_upload_batch_mb * 1024 * 1024)
            except UploadRejected as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            parent = str(Path(rel).parent).replace("\\", "/")
            prefix = "" if parent in ("", ".") else parent + "/"
            payloads.extend((prefix + path, body) for path, body in inside)
            left_out.extend({**s, "zip": rel} for s in skipped)
            continue
        payloads.append((rel, uf.file))
    if not payloads:
        raise HTTPException(status_code=400, detail="The zip holds no files that can be uploaded" if left_out else "No files uploaded")
    if len(payloads) > settings.max_upload_files:
        raise HTTPException(status_code=413, detail=f"At most {settings.max_upload_files} files per upload")

    try:
        result = create_upload_batch(
            matter_id=matter_id,
            files=payloads,
            client_id=client_id,
            created_by=member_id,
            container_kind=container_kind,
            container_id=container_id,
            folder_prefix=folder_prefix,
            profile=said,
        )
    except UploadRejected as exc:
        audit.record("upload.create", member_id=member_id, outcome="denied", object_type=container_kind,
                     object_id=container_id, matter_id=matter_id, detail={"reason": str(exc)})
        status = 413 if "limit" in str(exc) else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    audit.record("upload.create", member_id=member_id, object_type="upload_batch", object_id=result["batch_id"],
                 matter_id=matter_id, detail={"files": [f["relative_path"] for f in result["files"]],
                                              "kind": container_kind, "id": container_id})
    return {"service": SERVICE, **result, "left_out": left_out}


@router.get("/batches")
def my_batches(limit: int = 15, member_id: str | None = Depends(resolve_member)) -> dict:
    """The caller's recent upload batches (newest first), with each file's outcome, for the Documents page."""
    limit = max(1, min(limit, 50))
    with connect() as conn:
        batches = conn.execute(
            f"""
            SELECT b.batch_id, b.matter_id, m.title AS matter_title, b.container_kind, b.container_id,
                   coalesce(m.title, pr.title, CASE WHEN b.container_kind = 'library' THEN 'My library'
                                                   WHEN b.container_kind = 'firm' THEN 'Firm templates' END) AS workspace_title,
                   b.folder_prefix, b.status, b.total_files, b.created_at
            FROM upload_batches b
            LEFT JOIN matters m ON m.matter_id = b.matter_id
            LEFT JOIN projects pr ON b.container_kind = 'project' AND pr.project_id = b.container_id
            LEFT JOIN permissions p ON p.matter_id = m.matter_id
            WHERE b.created_by = %(member_id)s
              AND CASE WHEN b.container_kind = 'matter' THEN m.matter_id IS NOT NULL AND {ACL_CLAUSE}
                       WHEN b.container_kind = 'library' THEN b.container_id = %(member_id)s
                       WHEN b.container_kind = 'firm' THEN TRUE
                       ELSE EXISTS (SELECT 1 FROM project_members pm
                                    LEFT JOIN team_members tm ON pm.principal_type = 'team' AND tm.team_id = pm.principal_id
                                    WHERE pm.project_id = b.container_id
                                      AND ((pm.principal_type = 'member' AND pm.principal_id = %(member_id)s)
                                           OR tm.member_id = %(member_id)s)) END
            ORDER BY b.created_at DESC LIMIT %(limit)s
            """,
            {"member_id": member_id, "limit": limit},
        ).fetchall()
        out = []
        for b in batches:
            files = conn.execute(
                "SELECT relative_path, status, document_id, error FROM upload_batch_files WHERE batch_id = %s ORDER BY relative_path",
                (b["batch_id"],),
            ).fetchall()
            counts = {k: sum(1 for f in files if f["status"] == k) for k in ("indexed", "skipped", "failed", "quarantined")}
            out.append({**b, "created_at": b["created_at"].isoformat(), "files": files,
                        "indexed": counts["indexed"], "duplicates": counts["skipped"],
                        "failed": counts["failed"] + counts["quarantined"],
                        "retryable": counts["failed"] > 0})
    return {"service": SERVICE, "batches": out}


class VersionOf(BaseModel):
    relative_path: str = Field(min_length=1, max_length=1024)


@router.post("/batches/{batch_id}/files/version-of")
def confirm_version_of(batch_id: str, body: VersionOf, member_id: str | None = Depends(resolve_member)) -> dict:
    """Plan 40 V6: the uploader accepts "this looks like a new version of …" for one file of their batch."""
    from app.ingest.upload_batch import accept_suggested_version

    _owned_batch(batch_id, member_id)
    try:
        out = accept_suggested_version(batch_id, body.relative_path, member_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit.record("upload.version_of", member_id=member_id, object_type="document", object_id=out["document_id"],
                 detail={"batch": batch_id, "version_id": out["version_id"], "separate_copy": out["separate_copy"]})
    return out


@router.get("/batches/{batch_id}")
def get_batch(batch_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"service": SERVICE, "batch": _owned_batch(batch_id, member_id)}


@router.post("/batches/{batch_id}/run")
def run_batch(batch_id: str, member_id: str | None = Depends(resolve_member)):
    """Process pending files with per-file failure isolation.

    INGEST_MODE=queue (production): mark the batch queued and return 202; the ingest
    worker processes it and the client polls GET /batches/{id}.
    """
    batch = _owned_batch(batch_id, member_id)
    if settings.ingest_mode == "queue":
        from app.workers.ingest import enqueue

        enqueue(batch_id)
        audit.record("upload.process", member_id=member_id, object_type="upload_batch", object_id=batch_id,
                     matter_id=batch["matter_id"], detail={"status": "queued"})
        return JSONResponse(status_code=202, content={"service": SERVICE, "batch_id": batch_id, "status": "queued"})
    try:
        result = process_upload_batch(batch_id, created_by=member_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    audit.record("upload.process", member_id=member_id, object_type="upload_batch", object_id=batch_id,
                 matter_id=batch["matter_id"], detail={k: result.get(k) for k in ("status", "indexed", "skipped", "failed")})
    return {"service": SERVICE, **result}


# ── resumable upload (plan 23): one large file sent in parts ─────────────────

class SessionStart(BaseModel):
    relative_path: str = Field(min_length=1, max_length=1000)
    size_bytes: int = Field(gt=0)
    sha256: str | None = Field(default=None, max_length=64)
    matter_id: str | None = None
    container_kind: str = "matter"
    container_id: str | None = None
    folder_prefix: str = Field(default="", max_length=1000)
    profile: dict | None = None
    email_access: str | None = Field(default=None, pattern="^(inherit|participants|me)$")


def _sessions(fn, *args, **kwargs):
    from app.ingest import upload_sessions

    try:
        return fn(*args, **kwargs)
    except upload_sessions.SessionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.post("/sessions", status_code=201)
def start_session(body: SessionStart, member_id: str | None = Depends(resolve_member)) -> dict:
    """Begin sending one large file in parts. Answers with the part size and which parts are still wanted
    (some may already be here: the same file started earlier carries on)."""
    from app.firm import FirmError
    from app.ingest import upload_sessions
    from app.workspaces import clean_path

    kind = body.container_kind
    if kind not in ("matter", "project", "library", "firm"):
        raise HTTPException(status_code=422, detail="container_kind must be matter, project, library or firm")
    container_id = "templates" if kind == "firm" else (body.container_id or (body.matter_id if kind == "matter" else member_id if kind == "library" else None))
    if not container_id:
        raise HTTPException(status_code=422, detail="Choose where to upload: a matter, a project or your library")
    try:
        prefix = clean_path(body.folder_prefix)
    except FirmError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    _require_workspace(kind, container_id, member_id)
    said = None
    if body.profile:
        from app.documents import profile as doc_profile

        try:
            with connect() as conn:
                said = doc_profile.for_upload(conn, body.profile)
        except FirmError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    if body.email_access:
        said = {**(said or {}), "email_access": body.email_access}
    out = _sessions(upload_sessions.start, member_id=member_id, container_kind=kind, container_id=container_id, folder_prefix=prefix,
                    relative_path=body.relative_path, size_bytes=body.size_bytes, sha256=body.sha256, profile=said)
    return {"service": SERVICE, **out}


@router.get("/sessions/{session_id}")
def get_session(session_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Which parts have arrived and which are missing."""
    from app.ingest import upload_sessions

    return {"service": SERVICE, **_sessions(upload_sessions.status, session_id, member_id)}


@router.put("/sessions/{session_id}/parts/{part_no}")
async def put_session_part(session_id: str, part_no: int, request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    """One part of the file, as the raw request body. Sending a part again replaces it."""
    from starlette.concurrency import run_in_threadpool

    from app.ingest import upload_sessions

    data = await request.body()
    out = await run_in_threadpool(_sessions, upload_sessions.put_part, session_id, member_id, part_no, data, request.headers.get("x-part-sha256"))
    return {"service": SERVICE, **out}


@router.delete("/sessions/{session_id}", status_code=204)
def cancel_session(session_id: str, member_id: str | None = Depends(resolve_member)):
    from fastapi.responses import Response

    from app.ingest import upload_sessions

    _sessions(upload_sessions.cancel, session_id, member_id)
    return Response(status_code=204)


@router.post("/sessions/{session_id}/complete")
def complete_session(session_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Every part is in: put the file together and hand it over as an upload batch (then run the batch as usual)."""
    from app.ingest import upload_sessions

    session, whole = _sessions(upload_sessions.assemble, session_id, member_id)
    kind, container_id = session["container_kind"], session["container_id"]
    matter_id = container_id if kind == "matter" else None
    limit = settings.max_resumable_file_mb * 1024 * 1024
    left_out: list[dict] = []
    try:
        _require_workspace(kind, container_id, member_id)      # access may have changed since the first part
        rel = session["relative_path"]
        payloads = [(rel, whole)]
        if is_zip_upload(rel):
            inside, skipped = expand_zip(rel, whole, max_file_bytes=settings.max_upload_file_mb * 1024 * 1024,
                                         max_total_bytes=settings.max_upload_batch_mb * 1024 * 1024)
            parent = str(Path(rel).parent).replace("\\", "/")
            prefix = "" if parent in ("", ".") else parent + "/"
            payloads = [(prefix + path, body) for path, body in inside]
            left_out = [{**s, "zip": rel} for s in skipped]
            if not payloads:
                raise UploadRejected("The zip holds no files that can be uploaded")
        result = create_upload_batch(matter_id=matter_id, files=payloads, created_by=member_id, container_kind=kind, container_id=container_id,
                                     folder_prefix=session["folder_prefix"], profile=session["profile"] or None, max_file_bytes=limit)
    except UploadRejected as exc:
        # The file itself is not acceptable: sending its parts again would not help.
        _sessions(upload_sessions.cancel, session_id, member_id)
        audit.record("upload.create", member_id=member_id, outcome="denied", object_type=kind, object_id=container_id,
                     matter_id=matter_id, detail={"reason": str(exc), "session": session_id})
        raise HTTPException(status_code=413 if "limit" in str(exc) else 400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        whole.close()
    upload_sessions.finished(session_id, result["batch_id"])
    audit.record("upload.create", member_id=member_id, object_type="upload_batch", object_id=result["batch_id"], matter_id=matter_id,
                 detail={"files": [f["relative_path"] for f in result["files"]], "kind": kind, "id": container_id,
                         "in_parts": True, "bytes": session["size_bytes"]})
    return {"service": SERVICE, **result, "left_out": left_out}
