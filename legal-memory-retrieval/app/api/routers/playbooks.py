"""Playbooks (plan 22, W5): mounted at /api/playbooks. Services live in ``app/playbooks``."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from app import playbooks as svc
from app.auth.deps import resolve_member
from app.db.connection import connect
from app.firm import FirmError

router = APIRouter(tags=["playbooks"])


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except FirmError as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail=jsonable_encoder({"message": exc.detail, **exc.extra})) from exc


class Column(BaseModel):
    label: str = Field(max_length=120)
    question: str = Field(max_length=2000)
    answer_format: Literal["text", "date", "yes_no", "number", "money", "list", "choice"] = "text"
    choices: list[str] = Field(default_factory=list, max_length=20)
    assess: Literal["none", "risk"] = "none"
    risk_position: str | None = Field(default=None, max_length=500)


class Position(BaseModel):
    topic: str = Field(max_length=120)
    standard: str = Field(max_length=500)
    fallback: str | None = Field(default=None, max_length=500)
    walk_away: str | None = Field(default=None, max_length=500)


class Ask(BaseModel):
    id: str | None = Field(default=None, max_length=40)
    question: str = Field(max_length=300)
    kind: Literal["text", "choice", "documents"] = "text"
    options: list[str] = Field(default_factory=list, max_length=10)


class PlaybookIn(BaseModel):
    kind: Literal["instructions", "columns"]
    title: str = Field(max_length=200)
    summary: str | None = Field(default=None, max_length=500)
    practice_area: str | None = Field(default=None, max_length=100)
    jurisdiction: str | None = Field(default=None, max_length=100)
    language: str | None = Field(default=None, max_length=50)
    body_md: str = Field(default="", max_length=60000)
    columns: list[Column] = Field(default_factory=list, max_length=30)
    document_ids: list[str] = Field(default_factory=list, max_length=20)
    positions: list[Position] = Field(default_factory=list, max_length=40)
    asks: list[Ask] = Field(default_factory=list, max_length=12)
    forum: list[Literal["international", "india"]] = Field(default_factory=list)


class PlaybookPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    summary: str | None = Field(default=None, max_length=500)
    practice_area: str | None = Field(default=None, max_length=100)
    jurisdiction: str | None = Field(default=None, max_length=100)
    language: str | None = Field(default=None, max_length=50)
    body_md: str | None = Field(default=None, max_length=60000)
    columns: list[Column] | None = Field(default=None, max_length=30)
    document_ids: list[str] | None = Field(default=None, max_length=20)
    positions: list[Position] | None = Field(default=None, max_length=40)
    asks: list[Ask] | None = Field(default=None, max_length=12)
    forum: list[Literal["international", "india"]] | None = None
    row_version: int | None = None


class ShareIn(BaseModel):
    principal_type: Literal["member", "team"] = "member"
    principal_id: str
    level: Literal["view", "edit"] | None = "view"


@router.get("/health")
def health() -> dict:
    return {"service": "playbooks", "status": "ok"}


@router.get("")
def list_playbooks(kind: Literal["instructions", "columns"] | None = None, q: str | None = None,
                   source: Literal["shipped", "firm", "personal"] | None = None,
                   member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(svc.list_playbooks, member_id, kind=kind, q=q, source=source)}


@router.post("", status_code=201)
def create_playbook(body: PlaybookIn, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.create_playbook, member_id, body.model_dump())


class QuickActionIn(BaseModel):
    on: bool = True
    prompt: str | None = Field(default=None, max_length=300)
    needs_documents: bool = False


class PinIn(BaseModel):
    pinned: bool = True


@router.get("/quick-actions")
def quick_actions(member_id: str | None = Depends(resolve_member)) -> dict:
    """Tiles for the Assistant's empty thread: the firm's quick actions and your pinned playbooks."""
    return {"items": _run(svc.quick_actions, member_id)}


@router.put("/{playbook_id}/pin")
def pin_playbook(playbook_id: str, body: PinIn, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.pin_playbook, member_id, playbook_id, body.pinned)


class ReviewIn(BaseModel):
    decision: Literal["approved", "changes_requested"]
    note: str = Field(default="", max_length=2000)


@router.post("/{playbook_id}/review")
def review_playbook(playbook_id: str, body: ReviewIn, member_id: str | None = Depends(resolve_member)) -> dict:
    """A lawyer reviews the playbook's current version (plan 38, 5.6): approved, or changes requested with a note."""
    return _run(svc.review_playbook, member_id, playbook_id, body.decision, body.note)


@router.put("/{playbook_id}/quick-action")
def set_quick_action(playbook_id: str, body: QuickActionIn, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.set_quick_action, member_id, playbook_id, body.on, body.prompt, body.needs_documents)


@router.get("/{playbook_id}")
def get_playbook(playbook_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.get_playbook, member_id, playbook_id)


@router.patch("/{playbook_id}")
def update_playbook(playbook_id: str, body: PlaybookPatch, member_id: str | None = Depends(resolve_member)) -> dict:
    changes = body.model_dump(exclude_unset=True)
    version = changes.pop("row_version", None)
    return _run(svc.update_playbook, member_id, playbook_id, changes, version)


@router.post("/{playbook_id}/duplicate", status_code=201)
def duplicate_playbook(playbook_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.duplicate_playbook, member_id, playbook_id)


@router.get("/{playbook_id}/versions")
def playbook_versions(playbook_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(svc.list_versions, member_id, playbook_id)}


@router.get("/{playbook_id}/versions/{version}")
def playbook_version(playbook_id: str, version: int, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.get_version, member_id, playbook_id, version)


@router.get("/{playbook_id}/update")
def playbook_update_diff(playbook_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """For a copy: what changed in the playbook it was copied from since then, and what you changed."""
    return _run(svc.update_diff, member_id, playbook_id)


@router.post("/{playbook_id}/update")
def playbook_take_update(playbook_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.take_update, member_id, playbook_id)


@router.post("/{playbook_id}/publish")
def publish_playbook(playbook_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.publish_playbook, member_id, playbook_id)


@router.put("/{playbook_id}/shares")
def share_playbook(playbook_id: str, body: ShareIn, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.share_playbook, member_id, playbook_id, body.principal_type, body.principal_id, body.level)


@router.delete("/{playbook_id}")
def archive_playbook(playbook_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.archive_playbook, member_id, playbook_id)
