"""``/api/privacy``: a person's data export and erasure (plan 38, R8.6/R8.7). Both ask for a recent confirmation."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from app import access
from app.auth import step_up
from app.auth.deps import resolve_member
from app.db.connection import connect
from app.privacy import member_data

router = APIRouter(tags=["privacy"])


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return fn(conn, *args, **kwargs)
        except (member_data.PrivacyError, access.AccessError) as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


class ErasureIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


@router.get("/health")
def health() -> dict:
    return {"service": "privacy", "status": "ok"}


@router.get("/members/{target}/export.zip", dependencies=[Depends(step_up.required)])
def export_member(target: str, member_id: str | None = Depends(resolve_member)) -> Response:
    """Everything held about a person: their own download, or an administrator's for a request they received."""
    data, name = _run(member_data.export, member_id, target)
    return Response(content=data, media_type="application/zip",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@router.get("/members/{target}/erasure-preview")
def erasure_preview(target: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return jsonable_encoder(_run(member_data.preview, member_id, target))


@router.post("/members/{target}/erasure", status_code=202, dependencies=[Depends(step_up.required)])
def erase_member(target: str, body: ErasureIn, request: Request, background: BackgroundTasks,
                 member_id: str | None = Depends(resolve_member)) -> dict:
    job = _run(member_data.start, member_id, target, body.reason)
    background.add_task(member_data.run, job["erasure_id"], getattr(request.state, "firm_id", None))
    return jsonable_encoder(job)


@router.get("/erasures")
def erasures(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": jsonable_encoder(_run(member_data.listing, member_id))}


@router.get("/erasures/{erasure_id}")
def erasure(erasure_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return jsonable_encoder(_run(member_data.status, member_id, erasure_id))
