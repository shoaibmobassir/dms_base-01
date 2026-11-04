"""Keys for programs (plan 25 S3). Mounted at /api/keys.

Anyone may hold keys for their own tools (if the firm allows it); every key in the firm, and service accounts for
other systems, need ``apikeys.manage``. A secret is in the answer that makes it and nowhere else, ever.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth import step_up
from app import access
from app.auth import keys
from app.auth.deps import resolve_member
from app.db.connection import connect

router = APIRouter(tags=["keys"])


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return fn(conn, *args, **kwargs)
        except (access.AccessError, keys.KeyError_) as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


def signed_in_in_person(request: Request) -> None:
    """Keys are made from a signed-in session, never with another key: a leaked key must not be able to make
    itself a successor that outlives its revocation. (Stopping a key with a key is allowed.)"""
    if getattr(request.state, "key_id", None):
        raise HTTPException(status_code=403, detail="Make keys while signed in, not with another key")


class KeyCreate(BaseModel):
    label: str = Field(min_length=2, max_length=80)
    scopes: list[Literal["full", "read", "mcp", "context"]] = Field(default_factory=lambda: ["full"], min_length=1)
    expires_in_days: int | None = Field(default=90, ge=1, le=keys.MAX_DAYS)


class ServiceAccountCreate(BaseModel):
    purpose: Literal["sync"]
    name: str | None = Field(default=None, max_length=80)
    expires_in_days: int | None = Field(default=None, ge=1, le=keys.MAX_DAYS)


@router.get("/health")
def keys_health() -> dict:
    return {"service": "keys", "status": "ok"}


@router.get("/scopes")
def get_scopes() -> dict:
    return {"items": [{"scope": k, "label": v, "personal": k in keys.PERSON_SCOPES} for k, v in keys.SCOPES.items()],
            "max_days": keys.MAX_DAYS}


@router.get("")
def get_my_keys(include_revoked: bool = Query(default=False), member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(keys.list_keys, member_id, include_revoked=include_revoked)}


@router.post("", status_code=201, dependencies=[Depends(step_up.required), Depends(signed_in_in_person)])
def post_key(body: KeyCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(keys.issue_own, member_id, label=body.label, scopes=list(body.scopes), expires_in_days=body.expires_in_days)


@router.get("/all")
def get_all_keys(include_revoked: bool = Query(default=False), member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(keys.list_keys, member_id, everyone=True, include_revoked=include_revoked)}


@router.post("/service-accounts", status_code=201, dependencies=[Depends(step_up.required), Depends(signed_in_in_person)])
def post_service_account(body: ServiceAccountCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(keys.create_service_account, member_id, purpose=body.purpose, name=body.name, expires_in_days=body.expires_in_days)


@router.post("/{key_id}/rotate", status_code=201, dependencies=[Depends(step_up.required), Depends(signed_in_in_person)])
def post_rotate(key_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    if not keys.valid_key_id(key_id):
        raise HTTPException(status_code=404, detail="Key not found")
    return _run(keys.rotate, member_id, key_id)


@router.delete("/{key_id}")
def delete_key(key_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    if not keys.valid_key_id(key_id):
        raise HTTPException(status_code=404, detail="Key not found")
    return _run(keys.revoke, member_id, key_id)
