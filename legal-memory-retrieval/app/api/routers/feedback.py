"""``/api/feedback``: the in-app feedback form (plan 38, R8.5)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from app import access, feedback
from app.auth.deps import resolve_member
from app.db.connection import connect

router = APIRouter(tags=["feedback"])


class FeedbackIn(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=5000)
    page: str = Field(default="", max_length=500)
    screenshot: str | None = Field(default=None, max_length=3_000_000)   # a data: address, ≤ 2 MB of image


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except (feedback.FeedbackError, access.AccessError) as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.get("/health")
def health() -> dict:
    return {"service": "feedback", "status": "ok"}


@router.post("", status_code=201)
def send_feedback(body: FeedbackIn, request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(feedback.submit, member_id, subject=body.subject, message=body.message, page=body.page,
                screenshot=body.screenshot, user_agent=request.headers.get("user-agent", ""))


@router.get("")
def list_feedback(limit: int = Query(default=100, ge=1, le=500), member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(feedback.listing, member_id, limit)}
