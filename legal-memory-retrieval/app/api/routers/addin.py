"""What the Outlook and Word add-ins call (plan 25, part C). Mounted at /api/addin.

An add-in signs in with a one-time ticket (``app.auth.handoff``) and its session reaches these routes only, so each
one here is shaped for the add-in and runs through the same rules as the web app: the same matter access, the same
upload path, the same audit trail.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.auth.deps import resolve_member
from app.db.connection import connect

router = APIRouter(tags=["addin"])
SERVICE = "addin"


@router.get("/health")
def addin_health() -> dict:
    return {"service": SERVICE, "status": "ok"}


@router.get("/me")
def addin_me(member_id: str | None = Depends(resolve_member)) -> dict:
    """Who the add-in is signed in as."""
    if not member_id:
        raise HTTPException(status_code=401, detail="Sign in from the add-in first")
    with connect() as conn:
        row = conn.execute("SELECT member_id, name, email, role, office FROM members WHERE member_id = %s", (member_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="Unknown person")
    return dict(row)
