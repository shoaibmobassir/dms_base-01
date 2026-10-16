"""SCIM 2.0 for the firm's directory (plan 25 S5). Mounted at /scim/v2.

The directory sends a Precentis key with the ``scim`` scope as ``Authorization: Bearer <key>``. Answers and errors
are ``application/scim+json`` in the shapes RFC 7644 gives.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, Response

from app import access
from app import scim
from app.auth.deps import resolve_member
from app.db.connection import connect

router = APIRouter(tags=["scim"])
MEDIA = "application/scim+json"


def _answer(body: Any, status: int = 200) -> Response:
    if body is None:
        return Response(status_code=204)
    return JSONResponse(body, status_code=status, media_type=MEDIA)


def _run(fn, *args, status: int = 200, **kwargs) -> Response:
    with connect() as conn:
        try:
            return _answer(fn(conn, *args, **kwargs), status)
        except scim.ScimError as exc:
            return JSONResponse(exc.body(), status_code=exc.status, media_type=MEDIA)
        except access.AccessError as exc:
            return JSONResponse(scim.ScimError(exc.status, exc.detail).body(), status_code=exc.status, media_type=MEDIA)


async def _body(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001
        data = None
    return data if isinstance(data, dict) else {}


@router.get("/ServiceProviderConfig")
def get_config(member_id: str | None = Depends(resolve_member)) -> Response:
    return _answer(scim.service_provider_config())


@router.get("/ResourceTypes")
def get_resource_types(member_id: str | None = Depends(resolve_member)) -> Response:
    return _answer(scim.resource_types())


@router.get("/Users")
def get_users(filter: str | None = Query(default=None, max_length=500), startIndex: int | None = Query(default=None, ge=1),
              count: int | None = Query(default=None, ge=0), member_id: str | None = Depends(resolve_member)) -> Response:
    return _run(scim.list_users, member_id, filter_=filter, start_index=startIndex, count=count)


@router.post("/Users")
async def post_user(request: Request, member_id: str | None = Depends(resolve_member)) -> Response:
    return _run(scim.create_user, member_id, await _body(request), status=201)


@router.get("/Users/{user_id}")
def get_user(user_id: str, member_id: str | None = Depends(resolve_member)) -> Response:
    return _run(scim.get_user, member_id, user_id)


@router.put("/Users/{user_id}")
async def put_user(user_id: str, request: Request, member_id: str | None = Depends(resolve_member)) -> Response:
    return _run(scim.replace_user, member_id, user_id, await _body(request))


@router.patch("/Users/{user_id}")
async def patch_user(user_id: str, request: Request, member_id: str | None = Depends(resolve_member)) -> Response:
    return _run(scim.patch_user, member_id, user_id, await _body(request))


@router.delete("/Users/{user_id}")
def delete_user(user_id: str, member_id: str | None = Depends(resolve_member)) -> Response:
    return _run(scim.delete_user, member_id, user_id)


@router.get("/Groups")
def get_groups(filter: str | None = Query(default=None, max_length=500), startIndex: int | None = Query(default=None, ge=1),
               count: int | None = Query(default=None, ge=0), excludedAttributes: str | None = Query(default=None, max_length=200),
               member_id: str | None = Depends(resolve_member)) -> Response:
    return _run(scim.list_groups, member_id, filter_=filter, start_index=startIndex, count=count, excluded=excludedAttributes)


@router.post("/Groups")
async def post_group(request: Request, member_id: str | None = Depends(resolve_member)) -> Response:
    return _run(scim.create_group, member_id, await _body(request), status=201)


@router.get("/Groups/{group_id}")
def get_group(group_id: str, member_id: str | None = Depends(resolve_member)) -> Response:
    return _run(scim.get_group, member_id, group_id)


@router.put("/Groups/{group_id}")
async def put_group(group_id: str, request: Request, member_id: str | None = Depends(resolve_member)) -> Response:
    return _run(scim.replace_group, member_id, group_id, await _body(request))


@router.patch("/Groups/{group_id}")
async def patch_group(group_id: str, request: Request, member_id: str | None = Depends(resolve_member)) -> Response:
    return _run(scim.patch_group, member_id, group_id, await _body(request))


@router.delete("/Groups/{group_id}")
def delete_group(group_id: str, member_id: str | None = Depends(resolve_member)) -> Response:
    return _run(scim.delete_group, member_id, group_id)
