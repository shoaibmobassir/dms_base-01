"""Write layer routes (plan 17, P2). Services live in ``app/firm``; reads stay in their routers.

Mounted beside the read routers: /api/matters, /api/clients, /api/conflicts, /api/people,
/api/events, /api/home.
"""
from __future__ import annotations

import asyncio
import json
from datetime import date
from typing import Any, Literal

from fastapi import Body, APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from app.auth.deps import resolve_member
from app.db.connection import connect
from app.firm import FirmError, clients as client_svc, feed, imports as import_svc, matters as matter_svc, people as people_svc
from app.firm import templates as template_svc

matters_router = APIRouter(tags=["matters (write)"])
clients_router = APIRouter(tags=["clients (write)"])
conflicts_router = APIRouter(tags=["conflicts"])
people_router = APIRouter(tags=["people (write)"])
events_router = APIRouter(tags=["events"])
home_router = APIRouter(tags=["home"])
imports_router = APIRouter(tags=["imports"])


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except FirmError as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail=jsonable_encoder({"message": exc.detail, **exc.extra})) from exc


# ── matters ──────────────────────────────────────────────────────────────────

class TeamEntry(BaseModel):
    member_id: str
    role: str = "Associate"


class MatterCreate(BaseModel):
    title: str = Field(max_length=500)
    client_id: str
    practice_area: str = Field(max_length=200)
    matter_type: str | None = None
    matter_code: str | None = Field(default=None, max_length=40)
    opposing_party: str | None = None
    jurisdiction: str | None = None
    court: str | None = None
    office: str | None = None
    opened_date: date | None = None
    claim_amount: float | None = None
    legal_issues: list[str] = Field(default_factory=list, max_length=50)
    facts: list[str] = Field(default_factory=list, max_length=50)
    # Left out: the template's default, else the firm's setting (team unless the firm changed it).
    access_mode: Literal["open", "team", "restricted"] | None = None
    lead_member_id: str | None = None
    # The folder tree and starting values to use; optional_folders names the template's optional folders to add now.
    template_id: str | None = None
    optional_folders: list[str] = Field(default_factory=list, max_length=300)
    # A cleared conflict check opens the matter at once; without one it starts Pending (firm setting).
    conflict_check_id: str | None = None
    # Profile fields (case number, bench, opposing counsel, the firm's own fields…): {field_key: value}.
    profile: dict[str, Any] | None = None
    team: list[TeamEntry] = Field(default_factory=list, max_length=50)


class MatterPatch(BaseModel):
    changes: dict[str, Any]
    row_version: int | None = None


class StaffBody(BaseModel):
    role: str = "Associate"
    started_at: date | None = None
    ended_at: date | None = None
    # What this person may do on the matter (plan 29 W4); the lead always manages. Omitted: unchanged (edit when new).
    access: Literal["read", "edit", "manage"] | None = None


class EventBody(BaseModel):
    occurred_on: date | None = None
    title: str | None = Field(default=None, max_length=500)
    detail: str | None = Field(default=None, max_length=5000)
    kind: str | None = None
    source_document_id: str | None = None
    row_version: int | None = None


class ArgumentBody(BaseModel):
    issue: str | None = Field(default=None, max_length=500)
    position: str | None = Field(default=None, max_length=100)
    argument: str | None = Field(default=None, max_length=20000)
    outcome: str | None = Field(default=None, max_length=2000)
    supporting_documents: list[str] | None = Field(default=None, max_length=50)
    row_version: int | None = None


class LinkBody(BaseModel):
    related_matter_id: str
    relation: str = "related"
    note: str = Field(default="", max_length=1000)


def _set(body: BaseModel) -> dict:
    return {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "row_version"}


@matters_router.post("", status_code=201)
def create_matter(body: MatterCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    data = body.model_dump()
    data["team"] = [t.model_dump() for t in body.team]
    if data.get("opened_date"):
        data["opened_date"] = data["opened_date"].isoformat()
    return _run(matter_svc.create_matter, member_id, data)


@matters_router.patch("/{matter_id}")
def update_matter(matter_id: str, body: MatterPatch, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(matter_svc.update_matter, member_id, matter_id, body.changes, body.row_version)


class CloseBody(BaseModel):
    outcome: str = Field(min_length=1, max_length=2000)
    closed_date: date | None = None
    resolve_deadlines: bool = False
    row_version: int | None = None


class ReopenBody(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


@matters_router.get("/{matter_id}/close-check")
def get_close_check(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return jsonable_encoder(_run(matter_svc.close_check, member_id, matter_id))


@matters_router.post("/{matter_id}/close")
def post_close(matter_id: str, body: CloseBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return jsonable_encoder(_run(matter_svc.close_matter, member_id, matter_id, body.outcome,
                                 body.closed_date.isoformat() if body.closed_date else None, body.resolve_deadlines, body.row_version))


@matters_router.post("/{matter_id}/reopen")
def post_reopen(matter_id: str, body: ReopenBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return jsonable_encoder(_run(matter_svc.reopen_matter, member_id, matter_id, body.reason))


class TemplateApply(BaseModel):
    template_id: str | None = None  # left out: re-apply the matter's own template
    optional_folders: list[str] = Field(default_factory=list, max_length=300)


@matters_router.get("/{matter_id}/template")
def get_matter_template(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """The matter's template, folders added to the template since, and optional folders not added yet."""
    def read(conn):
        from app.firm import require_level

        require_level(conn, member_id, matter_id, "read")
        return template_svc.for_matter(conn, matter_id)

    return jsonable_encoder(_run(matter_svc.guard(read)))


@matters_router.post("/{matter_id}/template")
def post_matter_template(matter_id: str, body: TemplateApply, member_id: str | None = Depends(resolve_member)) -> dict:
    """Apply or re-apply a template: adds the folders the matter is missing, never removes any."""
    return jsonable_encoder(_run(template_svc.apply_to_matter, member_id, matter_id, body.template_id, body.optional_folders))


class ConflictBody(BaseModel):
    check_id: str = Field(min_length=1, max_length=64)


@matters_router.post("/{matter_id}/conflict-check")
def post_conflict_check(matter_id: str, body: ConflictBody, member_id: str | None = Depends(resolve_member)) -> dict:
    """Attach the conflict check that covers this matter's parties."""
    return jsonable_encoder(_run(matter_svc.record_conflict_check, member_id, matter_id, body.check_id))


@matters_router.post("/{matter_id}/open")
def post_open(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Open a pending matter (needs a cleared conflict check when the firm requires one)."""
    return jsonable_encoder(_run(matter_svc.open_matter, member_id, matter_id))


class DeleteBody(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


def _delete_check(conn, actor: str | None, matter_id: str) -> dict:
    able = matter_svc.abilities(conn, actor, matter_id)
    if able["level"] == "none" and not able["delete"]:
        raise FirmError(404, "Matter not found or access denied")
    return {"allowed": able["delete"], "holds": matter_svc.delete_blockers(conn, matter_id)}


@matters_router.get("/{matter_id}/delete-check")
def get_delete_check(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Whether this person may delete the matter, and what it holds that prevents it."""
    return _run(_delete_check, member_id, matter_id)


@matters_router.delete("/{matter_id}")
def delete_matter(matter_id: str, body: DeleteBody, member_id: str | None = Depends(resolve_member)) -> dict:
    """Remove a matter created by mistake (never one that holds documents). The reason is audited."""
    return _run(matter_svc.delete_matter, member_id, matter_id, body.reason)


@matters_router.post("/{matter_id}/archive")
def post_archive(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return jsonable_encoder(_run(matter_svc.archive_matter, member_id, matter_id))


@matters_router.post("/{matter_id}/unarchive")
def post_unarchive(matter_id: str, body: ReopenBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return jsonable_encoder(_run(matter_svc.unarchive_matter, member_id, matter_id, body.reason))


@matters_router.get("/{matter_id}/team")
def get_team(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    def fn(conn):
        matter_svc.require_level(conn, member_id, matter_id, "read")
        return {"matter_id": matter_id, "team": matter_svc.team(conn, matter_id)}
    return _run(matter_svc.guard(fn))


@matters_router.put("/{matter_id}/team/{person_id}")
def put_staff(matter_id: str, person_id: str, body: StaffBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(matter_svc.set_staff, member_id, matter_id, person_id, body.role,
                body.started_at.isoformat() if body.started_at else None, body.ended_at.isoformat() if body.ended_at else None,
                body.access)


@matters_router.delete("/{matter_id}/team/{person_id}")
def delete_staff(matter_id: str, person_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(matter_svc.remove_staff, member_id, matter_id, person_id)


@matters_router.post("/{matter_id}/events", status_code=201)
def post_event(matter_id: str, body: EventBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(matter_svc.add_event, member_id, matter_id, _set(body))


@matters_router.patch("/{matter_id}/events/{event_id}")
def patch_event(matter_id: str, event_id: str, body: EventBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(matter_svc.update_event, member_id, matter_id, event_id, _set(body), body.row_version)


@matters_router.delete("/{matter_id}/events/{event_id}", status_code=204)
def delete_event(matter_id: str, event_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(matter_svc.delete_event, member_id, matter_id, event_id)


@matters_router.post("/{matter_id}/arguments", status_code=201)
def post_argument(matter_id: str, body: ArgumentBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(matter_svc.add_argument, member_id, matter_id, _set(body))


@matters_router.patch("/{matter_id}/arguments/{argument_id}")
def patch_argument(matter_id: str, argument_id: str, body: ArgumentBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(matter_svc.update_argument, member_id, matter_id, argument_id, _set(body), body.row_version)


@matters_router.delete("/{matter_id}/arguments/{argument_id}", status_code=204)
def delete_argument(matter_id: str, argument_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(matter_svc.delete_argument, member_id, matter_id, argument_id)


class MatterNoteBody(BaseModel):
    text: str | None = Field(default=None, max_length=5000)
    pinned: bool | None = None


@matters_router.get("/{matter_id}/notes")
def get_matter_notes(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(matter_svc.guard(matter_svc.notes), member_id, matter_id)}


@matters_router.post("/{matter_id}/notes", status_code=201)
def post_matter_note(matter_id: str, body: MatterNoteBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(matter_svc.add_note, member_id, matter_id, body.text or "", bool(body.pinned))


@matters_router.patch("/{matter_id}/notes/{note_id}")
def patch_matter_note(matter_id: str, note_id: str, body: MatterNoteBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(matter_svc.update_note, member_id, matter_id, note_id, body.model_dump(exclude_unset=True))


@matters_router.delete("/{matter_id}/notes/{note_id}", status_code=204)
def delete_matter_note(matter_id: str, note_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(matter_svc.delete_note, member_id, matter_id, note_id)


class SuggestBody(BaseModel):
    client_id: str | None = None
    opposing_party: str | None = Field(default=None, max_length=300)
    title: str | None = Field(default=None, max_length=500)


@matters_router.post("/related-suggestions")
def post_related_suggestions(body: SuggestBody, member_id: str | None = Depends(resolve_member)) -> dict:
    """Matters that may belong with a matter being opened (intake), among those the person can open (plan 29 W3)."""
    with connect() as conn:
        return {"items": jsonable_encoder(matter_svc.related_suggestions(conn, member_id, client_id=body.client_id,
                                                                         opposing_party=body.opposing_party, title=body.title))}


@matters_router.get("/{matter_id}/related/suggestions")
def get_related_suggestions(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Matters that may belong with this one and are not linked yet, among those the person can open."""
    with connect() as conn:
        m = conn.execute("SELECT client_id, opposing_party, title FROM matters WHERE matter_id = %s", (matter_id,)).fetchone()
        from app import access

        if m is None or not access.can_see_matter(conn, member_id, matter_id):
            raise HTTPException(status_code=404, detail="Matter not found or access denied")
        return {"items": jsonable_encoder(matter_svc.related_suggestions(conn, member_id, client_id=m["client_id"],
                                                                         opposing_party=m["opposing_party"], title=m["title"], exclude=matter_id))}


@matters_router.post("/{matter_id}/related", status_code=201)
def post_link(matter_id: str, body: LinkBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(matter_svc.link_matters, member_id, matter_id, body.related_matter_id, body.relation, body.note)


@matters_router.delete("/{matter_id}/related/{related_id}", status_code=204)
def delete_link(matter_id: str, related_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(matter_svc.unlink_matters, member_id, matter_id, related_id)


# ── spreadsheet import ───────────────────────────────────────────────────────

@imports_router.get("/{entity}/template")
def get_import_template(entity: str) -> Response:
    try:
        text = import_svc.template_csv(entity)
    except FirmError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    return Response(content=text, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{entity}-template.csv"'})


@imports_router.post("/{entity}")
async def post_import(entity: str, file: UploadFile = File(...), dry_run: bool = Form(default=True),
                      member_id: str | None = Depends(resolve_member)) -> dict:
    raw = await file.read(import_svc.MAX_BYTES + 1)
    fn = import_svc.preview if dry_run else import_svc.apply
    return _run(fn, member_id, entity, raw)


# ── clients and conflict checks ──────────────────────────────────────────────

class ClientCreate(BaseModel):
    name: str = Field(max_length=300)
    check_id: str
    industry: str | None = None
    size: str | None = None
    headquarters: str | None = None
    locations: list[str] = Field(default_factory=list, max_length=30)
    subsidiaries: list[str] = Field(default_factory=list, max_length=30)
    aliases: list[str] = Field(default_factory=list, max_length=30)
    profile: dict[str, Any] | None = None
    # Set after the person was shown a client that looks the same and said this is a different one.
    confirm_not_duplicate: bool = False


class CheckBody(BaseModel):
    names: list[str] = Field(min_length=1, max_length=client_svc.MAX_NAMES)
    purpose: str = Field(default="", max_length=500)
    # The pending matter this check is for: its own "other side" is not a hit against itself.
    matter_id: str | None = None


class DecisionBody(BaseModel):
    decision: Literal["clear", "conflict", "waived"]
    notes: str = Field(default="", max_length=2000)


@clients_router.post("", status_code=201)
def create_client(body: ClientCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(client_svc.create_client, member_id, body.model_dump())


class ClientPatch(BaseModel):
    name: str | None = Field(default=None, max_length=300)
    industry: str | None = None
    size: str | None = None
    headquarters: str | None = None
    aliases: list[str] | None = Field(default=None, max_length=30)
    locations: list[str] | None = Field(default=None, max_length=30)
    subsidiaries: list[str] | None = Field(default=None, max_length=30)
    status: Literal["active", "on_hold", "inactive"] | None = None
    profile: dict[str, Any] | None = None


class NoteBody(BaseModel):
    kind: Literal["prefers", "avoid", "terms"]
    text: str = Field(min_length=1, max_length=2000)
    source_matter_id: str | None = None


# ── groups, contacts, duplicates, merge (plan 23) ──

class ParentBody(BaseModel):
    parent_client_id: str | None = None


class ContactBody(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    title: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=60)
    notes: str | None = Field(default=None, max_length=1000)
    is_primary: bool | None = None


class MergeBody(BaseModel):
    into_client_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="", max_length=1000)


@clients_router.get("/duplicates/check")
def get_similar_clients(name: str = Query(default="", max_length=300), tax_id: str = Query(default="", max_length=60),
                        exclude: str | None = Query(default=None), member_id: str | None = Depends(resolve_member)) -> dict:
    """Clients that look like the same client (name, alias, or tax / registration number): ask before adding a second record."""
    from app.firm import client_extras

    return {"items": _run(client_extras.similar, member_id, name, tax_id, exclude)}


@clients_router.put("/{client_id}/parent")
def put_client_parent(client_id: str, body: ParentBody, member_id: str | None = Depends(resolve_member)) -> dict:
    from app.firm import client_extras

    return _run(client_extras.set_parent, member_id, client_id, body.parent_client_id)


@clients_router.post("/{client_id}/contacts", status_code=201)
def post_client_contact(client_id: str, body: ContactBody, member_id: str | None = Depends(resolve_member)) -> dict:
    from app.firm import client_extras

    return {"items": _run(client_extras.save_contact, member_id, client_id, body.model_dump(exclude_unset=True))}


@clients_router.patch("/{client_id}/contacts/{contact_id}")
def patch_client_contact(client_id: str, contact_id: str, body: ContactBody, member_id: str | None = Depends(resolve_member)) -> dict:
    from app.firm import client_extras

    return {"items": _run(client_extras.save_contact, member_id, client_id, body.model_dump(exclude_unset=True), contact_id)}


@clients_router.delete("/{client_id}/contacts/{contact_id}")
def delete_client_contact(client_id: str, contact_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    from app.firm import client_extras

    return {"items": _run(client_extras.delete_contact, member_id, client_id, contact_id)}


@clients_router.get("/{client_id}/merge-plan")
def get_merge_plan(client_id: str, into: str = Query(..., max_length=64), member_id: str | None = Depends(resolve_member)) -> dict:
    """What merging this record into another would move. Changes nothing."""
    from app.firm import client_extras

    return _run(client_extras.merge_plan, member_id, client_id, into)


@clients_router.post("/{client_id}/merge")
def post_merge(client_id: str, body: MergeBody, member_id: str | None = Depends(resolve_member)) -> dict:
    """Merge this record into another: its matters, documents, notes, contacts and walls become the other's."""
    from app.firm import client_extras

    return _run(client_extras.merge, member_id, client_id, body.into_client_id, body.reason)


@clients_router.patch("/{client_id}")
def patch_client(client_id: str, body: ClientPatch, member_id: str | None = Depends(resolve_member)) -> dict:
    return jsonable_encoder(_run(client_svc.update_client, member_id, client_id, _set(body)))


@clients_router.post("/{client_id}/notes", status_code=201)
def post_client_note(client_id: str, body: NoteBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return jsonable_encoder(_run(client_svc.add_client_note, member_id, client_id, body.kind, body.text, body.source_matter_id))


@clients_router.delete("/{client_id}/notes/{note_id}", status_code=204)
def delete_client_note(client_id: str, note_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(client_svc.delete_client_note, member_id, client_id, note_id)


@conflicts_router.post("/check", status_code=201)
def post_check(body: CheckBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(client_svc.run_check, member_id, body.names, body.purpose, body.matter_id)


@conflicts_router.get("")
def get_checks(scope: Literal["mine", "to_decide"] = Query(default="mine"), member_id: str | None = Depends(resolve_member)) -> dict:
    return {"items": _run(client_svc.list_checks, member_id, scope)}


@conflicts_router.get("/{check_id}")
def get_check(check_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(client_svc.get_check, member_id, check_id)


@conflicts_router.post("/{check_id}/decision")
def post_decision(check_id: str, body: DecisionBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(client_svc.decide, member_id, check_id, body.decision, body.notes)


# ── people ───────────────────────────────────────────────────────────────────

class PersonBody(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    role: str | None = Field(default=None, max_length=200)
    office: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=200)
    is_lawyer: bool | None = None
    joined_year: int | None = None
    practice_areas: list[str] | None = Field(default=None, max_length=30)
    specializations: list[str] | None = Field(default=None, max_length=30)
    roles: list[str] | None = None


@people_router.patch("/me")
def patch_me(body: PersonBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(people_svc.update_me, member_id, body.model_dump(exclude_unset=True))


@people_router.post("", status_code=201)
def post_person(body: PersonBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(people_svc.create_person, member_id, body.model_dump(exclude_unset=True))


class DeactivateBody(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


@people_router.post("/{person_id}/deactivate")
def post_deactivate(person_id: str, body: DeactivateBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return jsonable_encoder(_run(people_svc.deactivate_person, member_id, person_id, body.reason))


@people_router.post("/{person_id}/reactivate")
def post_reactivate(person_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return jsonable_encoder(_run(people_svc.reactivate_person, member_id, person_id))


@people_router.get("/{person_id}/limits")
def get_person_limits(person_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    from app import usage

    return _run(usage.get_limits, member_id, person_id)


@people_router.put("/{person_id}/limits")
def put_person_limits(person_id: str, body: dict = Body(...), member_id: str | None = Depends(resolve_member)) -> dict:
    """A person's daily limits and the date their access ends (investor and trial accounts, plan 36)."""
    from app import usage

    return _run(usage.set_limits, member_id, person_id, body)


@people_router.patch("/{person_id}")
def patch_person(person_id: str, body: PersonBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(people_svc.update_person, member_id, person_id, body.model_dump(exclude_unset=True))


# ── live updates ─────────────────────────────────────────────────────────────

POLL_SECONDS = 1.5
STREAM_SECONDS = 300      # the client reconnects with the last id it saw
HEARTBEAT_SECONDS = 15


@events_router.get("")
def get_events(since: int | None = Query(default=None, ge=0), member_id: str | None = Depends(resolve_member)) -> dict:
    """Events after ``since`` that the member may see (``since`` omitted: just the current position)."""
    with connect() as conn:
        if since is None:
            return {"latest": feed.latest_seq(conn), "items": []}
        items = feed.events_since(conn, member_id, since)
        # The cursor moves past events the member may not see too, so it never stalls on them.
        return jsonable_encoder({"latest": _last_scanned(conn, since), "items": items})


def _last_scanned(conn, since: int) -> int:
    row = conn.execute("SELECT coalesce(max(seq), %s) AS n FROM (SELECT seq FROM domain_events WHERE seq > %s "
                       "ORDER BY seq LIMIT 200) x", (since, since)).fetchone()
    return int(row["n"])


@events_router.get("/stream")
async def stream_events(request: Request, since: int | None = Query(default=None, ge=0),
                        member_id: str | None = Depends(resolve_member)) -> StreamingResponse:
    """Server-sent events: one ``event: <topic>`` per domain event the member may see."""
    last_event_id = request.headers.get("last-event-id")
    cursor = int(last_event_id) if last_event_id and last_event_id.isdigit() else since

    def poll(c: int | None) -> tuple[int, list[dict]]:
        with connect() as conn:
            if c is None:
                return feed.latest_seq(conn), []
            items = feed.events_since(conn, member_id, c)
            return max(_last_scanned(conn, c), c), items

    async def gen():
        nonlocal cursor
        loop = asyncio.get_running_loop()
        started = loop.time()
        beat = started
        cursor, _ = await asyncio.to_thread(poll, cursor) if cursor is None else (cursor, [])
        yield f"retry: 3000\nevent: ready\ndata: {json.dumps({'latest': cursor})}\n\n"
        while loop.time() - started < STREAM_SECONDS:
            if await request.is_disconnected():
                return
            cursor, items = await asyncio.to_thread(poll, cursor)
            for e in items:
                payload = json.dumps(jsonable_encoder(e))
                yield f"id: {e['seq']}\nevent: {e['topic']}\ndata: {payload}\n\n"
            if loop.time() - beat > HEARTBEAT_SECONDS:
                beat = loop.time()
                yield ": keep-alive\n\n"
            await asyncio.sleep(POLL_SECONDS)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# ── home ─────────────────────────────────────────────────────────────────────

@home_router.get("/my-work")
def get_my_work(member_id: str | None = Depends(resolve_member)) -> dict:
    with connect() as conn:
        return jsonable_encoder(feed.my_work(conn, member_id))


# ── calendar (plan 17, P3) ───────────────────────────────────────────────────

from app.firm import calendar as cal_svc  # noqa: E402

calendar_router = APIRouter(tags=["calendar"])
calendar_feed_router = APIRouter(tags=["calendar feed"])  # mounted WITHOUT the sign-in dependency


class CalEventBody(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    kind: str | None = None
    starts_at: str | None = None
    ends_at: str | None = None
    all_day: bool | None = None
    location: str | None = Field(default=None, max_length=300)
    detail: str | None = Field(default=None, max_length=5000)
    matter_id: str | None = None
    attendees: list[str] | None = Field(default=None, max_length=100)
    row_version: int | None = None


class DeadlineBody(BaseModel):
    matter_id: str | None = None
    title: str | None = Field(default=None, max_length=300)
    kind: str | None = None
    due_date: date | None = None
    court: str | None = Field(default=None, max_length=300)
    owner_member_id: str | None = None
    notes: str | None = Field(default=None, max_length=2000)
    status: Literal["open", "done"] | None = None
    row_version: int | None = None


class FeedBody(BaseModel):
    show_restricted: bool = False


@calendar_router.get("")
def get_calendar(from_: date = Query(alias="from"), to: date = Query(...),
                 scope: Literal["mine", "team", "matter", "firm"] = Query(default="mine"),
                 matter_id: str | None = Query(default=None), member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(cal_svc.list_items, member_id, from_, to, scope, matter_id)


@calendar_router.post("/events", status_code=201)
def post_cal_event(body: CalEventBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(cal_svc.create_event, member_id, _set(body))


@calendar_router.patch("/events/{event_id}")
def patch_cal_event(event_id: str, body: CalEventBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(cal_svc.update_event, member_id, event_id, _set(body), body.row_version)


@calendar_router.delete("/events/{event_id}", status_code=204)
def delete_cal_event(event_id: str, member_id: str | None = Depends(resolve_member)) -> None:
    _run(cal_svc.delete_event, member_id, event_id)


@calendar_router.post("/deadlines", status_code=201)
def post_deadline(body: DeadlineBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(cal_svc.create_deadline, member_id, _set(body))


@calendar_router.patch("/deadlines/{deadline_id}")
def patch_deadline(deadline_id: str, body: DeadlineBody, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(cal_svc.update_deadline, member_id, deadline_id, _set(body), body.row_version)


@calendar_router.post("/deadlines/{deadline_id}/confirm")
def post_confirm(deadline_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(cal_svc.confirm_deadline, member_id, deadline_id)


@calendar_router.get("/feed")
def get_feed(member_id: str | None = Depends(resolve_member)) -> dict:
    return _run(cal_svc.feed_status, member_id)


@calendar_router.post("/feed", status_code=201)
def post_feed(body: FeedBody, request: Request, member_id: str | None = Depends(resolve_member)) -> dict:
    out = _run(cal_svc.create_feed, member_id, body.show_restricted)
    base = str(request.base_url).rstrip("/")
    return {**out, "url": f"{base}/api/calendar-feed/{out['token']}.ics"}


@calendar_router.delete("/feed", status_code=204)
def delete_feed(member_id: str | None = Depends(resolve_member)) -> None:
    _run(cal_svc.revoke_feed, member_id)


@calendar_feed_router.get("/{token}.ics")
def get_ics(token: str):
    """A member's private calendar feed; the unguessable token is the credential (revocable)."""
    from fastapi.responses import Response

    with connect() as conn:
        body = cal_svc.ics_for_token(conn, token)
    if body is None:
        raise HTTPException(status_code=404, detail="Unknown or revoked calendar feed")
    return Response(content=body, media_type="text/calendar; charset=utf-8",
                    headers={"Cache-Control": "private, max-age=300", "Content-Disposition": 'inline; filename="precentis.ics"'})
