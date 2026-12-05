"""The firm's approved AI models (plan 38, phase 7): members see them; administrators change them."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from app.auth.deps import resolve_member
from app.db.connection import connect
from app.firm import FirmError
from app.llm import approved

router = APIRouter(tags=["ai"])


class ModelIn(BaseModel):
    provider: str = Field(max_length=20)
    label: str | None = Field(default=None, max_length=120)
    region: str | None = Field(default=None, max_length=60)
    retention: str | None = Field(default=None, max_length=300)
    roles: list[str] = Field(default_factory=lambda: ["writer"], max_length=5)
    default_roles: list[str] = Field(default_factory=list, max_length=5)
    reasoning: bool = False


def _run(fn, *args):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args))
        except FirmError as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.get("/health")
def ai_health() -> dict:
    return {"status": "ok", "service": "ai"}


@router.get("/models")
def list_models(member_id: str | None = Depends(resolve_member)) -> dict:
    """Every approved model, its jobs and defaults (members choose writer models for their conversations)."""
    return {"items": _run(approved.catalogue)}


@router.put("/models/{model_id}")
def save_model(model_id: str, body: ModelIn, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(approved.save, member_id, model_id, body.model_dump())


@router.delete("/models/{model_id}")
def withdraw_model(model_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(approved.withdraw, member_id, model_id)
