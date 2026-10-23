"""Matter access management and access requests (plan §5).

Mounted at /api/access. Managers of a matter (lead, manage grant) and
risk & compliance (walls.manage) change who can see it; screens are
risk & compliance only. Every change is audited and recompiles the ACL.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app import access
from app.auth.deps import resolve_member
from app.db.connection import connect

router = APIRouter(tags=["access"])


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return fn(conn, *args, **kwargs)
        except access.AccessError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


class ModeUpdate(BaseModel):
    mode: Literal["open", "team", "restricted"]
    hide_existence: bool | None = None
    row_version: int | None = None


class GrantCreate(BaseModel):
    principal_type: Literal["member", "team"]
    principal_id: str = Field(min_length=1, max_length=64)
    level: Literal["read", "edit", "manage"] = "read"
    reason: str = Field(default="", max_length=500)
    expires_at: str | None = None


class ScreenCreate(BaseModel):
    member_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=3, max_length=500)


class RequestCreate(BaseModel):
    level: Literal["read", "edit"] = "read"
    reason: str = Field(min_length=3, max_length=1000)


class Decision(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=1000)


@router.get("/health")
def access_health() -> dict:
    return {"service": "access", "status": "ok"}


@router.get("/me")
def my_access(member_id: str | None = Depends(resolve_member)) -> dict:
    """The caller's firm roles and permission keys (drives which admin screens show)."""
    with connect() as conn:
        perms = access.member_permissions(conn, member_id)
        roles = access.member_roles(conn, member_id) if member_id else []
    return {"member_id": member_id, "roles": roles, "permissions": sorted(perms)}


@router.get("/catalog")
def permission_catalog(member_id: str | None = Depends(resolve_member)) -> dict:
    """What each firm permission allows, in plain words: everyone may read it (it explains their own access)."""
    from app.access import catalog

    with connect() as conn:
        roles = conn.execute("SELECT r.role_key, r.name, r.description, coalesce(array_agg(p.permission ORDER BY p.permission)"
                             " FILTER (WHERE p.permission IS NOT NULL), '{}') AS permissions FROM firm_roles r"
                             " LEFT JOIN role_permissions p USING (firm_id, role_key) GROUP BY r.firm_id, r.role_key ORDER BY r.name").fetchall()
    return {"permissions": catalog.catalog(), "roles": [dict(r) for r in roles]}


@router.get("/me/matters")
def my_matters(member_id: str | None = Depends(resolve_member)) -> dict:
    """The matters I am on, my level on each and why; how many are firm-wide; how many I am screened from."""
    return _run(access.my_matters, member_id)


@router.get("/matters/{matter_id}")
def get_matter_access(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(access.matter_access_summary, member_id, matter_id)


@router.get("/matters/{matter_id}/status")
def matter_status(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """What the caller may do with this matter; 404 when it is hidden from them."""
    return _run(access.access_status, member_id, matter_id)


@router.put("/matters/{matter_id}")
def put_matter_mode(matter_id: str, body: ModeUpdate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(access.set_matter_mode, member_id, matter_id, body.mode, body.hide_existence, body.row_version)


# ── beyond one grant (plan 21, S11b) ─────────────────────────────────────────

class ViewOnly(BaseModel):
    on: bool


class ResetDocuments(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    include_private: bool = False


class BulkChange(BaseModel):
    matter_ids: list[str] = Field(min_length=1, max_length=500)
    action: Literal["grant", "revoke", "screen", "unscreen"]
    principal_type: Literal["member", "team"] = "member"
    principal_id: str = Field(min_length=1, max_length=64)
    level: Literal["read", "edit", "manage"] = "read"
    reason: str = Field(min_length=3, max_length=500)
    expires_at: str | None = None


class Handover(BaseModel):
    from_member: str = Field(min_length=1, max_length=64)
    to_member: str = Field(min_length=1, max_length=64)
    matter_ids: list[str] | None = Field(default=None, max_length=2000)
    reason: str = Field(default="", max_length=500)
    keep_from: bool = False


@router.put("/matters/{matter_id}/view-only")
def put_view_only(matter_id: str, body: ViewOnly, member_id: str | None = Depends(resolve_member)) -> dict:
    """People who can only read this matter read its documents on screen and cannot download them."""
    from app.access import bulk

    return _run(bulk.set_view_only, member_id, matter_id, body.on)


@router.get("/matters/{matter_id}/document-access")
def get_document_access(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """The matter's documents that have their own access (private or restricted)."""
    from app.access import bulk

    return {"items": _run(bulk.documents_with_own_access, member_id, matter_id)}


@router.post("/matters/{matter_id}/document-access/reset")
def post_reset_documents(matter_id: str, body: ResetDocuments, member_id: str | None = Depends(resolve_member)) -> dict:
    """Put the matter's restricted documents back on the matter's own access."""
    from app.access import bulk

    return _run(bulk.reset_documents, member_id, matter_id, body.reason, body.include_private)


@router.post("/bulk")
def post_bulk(body: BulkChange, member_id: str | None = Depends(resolve_member)) -> dict:
    """The same grant or screen on many matters (Risk)."""
    from app.access import bulk

    return _run(bulk.bulk, member_id, body.matter_ids, body.action, principal_type=body.principal_type,
                principal_id=body.principal_id, level=body.level, reason=body.reason, expires_at=body.expires_at)


@router.post("/handover/plan")
def post_handover_plan(body: Handover, member_id: str | None = Depends(resolve_member)) -> dict:
    """What handing one person's matters to another would change. Changes nothing."""
    from fastapi.encoders import jsonable_encoder

    from app.access import bulk

    return {"items": jsonable_encoder(_run(bulk.handover_plan, member_id, body.from_member, body.to_member, body.matter_ids))}


@router.post("/handover")
def post_handover(body: Handover, member_id: str | None = Depends(resolve_member)) -> dict:
    """Give one person's place on their matters to another (someone leaves or moves team)."""
    from app.access import bulk

    return _run(bulk.handover, member_id, body.from_member, body.to_member, body.reason, body.matter_ids, body.keep_from)


@router.post("/matters/{matter_id}/grants", status_code=201)
def post_grant(matter_id: str, body: GrantCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(access.add_grant, member_id, matter_id, body.principal_type, body.principal_id,
                body.level, body.reason, body.expires_at)


@router.delete("/matters/{matter_id}/grants/{grant_id}", status_code=204)
def delete_grant(matter_id: str, grant_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(access.remove_grant, member_id, matter_id, grant_id)


@router.post("/matters/{matter_id}/screens", status_code=201)
def post_screen(matter_id: str, body: ScreenCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(access.add_screen, member_id, matter_id, body.member_id, body.reason)


@router.delete("/matters/{matter_id}/screens/{screened_id}", status_code=204)
def delete_screen(matter_id: str, screened_id: str, reason: str = Query(default="", max_length=500),
                  member_id: str | None = Depends(resolve_member)):
    """Lift a screen: 204 when it is lifted now; 202 with the request when the firm needs a second person to approve."""
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse, Response

    from app.access import walls

    out = _run(walls.lift, member_id, "matter", matter_id, screened_id, reason)
    return Response(status_code=204) if out["lifted"] else JSONResponse(status_code=202, content=jsonable_encoder(out))


# ── client walls, two-person removal, access report (plan 21, S11c) ──────────

class ClientScreen(BaseModel):
    member_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=3, max_length=500)


class RemovalDecision(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=500)


@router.get("/client-screens")
def get_all_client_screens(member_id: str | None = Depends(resolve_member)) -> dict:
    from fastapi.encoders import jsonable_encoder

    from app.access import walls

    return {"items": jsonable_encoder(_run(walls.all_client_screens, member_id))}


@router.get("/clients/{client_id}/screens")
def get_client_screens(client_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    from fastapi.encoders import jsonable_encoder

    from app.access import walls

    return {"items": jsonable_encoder(_run(walls.client_screens, member_id, client_id))}


@router.post("/clients/{client_id}/screens", status_code=201)
def post_client_screen(client_id: str, body: ClientScreen, member_id: str | None = Depends(resolve_member)) -> dict:
    """Screen a person from every matter of this client, including matters opened later."""
    from app.access import walls

    return _run(walls.add_client_screen, member_id, client_id, body.member_id, body.reason)


@router.delete("/clients/{client_id}/screens/{screened_id}", status_code=204)
def delete_client_screen(client_id: str, screened_id: str, reason: str = Query(default="", max_length=500),
                         member_id: str | None = Depends(resolve_member)):
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse, Response

    from app.access import walls

    out = _run(walls.lift, member_id, "client", client_id, screened_id, reason)
    return Response(status_code=204) if out["lifted"] else JSONResponse(status_code=202, content=jsonable_encoder(out))


@router.get("/screen-removals")
def get_screen_removals(status: Literal["pending", "approved", "refused"] = Query(default="pending"),
                        member_id: str | None = Depends(resolve_member)) -> dict:
    """Requests to lift a screen that wait for (or had) a second person."""
    from fastapi.encoders import jsonable_encoder

    from app.access import walls

    return {"items": jsonable_encoder(_run(walls.removals, member_id, status))}


@router.post("/screen-removals/{request_id}/decision")
def post_screen_removal_decision(request_id: str, body: RemovalDecision, member_id: str | None = Depends(resolve_member)) -> dict:
    from fastapi.encoders import jsonable_encoder

    from app.access import walls

    return jsonable_encoder(_run(walls.decide, member_id, request_id, body.approve, body.note))


@router.get("/matters/{matter_id}/report")
def get_access_report(matter_id: str, date_from: str | None = Query(default=None, alias="from"), date_to: str | None = Query(default=None, alias="to"),
                      format: Literal["json", "csv"] = Query(default="json"), member_id: str | None = Depends(resolve_member)):
    """Who touched this matter between two dates, and who was turned away."""
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import Response

    from app.access import walls

    data = _run(walls.report, member_id, matter_id, date_from, date_to)
    if format == "csv":
        return Response(content=walls.report_csv(data), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="access-report-{matter_id}.csv"'})
    return jsonable_encoder(data)


@router.post("/matters/{matter_id}/requests", status_code=201)
def post_request(matter_id: str, body: RequestCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(access.request_access, member_id, matter_id, body.level, body.reason)


@router.delete("/matters/{matter_id}/requests/mine")
def delete_my_request(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Withdraw your own pending request for this matter."""
    return _run(access.withdraw_request, member_id, matter_id)


@router.get("/requests")
def get_requests(
    scope: Literal["mine", "to_decide"] = Query(default="to_decide"),
    member_id: str | None = Depends(resolve_member),
) -> dict:
    return {"items": _run(access.list_requests, member_id, scope)}


@router.post("/requests/{request_id}/decision")
def post_decision(request_id: str, body: Decision, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(access.decide_request, member_id, request_id, body.approve, body.note)


# ── opposing-team walls (plan 23) ────────────────────────────────────────────

class WallScope(BaseModel):
    scope: Literal["client", "matter"]
    id: str = Field(min_length=1, max_length=64)


class OpposingWall(BaseModel):
    name: str = Field(default="", max_length=160)
    reason: str = Field(default="", max_length=500)
    label_a: str = Field(default="", max_length=80)
    label_b: str = Field(default="", max_length=80)
    side_a: list[WallScope] = Field(default_factory=list, max_length=200)
    side_b: list[WallScope] = Field(default_factory=list, max_length=200)
    keep: dict[str, Literal["a", "b"]] = Field(default_factory=dict)


class WallSideAdd(WallScope):
    side: Literal["a", "b"]
    keep: dict[str, Literal["a", "b"]] = Field(default_factory=dict)


class WallPerson(BaseModel):
    member_id: str = Field(min_length=1, max_length=64)
    side: Literal["a", "b"]
    reason: str = Field(min_length=3, max_length=500)


class WallEnd(BaseModel):
    reason: str = Field(default="", max_length=500)
    approve: bool = True


@router.get("/opposing-walls")
def get_opposing_walls(include_ended: bool = Query(default=False), member_id: str | None = Depends(resolve_member)) -> dict:
    """Standing walls between two sides: who and what is on each."""
    from fastapi.encoders import jsonable_encoder

    from app.access import opposing

    return {"items": jsonable_encoder(_run(opposing.listing, member_id, include_ended))}


@router.post("/opposing-walls/preview")
def post_opposing_wall_preview(body: OpposingWall, member_id: str | None = Depends(resolve_member)) -> dict:
    """Who would be on each side, and who has worked on both. Changes nothing."""
    from fastapi.encoders import jsonable_encoder

    from app.access import opposing

    return jsonable_encoder(_run(opposing.preview, member_id, body.model_dump()))


@router.post("/opposing-walls", status_code=201)
def post_opposing_wall(body: OpposingWall, member_id: str | None = Depends(resolve_member)) -> dict:
    from fastapi.encoders import jsonable_encoder

    from app.access import opposing

    return jsonable_encoder(_run(opposing.create, member_id, body.model_dump()))


@router.post("/opposing-walls/{wall_id}/sides")
def post_opposing_wall_side(wall_id: str, body: WallSideAdd, member_id: str | None = Depends(resolve_member)) -> dict:
    """Put another client or matter on one side of a wall."""
    from fastapi.encoders import jsonable_encoder

    from app.access import opposing

    return jsonable_encoder(_run(opposing.add_scope, member_id, wall_id, body.side, body.scope, body.id, body.keep))


@router.post("/opposing-walls/{wall_id}/people")
def post_opposing_wall_person(wall_id: str, body: WallPerson, member_id: str | None = Depends(resolve_member)) -> dict:
    """Place a person on one side by name."""
    from fastapi.encoders import jsonable_encoder

    from app.access import opposing

    return jsonable_encoder(_run(opposing.place_person, member_id, wall_id, body.member_id, body.side, body.reason))


@router.post("/opposing-walls/{wall_id}/end")
def post_opposing_wall_end(wall_id: str, body: WallEnd, member_id: str | None = Depends(resolve_member)):
    """End a wall. With the two-person rule the first call asks and a second person's call ends it (202 until then)."""
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse

    from app.access import opposing

    out = jsonable_encoder(_run(opposing.end, member_id, wall_id, body.reason, body.approve))
    return out if out["ended"] else JSONResponse(status_code=202, content=out)
