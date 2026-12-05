"""``/api/tool-servers``: external tool servers a firm administrator connects (plan 38, R7.2).

Administration (add, change, remove, discover, switch tools) needs ``integrations.manage``; adding or changing one
asks for a recent confirmation. ``POST /{id}/tools/{name}/call`` runs a tool for the signed-in person: read tools
run, a tool that may change something returns ``needs_approval`` until the person approves that exact call.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from app import access
from app.auth import step_up
from app.auth.deps import resolve_member
from app.connectors import service as svc
from app.db.connection import connect

router = APIRouter(tags=["connectors"])


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except (svc.ConnectorsError, access.AccessError) as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


class ConnectorIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    url: str = Field(min_length=8, max_length=500)
    token: str | None = Field(default=None, max_length=4000)


class ConnectorPatch(BaseModel):
    enabled: bool | None = None
    token: str | None = Field(default=None, max_length=4000)
    clear_token: bool = False


class ToolSwitch(BaseModel):
    enabled: bool


class CallIn(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)
    approve_call_id: str | None = Field(default=None, max_length=40)
    matter_id: str | None = Field(default=None, max_length=60)


@router.get("/health")
def health() -> dict:
    return {"service": "tool-servers", "status": "ok"}


@router.get("")
def list_connectors(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(svc.connectors, member_id)}


@router.post("", status_code=201, dependencies=[Depends(step_up.required)])
def add_connector(body: ConnectorIn, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.create, member_id, name=body.name, url=body.url, token=body.token)


@router.patch("/{connector_id}", dependencies=[Depends(step_up.required)])
def change_connector(connector_id: str, body: ConnectorPatch, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.update, member_id, connector_id, enabled=body.enabled, token=body.token, clear_token=body.clear_token)


@router.delete("/{connector_id}", status_code=204)
def remove_connector(connector_id: str, member_id: str | None = Depends(resolve_member)) -> Response:
    _run(svc.delete, member_id, connector_id)
    return Response(status_code=204)


@router.post("/{connector_id}/discover")
def discover(connector_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.discover, member_id, connector_id)


@router.put("/{connector_id}/tools/{tool}")
def switch_tool(connector_id: str, tool: str, body: ToolSwitch, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.set_tool, member_id, connector_id, tool, body.enabled)


@router.post("/{connector_id}/tools/{tool}/call")
def call_tool(connector_id: str, tool: str, body: CallIn, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(svc.call, member_id, connector_id, tool, body.arguments, approve_call_id=body.approve_call_id, matter_id=body.matter_id)


@router.get("/available")
def available(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(lambda conn: svc.available(conn))}


@router.get("/calls")
def calls(limit: int = Query(default=200, ge=1, le=1000), member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(svc.calls, member_id, limit)}
