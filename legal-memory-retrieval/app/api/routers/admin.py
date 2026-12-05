"""Firm administration (plan §5): users and roles, teams, walls overview.

Mounted at /api/admin. Each endpoint checks a permission key; admin roles do
not grant access to matter content.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import step_up
from app import access
from app.auth.deps import resolve_member
from app.db.connection import connect

router = APIRouter(tags=["admin"])


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return fn(conn, *args, **kwargs)
        except access.AccessError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


class RolesUpdate(BaseModel):
    roles: list[str]


class TeamCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    kind: Literal["practice", "office", "matter", "custom"] = "custom"
    description: str = Field(default="", max_length=500)
    external_group_id: str | None = None


class TeamUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)


class TeamMemberUpdate(BaseModel):
    team_role: Literal["member", "lead"] = "member"


@router.get("/health")
def admin_health() -> dict:
    return {"service": "admin", "status": "ok"}


@router.get("/roles")
def roles(member_id: str | None = Depends(resolve_member)) -> dict:
    with connect() as conn:
        rows = access._rows(
            conn,
            """
            SELECT r.role_key, r.name, r.description, r.is_system,
                   coalesce(array_agg(p.permission ORDER BY p.permission) FILTER (WHERE p.permission IS NOT NULL), '{}') AS permissions,
                   (SELECT count(*) FROM member_roles mr WHERE mr.firm_id = r.firm_id AND mr.role_key = r.role_key) AS member_count
            FROM firm_roles r LEFT JOIN role_permissions p USING (firm_id, role_key)
            GROUP BY r.firm_id, r.role_key ORDER BY r.role_key
            """,
        )
    return {"items": rows}


class RolePermissions(BaseModel):
    permissions: list[str] = Field(max_length=100)


class RoleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    description: str = Field(default="", max_length=300)


@router.get("/permissions")
def permission_catalog(member_id: str | None = Depends(resolve_member)) -> dict:
    """Every permission a role can carry, grouped and described for the roles screen."""
    from app.access import catalog

    return {"items": catalog.catalog()}


@router.put("/roles/{role_key}/permissions", dependencies=[Depends(step_up.required)])
def put_role_permissions(role_key: str, body: RolePermissions, member_id: str | None = Depends(resolve_member)) -> dict:
    from app.access import catalog

    return _run(catalog.set_role_permissions, member_id, role_key, body.permissions)


@router.post("/roles", status_code=201, dependencies=[Depends(step_up.required)])
def post_role(body: RoleCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    from app.access import catalog

    return _run(catalog.create_role, member_id, body.name, body.description)


@router.delete("/roles/{role_key}", status_code=204, dependencies=[Depends(step_up.required)])
def delete_role(role_key: str, member_id: str | None = Depends(resolve_member)) -> None:
    from app.access import catalog

    _run(catalog.delete_role, member_id, role_key)


@router.get("/users")
def users(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(access.list_users, member_id)}


@router.put("/users/{target}/roles", dependencies=[Depends(step_up.required)])
def put_user_roles(target: str, body: RolesUpdate, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"member_id": target, "roles": _run(access.set_member_roles, member_id, target, body.roles)}


@router.get("/teams")
def teams(member_id: str | None = Depends(resolve_member)) -> dict:
    with connect() as conn:
        return {"items": access.list_teams(conn)}


@router.post("/teams", status_code=201)
def post_team(body: TeamCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(access.create_team, member_id, access.TeamInput(**body.model_dump()))


@router.patch("/teams/{team_id}")
def patch_team(team_id: str, body: TeamUpdate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(access.update_team, member_id, team_id, body.name, body.description)


@router.delete("/teams/{team_id}", status_code=204)
def delete_team(team_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(access.delete_team, member_id, team_id)


@router.put("/teams/{team_id}/members/{target}", status_code=204)
def put_team_member(team_id: str, target: str, body: TeamMemberUpdate | None = None,
                    member_id: str | None = Depends(resolve_member)) -> None:
    _run(access.set_team_member, member_id, team_id, target, True, (body or TeamMemberUpdate()).team_role)


@router.delete("/teams/{team_id}/members/{target}", status_code=204)
def delete_team_member(team_id: str, target: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(access.set_team_member, member_id, team_id, target, False)


@router.get("/walls")
def walls(member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(access.walls_overview, member_id)}


# ── Sign-in: the firm's own single sign-on provider (plan 25 S4) ─────────────

class IdpSave(BaseModel):
    issuer: str = Field(min_length=8, max_length=300)
    client_id: str = Field(min_length=1, max_length=300)
    client_secret: str | None = Field(default=None, max_length=1000)
    scopes: str = Field(default="openid email profile", max_length=300)


@router.get("/sign-in/provider")
def get_sign_in_provider(member_id: str | None = Depends(resolve_member)) -> dict:
    from app.auth import oidc

    return {"provider": _run(oidc.get_firm_idp, member_id), "redirect_uri": oidc.redirect_uri()}


@router.put("/sign-in/provider", dependencies=[Depends(step_up.required)])
def put_sign_in_provider(body: IdpSave, member_id: str | None = Depends(resolve_member)) -> dict:
    from app.auth import oidc

    return {"provider": _run(oidc.save_firm_idp, member_id, issuer=body.issuer, client_id=body.client_id,
                             client_secret=body.client_secret, scopes=body.scopes)}


@router.delete("/sign-in/provider", status_code=204, dependencies=[Depends(step_up.required)])
def delete_sign_in_provider(member_id: str | None = Depends(resolve_member)) -> None:
    from app.auth import oidc

    _run(oidc.remove_firm_idp, member_id)


class TeamRoles(BaseModel):
    roles: list[str] = Field(default_factory=list, max_length=20)


@router.put("/teams/{team_id}/roles", dependencies=[Depends(step_up.required)])
def put_team_roles(team_id: str, body: TeamRoles, member_id: str | None = Depends(resolve_member)) -> dict:
    """Which firm roles membership of this team gives (directory groups arrive as teams)."""
    from app.access import team_roles

    with connect() as conn:
        try:
            return team_roles.set_team_roles(conn, member_id, team_id, body.roles)
        except access.AccessError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


# ── The organization (plan 26) ───────────────────────────────────────────────

class OrganizationProfile(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    descriptor: str | None = Field(default=None, max_length=200)
    office: str | None = Field(default=None, max_length=120)


@router.get("/organization")
def get_organization(member_id: str | None = Depends(resolve_member)) -> dict:
    from app import organization

    return _run(organization.get, member_id)


@router.put("/organization")
def put_organization(body: OrganizationProfile, member_id: str | None = Depends(resolve_member)) -> dict:
    from app import organization

    return _run(organization.update_profile, member_id, name=body.name, descriptor=body.descriptor, office=body.office)


@router.get("/users/{target}/sign-in")
def get_person_sign_in(target: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """How one person signs in (password, authenticator, single sign-on, sessions, keys): state, never a secret."""
    from app import organization

    return _run(organization.person_sign_in, member_id, target)
