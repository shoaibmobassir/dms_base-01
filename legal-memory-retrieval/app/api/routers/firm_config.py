"""Firm settings and pick-lists (plan 21 S2).

Mounted at /api/settings and /api/lookups. Any signed-in member reads them (the UI needs
captions, limits and the values to offer); changing them needs ``settings.manage``.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field

from app.auth import step_up
from app.auth.deps import resolve_member
from app.db.connection import connect
from app.firm import FirmError, lookups, profile_fields, settings as firm_settings, templates

settings_router = APIRouter(tags=["settings"])
lookups_router = APIRouter(tags=["lookups"])
fields_router = APIRouter(tags=["profile fields"])
templates_router = APIRouter(tags=["matter templates"])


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


def _confirm_if_sign_in(request: Request, member_id: str | None, key: str) -> None:
    """How people sign in is a security decision: changing it asks the person to confirm it is them (plan 38 R8.3)."""
    s = firm_settings.BY_KEY.get(key)
    if s is not None and s.group == firm_settings.SIGN_IN_GROUP:
        step_up.required(request, member_id)


@settings_router.put("/{key}")
def put_setting(key: str, body: SettingValue, request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    _confirm_if_sign_in(request, member_id, key)
    return _run(firm_settings.set_value, member_id, key, body.value)


@settings_router.delete("/{key}")
def reset_setting(key: str, request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    """Put a setting back to its default."""
    _confirm_if_sign_in(request, member_id, key)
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


# ── profile fields ───────────────────────────────────────────────────────────

class FieldCreate(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    kind: str
    field_key: str | None = Field(default=None, max_length=49)
    lookup_list_key: str | None = None
    section: str = Field(default="Details", max_length=120)
    help: str = Field(default="", max_length=500)
    required: bool = False
    show_in_list: bool = False
    applies_to: list[str] | None = None


class FieldPatch(BaseModel):
    # A field's kind and key cannot change (stored values depend on them): refuse, don't ignore.
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, max_length=120)
    help: str | None = Field(default=None, max_length=500)
    section: str | None = Field(default=None, max_length=120)
    required: bool | None = None
    show_in_list: bool | None = None
    active: bool | None = None
    sort_order: int | None = None
    applies_to: list[str] | None = None


class FieldOrder(BaseModel):
    field_keys: list[str] = Field(max_length=500)


@fields_router.get("/health")
def fields_health() -> dict:
    return {"service": "profile-fields", "status": "ok"}


@fields_router.get("")
def list_fields(scope: str = Query(...), include_inactive: bool = Query(default=False),
                member_id: str | None = Depends(resolve_member)) -> dict:
    """The fields recorded on a matter, a document or a client (``scope``), in form order."""
    return {"items": _run(profile_fields.definitions, scope, include_inactive=include_inactive)}


@fields_router.post("/{scope}", status_code=201)
def post_field(scope: str, body: FieldCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(profile_fields.create_field, member_id, scope, body.model_dump())


@fields_router.patch("/{scope}/{field_key}")
def patch_field(scope: str, field_key: str, body: FieldPatch, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(profile_fields.update_field, member_id, scope, field_key, body.model_dump(exclude_unset=True))


@fields_router.delete("/{scope}/{field_key}", status_code=204)
def delete_field(scope: str, field_key: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(profile_fields.delete_field, member_id, scope, field_key)


@fields_router.put("/{scope}/order")
def put_field_order(scope: str, body: FieldOrder, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(profile_fields.reorder, member_id, scope, body.field_keys)}


# ── matter templates ─────────────────────────────────────────────────────────

class TemplateFolder(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    creation: str = "with_matter"
    purpose: str = "documents"
    fixed: bool = False
    # The class a document filed here starts with (email folders default to Email).
    default_class: str | None = Field(default=None, max_length=200)


class TemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    matter_types: list[str] = Field(default_factory=list, max_length=50)
    access_mode: str | None = None
    default_profile: dict[str, Any] | None = None
    folders: list[TemplateFolder] = Field(default_factory=list, max_length=300)


class TemplatePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    matter_types: list[str] | None = None
    access_mode: str | None = None
    default_profile: dict[str, Any] | None = None
    active: bool | None = None
    folders: list[TemplateFolder] | None = None


@templates_router.get("/health")
def templates_health() -> dict:
    return {"service": "matter-templates", "status": "ok"}


@templates_router.get("")
def list_templates(include_inactive: bool = Query(default=False), matter_type: str | None = Query(default=None),
                   member_id: str | None = Depends(resolve_member)) -> dict:
    """Templates in the order offered; ``suggested`` is the one to preselect for ``matter_type``."""
    def read(conn):
        return {"items": templates.list_templates(conn, include_inactive=include_inactive), "suggested": templates.suggest(conn, matter_type)}

    return _run(read)


@templates_router.post("", status_code=201)
def post_template(body: TemplateCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(templates.create_template, member_id, body.model_dump())


@templates_router.get("/{template_id}")
def get_template(template_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(templates.get_template, template_id)


@templates_router.patch("/{template_id}")
def patch_template(template_id: str, body: TemplatePatch, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(templates.update_template, member_id, template_id, body.model_dump(exclude_unset=True))


@templates_router.delete("/{template_id}", status_code=204)
def delete_template(template_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(templates.delete_template, member_id, template_id)

