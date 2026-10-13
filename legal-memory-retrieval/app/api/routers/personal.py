"""A person's own lists: recently opened, favourites, saved searches (plan 21, S10). Mounted at /api/me.

Related documents live with the document: /api/documents/{id}/related (see documents_router).
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field

from app import personal
from app.auth.deps import resolve_member
from app.db.connection import connect

router = APIRouter(tags=["personal"])
SERVICE = "personal"


def run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except personal.PersonalError as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail}) from exc


@router.get("/health")
def personal_health() -> dict:
    return {"service": SERVICE, "status": "ok"}


@router.get("/recents")
def get_recents(type: Literal["document", "matter"] = Query(default="document"), limit: int = Query(default=20, ge=1, le=100),
                member_id: str | None = Depends(resolve_member)) -> dict:
    """What the caller opened most recently, newest first (only what they can still open)."""
    return {"service": SERVICE, "items": run(personal.recents, member_id, type, limit)}


@router.get("/favourites")
def get_favourites(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"service": SERVICE, "items": run(personal.favourites, member_id)}


@router.put("/favourites/{object_type}/{object_id}")
def put_favourite(object_type: str, object_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return run(personal.set_favourite, member_id, object_type, object_id.upper(), True)


@router.delete("/favourites/{object_type}/{object_id}")
def delete_favourite(object_type: str, object_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return run(personal.set_favourite, member_id, object_type, object_id.upper(), False)


class SearchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["documents", "matters", "search"]
    params: dict[str, Any] = Field(default_factory=dict)
    shared: bool = False


class SearchPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=200)
    params: dict[str, Any] | None = None
    shared: bool | None = None


@router.get("/saved-searches")
def get_saved_searches(kind: Literal["documents", "matters", "search"] | None = Query(default=None),
                       member_id: str | None = Depends(resolve_member)) -> dict:
    """The caller's saved searches, then those shared with the firm."""
    return {"service": SERVICE, "items": run(personal.saved_searches, member_id, kind)}


@router.post("/saved-searches", status_code=201)
def post_saved_search(body: SearchCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    return run(personal.save_search, member_id, body.name, body.kind, body.params, body.shared)


@router.patch("/saved-searches/{search_id}")
def patch_saved_search(search_id: str, body: SearchPatch, member_id: str | None = Depends(resolve_member)) -> dict:
    return run(personal.update_search, member_id, search_id, body.model_dump(exclude_unset=True))


@router.delete("/saved-searches/{search_id}", status_code=204)
def delete_saved_search(search_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    run(personal.delete_search, member_id, search_id)
