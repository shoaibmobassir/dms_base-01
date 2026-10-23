"""The context API: what an AI agent may use, why it is relevant, whether it is permitted, and where it came from
(plan 32, phase 5). Mounted at /api/context; off with FEATURE_CONTEXT_API=false.

An agent signs in with a key that carries the ``context`` scope. The key acts as the person who made it and never
as more, so matter teams, document privacy and ethical walls apply unchanged. A document the person cannot open is
answered exactly like one that does not exist (404), and nothing returned says how many were left out.
Every call is in the audit trail with the key that made it.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.audit import events as audit
from app.auth.deps import resolve_member
from app.context import tools
from app.db.connection import connect

router = APIRouter(tags=["context"])
SERVICE = "context"


class SearchBody(BaseModel):
    query: str = Field(min_length=1, max_length=500, description="What to find, in plain words. Dates, types, clients and people are understood.")
    limit: int = Field(default=8, ge=1, le=25, description="How many items.")
    per_doc: int = Field(default=3, ge=1, le=6, description="Evidence passages per item.")
    matter: str | None = Field(default=None, max_length=80, description="Only this matter: its number or id.")
    natural: bool = Field(default=True, description="Read the query as plain language. False: only typed operators are filters.")


def _key(request: Request) -> str | None:
    return getattr(request.state, "key_id", None)


def _run(fn, *args, **kwargs):
    try:
        with connect() as conn:
            return fn(conn, *args, **kwargs)
    except tools.ContextError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.get("/health")
def context_health() -> dict:
    return {"service": SERVICE, "status": "ok"}


@router.get("/sources")
def get_sources() -> dict:
    """The kinds of source context can come from (uploaded files today; email, iManage, NetDocuments planned)."""
    return {"service": SERVICE, **tools.sources()}


@router.post("/search")
def post_search(body: SearchBody, request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    found = _run(tools.search, member_id, body.model_dump())
    audit.record("context.search", member_id=member_id,
                 detail={"query": body.query[:500], "filters": [f"{c['operator']}:{c['value']}" for c in found["filters"]],
                         "results": len(found["items"]), "item_ids": [i["item_id"] for i in found["items"]], "key_id": _key(request)})
    return {"service": SERVICE, **found}


@router.get("/items/{item}")
def get_item(item: str, request: Request, text: bool = Query(default=False, description="Include a part of the text"),
             offset: int = Query(default=0, ge=0), member_id: str | None = Depends(resolve_member)) -> dict:
    try:
        card = _run(tools.get_item, member_id, item, text=text, offset=offset)
    except HTTPException as exc:
        if text:
            audit.record("context.fetch", member_id=member_id, outcome="denied", object_type="document", object_id=item.upper(),
                         detail={"reason": str(exc.detail)[:300], "key_id": _key(request)})
        raise
    if text:
        audit.record("context.fetch", member_id=member_id, object_type="document", object_id=card["item_id"],
                     matter_id=audit.matter_of_document(card["item_id"]),
                     detail={"offset": offset, "characters": card["text"]["characters"], "key_id": _key(request)})
    return {"service": SERVICE, **card}


@router.get("/items/{item}/why")
def get_why(item: str, request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    found = _run(tools.explain, member_id, item)
    audit.record("context.explain", member_id=member_id, object_type="document", object_id=found["item_id"], detail={"key_id": _key(request)})
    return {"service": SERVICE, **found}


@router.get("/matters")
def get_matters(request: Request, q: str = Query(default="", max_length=200), status: str | None = Query(default=None, max_length=40),
                limit: int = Query(default=20, ge=1, le=50), member_id: str | None = Depends(resolve_member)) -> dict:
    return {"service": SERVICE, **_run(tools.list_matters, member_id, {"query": q, "status": status, "limit": limit})}


@router.get("/matters/{matter}/summary")
def get_matter_summary(matter: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"service": SERVICE, **_run(tools.matter_summary, member_id, matter)}
