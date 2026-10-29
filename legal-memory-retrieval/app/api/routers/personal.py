"""A person's own lists: recently opened, favourites, saved searches (plan 21, S10). Mounted at /api/me.

Related documents live with the document: /api/documents/{id}/related (see documents_router).
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import Request, APIRouter, Depends, HTTPException, Query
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


@router.get("/usage")
def get_my_usage(member_id: str | None = Depends(resolve_member)) -> dict:
    """Today's use against the person's daily limits, and the date their access ends (plan 36)."""
    from app import usage

    with connect() as conn:
        return jsonable_encoder(usage.summary(conn, member_id)) if member_id else {"kinds": []}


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


# ── following, news, waiting on you (plan 21, S14) ──

def _feed(fn, *args, **kwargs):
    from app import feed

    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except feed.FeedError as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail}) from exc


@router.get("/feed")
def get_feed(limit: int = Query(default=60, ge=1, le=200), member_id: str | None = Depends(resolve_member)) -> dict:
    """What others did on what the caller follows, and what is waiting on the caller."""
    from app import feed

    return {"service": SERVICE, "news": _feed(feed.news, member_id, limit), "waiting": _feed(feed.waiting, member_id)}


@router.get("/feed/summary")
def get_feed_summary(member_id: str | None = Depends(resolve_member)) -> dict:
    """How much is new and how much is waiting (for the mark in the navigation)."""
    from app import feed

    return _feed(feed.summary, member_id)


@router.post("/feed/seen")
def post_feed_seen(member_id: str | None = Depends(resolve_member)) -> dict:
    from app import feed

    return _feed(feed.mark_seen, member_id)


@router.get("/follows")
def get_follows(member_id: str | None = Depends(resolve_member)) -> dict:
    from app import feed

    return {"service": SERVICE, **_feed(feed.following, member_id)}


@router.put("/follows/{object_type}/{object_id}")
def put_follow(object_type: str, object_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    from app import feed

    return _feed(feed.follow, member_id, object_type, object_id, True)


@router.delete("/follows/{object_type}/{object_id}")
def delete_follow(object_type: str, object_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    from app import feed

    return _feed(feed.follow, member_id, object_type, object_id, False)



# ── API keys a person makes for themselves (plan 25) ─────────────────────────
# The same keys as /api/keys (app.auth.keys), in the shape the earlier add-in work used: one scope, a number of
# days, and the key itself under "key". Kept so callers of that shape keep working.

class OwnKeyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=120)
    scope: Literal["mcp", "read"] = "mcp"
    days: int = Field(default=30, ge=1, le=90)


def _keys(fn, *args, **kwargs):
    from app import access
    from app.auth import keys

    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except (keys.KeyError_, access.AccessError) as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail}) from exc


def _signed_in(member_id: str | None) -> str:
    if not member_id:
        raise HTTPException(status_code=401, detail={"message": "Sign in to manage your keys"})
    return member_id


def _shape(k: dict) -> dict:
    scope = (k.get("scopes") or ["full"])[0]
    live = not k.get("revoked_at") and not k.get("expired")
    return {"key_id": k["key_id"], "label": k["label"], "scope": scope, "created_at": k.get("created_at"),
            "expires_at": k.get("expires_at"), "revoked_at": k.get("revoked_at"), "last_used_at": k.get("last_used_at"), "live": live}


@router.get("/keys")
def get_own_keys(member_id: str | None = Depends(resolve_member)) -> dict:
    """Your keys: what each is for, what it may do, until when, and when it was last used. Never the key itself."""
    from app.auth import keys

    rows = _keys(keys.list_keys, _signed_in(member_id), include_revoked=True)
    return {"service": SERVICE, "items": [_shape(k) for k in rows]}


@router.post("/keys", status_code=201)
def post_own_key(body: OwnKeyBody, request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    """A read or MCP key for your own AI client. The key is shown in this answer and never again."""
    from app.api.routers.keys import signed_in_in_person
    from app.auth import keys

    signed_in_in_person(request)
    made = _keys(keys.issue_own, _signed_in(member_id), label=body.label, scopes=[body.scope], expires_in_days=body.days)
    return {"key_id": made["key_id"], "key": made["secret"], "scope": body.scope, "label": made["label"],
            "expires_at": made["expires_at"]}


@router.delete("/keys/{key_id}", status_code=204)
def delete_own_key(key_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    from app.auth import keys

    holder = _signed_in(member_id)
    mine = {k["key_id"] for k in _keys(keys.list_keys, holder, include_revoked=False)}
    if key_id not in mine:
        raise HTTPException(status_code=404, detail={"message": "No such live key"})
    _keys(keys.revoke, holder, key_id)
