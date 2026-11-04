"""Records management (plan 21, S14). Mounted at /api/records.

Retention schedules, legal holds, what is due, disposal with two people, declared records, client-file export.
"""
from __future__ import annotations

from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from app.auth import step_up
from app import records
from app.auth.deps import resolve_member
from app.db.connection import connect

router = APIRouter(tags=["records"])
SERVICE = "records"


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except records.RecordsError as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail, **exc.extra}) from exc


@router.get("/health")
def records_health() -> dict:
    return {"service": SERVICE, "status": "ok"}


# ── schedules ──

class ScheduleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    years: int | None = None
    starts_from: str | None = None
    action: str | None = None
    matter_types: list[str] | None = Field(default=None, max_length=100)
    is_default: bool | None = None
    active: bool | None = None


@router.get("/schedules")
def get_schedules(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"service": SERVICE, "items": _run(records.schedules, member_id)}


@router.post("/schedules", status_code=201)
def post_schedule(body: ScheduleBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(records.save_schedule, member_id, body.model_dump(exclude_unset=True))


@router.patch("/schedules/{schedule_id}")
def patch_schedule(schedule_id: str, body: ScheduleBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(records.save_schedule, member_id, body.model_dump(exclude_unset=True), schedule_id)


@router.delete("/schedules/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(records.delete_schedule, member_id, schedule_id)


# ── holds ──

class HoldCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    reason: str = Field(min_length=3, max_length=1000)
    matter_ids: list[str] = Field(default_factory=list, max_length=2000)


class HoldMatters(BaseModel):
    matter_ids: list[str] = Field(min_length=1, max_length=2000)


class Reason(BaseModel):
    reason: str = Field(default="", max_length=1000)


@router.get("/holds")
def get_holds(released: bool = Query(default=False, description="also holds that were released"), member_id: str | None = Depends(resolve_member)) -> dict:
    return {"service": SERVICE, "items": _run(records.holds, member_id, released)}


@router.post("/holds", status_code=201)
def post_hold(body: HoldCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(records.create_hold, member_id, body.name, body.reason, body.matter_ids)


@router.get("/holds/{hold_id}")
def get_hold(hold_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(records.hold_detail, member_id, hold_id)


@router.post("/holds/{hold_id}/matters")
def post_hold_matters(hold_id: str, body: HoldMatters, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(records.add_to_hold, member_id, hold_id, body.matter_ids)


@router.post("/holds/{hold_id}/matters/{matter_id}/remove", dependencies=[Depends(step_up.required)])
def post_hold_remove(hold_id: str, matter_id: str, body: Reason, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(records.remove_from_hold, member_id, hold_id, matter_id, body.reason)


@router.post("/holds/{hold_id}/release", dependencies=[Depends(step_up.required)])
def post_hold_release(hold_id: str, body: Reason, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(records.release_hold, member_id, hold_id, body.reason)


# ── a matter's record, what is due, disposal ──

class RetentionDate(BaseModel):
    due: str | None = Field(default=None, description="YYYY-MM-DD, or null to hand the matter back to its schedule")
    reason: str = Field(default="", max_length=1000)


class Proposal(BaseModel):
    action: Literal["destroy", "keep"]
    note: str = Field(default="", max_length=1000)


class Decision(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=1000)
    extend_years: int | None = Field(default=None, ge=1, le=50)


@router.get("/matters/{matter_id}")
def get_matter_record(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """The matter's retention schedule and date, its holds, and any disposal waiting for approval."""
    return _run(records.matter_record, member_id, matter_id)


@router.put("/matters/{matter_id}/retention")
def put_matter_retention(matter_id: str, body: RetentionDate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(records.set_due, member_id, matter_id, body.due, body.reason)


@router.get("/due")
def get_due(within_days: int = Query(default=0, ge=0, le=3650), member_id: str | None = Depends(resolve_member)) -> dict:
    """Closed matters whose retention date has come, not on hold and not yet dealt with."""
    return {"service": SERVICE, "items": _run(records.due, member_id, within_days)}


@router.post("/matters/{matter_id}/disposition", status_code=201)
def post_disposition(matter_id: str, body: Proposal, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(records.propose, member_id, matter_id, body.action, body.note)


@router.get("/dispositions")
def get_dispositions(status: Literal["proposed", "approved", "refused", "withdrawn"] = Query(default="proposed"),
                     member_id: str | None = Depends(resolve_member)) -> dict:
    return {"service": SERVICE, "items": _run(records.dispositions, member_id, status)}


@router.get("/dispositions/{disposition_id}")
def get_disposition(disposition_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """One disposal, with its certificate once the documents were destroyed."""
    return _run(records.disposition, member_id, disposition_id)


@router.post("/dispositions/{disposition_id}/decision")
def post_disposition_decision(disposition_id: str, body: Decision, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(records.decide, member_id, disposition_id, body.approve, body.note, body.extend_years)


@router.get("/matters/{matter_id}/export.zip", dependencies=[Depends(step_up.required)])
def get_matter_export(matter_id: str, all_versions: bool = Query(default=False), member_id: str | None = Depends(resolve_member)) -> Response:
    """The matter's whole file as one zip with an index (for a client taking their file away). ``all_versions`` adds
    every earlier version, the audit trail and a signed manifest of hashes (hand-over, disputes)."""
    with connect() as conn:
        try:
            data, name = records.export_matter(conn, member_id, matter_id, all_versions=all_versions)
        except records.RecordsError as exc:
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail}) from exc
    return Response(content=data, media_type="application/zip", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@router.get("/matters/{matter_id}/documents.zip", dependencies=[Depends(step_up.required)])
def get_documents_zip(matter_id: str, folder: str | None = Query(default=None, max_length=500),
                      ids: list[str] | None = Query(default=None, description="only these documents"),
                      member_id: str | None = Depends(resolve_member)) -> Response:
    """A zip of what the caller may download in this matter: all of it, one folder with its sub-folders, or chosen documents."""
    with connect() as conn:
        try:
            data, name = records.zip_documents(conn, member_id, matter_id, folder, ids)
        except records.RecordsError as exc:
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail}) from exc
    return Response(content=data, media_type="application/zip", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


# ── a document as a record ──

@router.get("/documents/{document_id}")
def get_document_record(document_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(records.document_record, member_id, document_id.upper())


@router.post("/documents/{document_id}/declare")
def post_declare(document_id: str, body: Reason, member_id: str | None = Depends(resolve_member)) -> dict:
    """Keep this document exactly as it is from now on."""
    return _run(records.declare, member_id, document_id.upper(), body.reason)


@router.post("/documents/{document_id}/undeclare")
def post_undeclare(document_id: str, body: Reason, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(records.undeclare, member_id, document_id.upper(), body.reason)
