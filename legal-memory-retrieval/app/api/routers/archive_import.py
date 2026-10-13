"""Importing a document archive (plan 21, S15b). Mounted at /api/archive-imports.

Plan (reads the zip, proposes a matter per folder, files nothing) → map → run.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from app.auth.deps import resolve_member
from app.config import settings
from app.db.connection import connect
from app.firm import archive_import

router = APIRouter(tags=["archive-imports"])
SERVICE = "archive-imports"


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except archive_import.ImportError_ as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail}) from exc


@router.get("/health")
def archive_import_health() -> dict:
    return {"service": SERVICE, "status": "ok"}


@router.get("")
def get_imports(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"service": SERVICE, "items": _run(archive_import.recent, member_id)}


@router.post("", status_code=201)
async def post_plan(file: UploadFile = File(...), member_id: str | None = Depends(resolve_member)) -> dict:
    """Read a zip of folders (one per matter) and propose where each folder goes. Nothing is filed."""
    limit = settings.max_upload_batch_mb * 1024 * 1024
    data = await file.read(limit + 1)
    return _run(archive_import.plan, member_id, file.filename or "archive.zip", data)


@router.get("/matters")
def get_matters(q: str = Query(default="", max_length=120), member_id: str | None = Depends(resolve_member)) -> dict:
    """Matters a folder can be mapped to: by number, reference, name or client."""
    return {"service": SERVICE, "items": _run(archive_import.find_matters, member_id, q)}


@router.get("/{import_id}")
def get_import(import_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """The plan, and once it has run, what happened to each folder."""
    return _run(archive_import.get, member_id, import_id)


class Mapping(BaseModel):
    folders: dict[str, str | None] = Field(description="folder → matter id; null leaves the folder out")


@router.put("/{import_id}/mapping")
def put_mapping(import_id: str, body: Mapping, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(archive_import.set_mapping, member_id, import_id, body.folders)


@router.post("/{import_id}/run")
def post_run(import_id: str, wait: bool = Query(default=False, description="answer only when the import has finished"),
             member_id: str | None = Depends(resolve_member)) -> dict:
    """File every mapped folder into its matter."""
    return _run(archive_import.start, member_id, import_id, wait)
