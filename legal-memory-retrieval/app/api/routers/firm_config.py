"""Firm settings and pick-lists (plan 21 S2).

Mounted at /api/settings and /api/lookups. Any signed-in member reads them (the UI needs
captions, limits and the values to offer); changing them needs ``settings.manage``.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from app.auth.deps import resolve_member
from app.db.connection import connect
from app.firm import FirmError, lookups, settings as firm_settings

settings_router = APIRouter(tags=["settings"])
lookups_router = APIRouter(tags=["lookups"])


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except FirmError as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail=jsonable_encoder({"message": exc.detail, **exc.extra})) from exc


# ── settings ─────────────────────────────────────────────────────────────────

class SettingValue(BaseModel):
    value: Any


@settings_router.get("/health")
def settings_health() -> dict:
    return {"service": "settings", "status": "ok"}


@settings_router.get("")
def list_settings(member_id: str | None = Depends(resolve_member)) -> dict:
    """Every firm setting with its value, default and the words for the settings screen."""
    return {"items": _run(firm_settings.describe)}


@settings_router.get("/values")
def setting_values(member_id: str | None = Depends(resolve_member)) -> dict:
    """Just key -> value, for screens that only need to read settings."""
    return _run(firm_settings.values)


@settings_router.put("/{key}")
def put_setting(key: str, body: SettingValue, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(firm_settings.set_value, member_id, key, body.value)


@settings_router.delete("/{key}")
def reset_setting(key: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Put a setting back to its default."""
    return _run(firm_settings.reset, member_id, key)


# ── pick-lists ───────────────────────────────────────────────────────────────

class ListCreate(BaseModel):
    list_key: str = Field(min_length=2, max_length=49)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=500)


class ValueCreate(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    value_key: str | None = Field(default=None, max_length=64)
    parent_value_key: str | None = None
    attrs: dict[str, Any] | None = None


class ValuePatch(BaseModel):
    label: str | None = Field(default=None, max_length=200)
    active: bool | None = None
    sort_order: int | None = None
    parent_value_key: str | None = None
    attrs: dict[str, Any] | None = None


class OrderBody(BaseModel):
    value_keys: list[str] = Field(max_length=5000)


@lookups_router.get("/health")
def lookups_health() -> dict:
    return {"service": "lookups", "status": "ok"}


@lookups_router.get("")
def list_lookups(include_inactive: bool = Query(default=False), member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(lookups.all_lists, include_inactive=include_inactive)}


@lookups_router.post("", status_code=201)
def post_list(body: ListCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(lookups.create_list, member_id, body.list_key, body.name, body.description)


@lookups_router.get("/{list_key}")
def get_list(list_key: str, include_inactive: bool = Query(default=False),
             member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(lookups.one_list, list_key, include_inactive=include_inactive)


@lookups_router.delete("/{list_key}", status_code=204)
def delete_list(list_key: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(lookups.delete_list, member_id, list_key)


@lookups_router.post("/{list_key}/values", status_code=201)
def post_value(list_key: str, body: ValueCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(lookups.add_value, member_id, list_key, body.label, value_key=body.value_key,
                parent_value_key=body.parent_value_key, attrs=body.attrs)


@lookups_router.patch("/{list_key}/values/{value_key}")
def patch_value(list_key: str, value_key: str, body: ValuePatch, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(lookups.update_value, member_id, list_key, value_key, body.model_dump(exclude_unset=True))


@lookups_router.put("/{list_key}/order")
def put_order(list_key: str, body: OrderBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(lookups.reorder, member_id, list_key, body.value_keys)
