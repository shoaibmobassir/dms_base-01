"""The closed list of actions an agent may propose (plan 34 §6, G19/G20/G26).

Each kind says what its payload is (a JSON schema for agents, a validator for the server), how risky it is, who may
approve it, whether it must cite its sources, how to find a likely duplicate, and how it is applied — always by the
approving person, through the domain function a person's own click uses. Adding a kind is one entry here and tests.

Never in this list: deleting, changing access or walls, sending outside the firm, changing a matter's status or team,
changing an existing document.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable

from app.agents import AgentError
from app.firm.calendar import DEADLINE_KINDS
from app.firm.matters import EVENT_KINDS


def _tag(conn, table: str, key: str, row_id: str, proposal_id: str) -> None:
    """Mark the record as made through a proposal. The change itself is already committed by the domain function, so a
    failure here is logged, never reported as a failed change (the record would say "failed" for a change that was made)."""
    import logging

    try:
        conn.execute(f"UPDATE {table} SET via_proposal = %s WHERE {key} = %s", (proposal_id, row_id))
        conn.commit()
    except Exception:  # noqa: BLE001
        conn.rollback()
        logging.getLogger(__name__).exception("could not mark %s %s as made through %s", table, row_id, proposal_id)


def _bad(field: str, message: str) -> AgentError:
    return AgentError(422, "payload_invalid", message, field=f"payload.{field}")


def _text(p: dict, field: str, *, required: bool, limit: int, minimum: int = 1) -> str | None:
    value = p.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise _bad(field, f"{field} is required")
        return None
    if not isinstance(value, str):
        raise _bad(field, f"{field} must be text")
    value = value.strip()
    if len(value) < minimum or len(value) > limit:
        raise _bad(field, f"{field} must be {minimum}–{limit:,} characters")
    return value


def _day(p: dict, field: str, *, required: bool) -> str | None:
    value = p.get(field)
    if value in (None, ""):
        if required:
            raise _bad(field, f"{field} is required (YYYY-MM-DD)")
        return None
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise _bad(field, f"{field} must be a date written YYYY-MM-DD")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise _bad(field, f"{field} is not a real date") from None
    return value


def _only(p: Any, allowed: set[str]) -> dict:
    if not isinstance(p, dict):
        raise AgentError(422, "payload_invalid", "payload must be an object", field="payload")
    extra = sorted(set(p) - allowed)
    if extra:
        raise _bad(extra[0], f"{extra[0]} is not a field of this kind (fields: {', '.join(sorted(allowed))})")
    return p


# ── matter.note ──────────────────────────────────────────────────────────────

def _note(conn, p: Any) -> dict:
    p = _only(p, {"text", "pinned"})
    pinned = p.get("pinned", False)
    if not isinstance(pinned, bool):
        raise _bad("pinned", "pinned must be true or false")
    return {"text": _text(p, "text", required=True, limit=5000), "pinned": pinned}


def _note_dupes(conn, matter_id: str, p: dict) -> list[dict]:
    rows = conn.execute("SELECT note_id FROM matter_notes WHERE matter_id = %s AND lower(btrim(text)) = lower(btrim(%s)) LIMIT 3",
                        (matter_id, p["text"])).fetchall()
    return [{"kind": "note", "id": r["note_id"]} for r in rows]


def _apply_note(conn, approver: str, matter_id: str, p: dict, proposal_id: str) -> dict:
    from app.firm import matters

    note = matters.add_note(conn, approver, matter_id, p["text"], p.get("pinned", False))
    _tag(conn, "matter_notes", "note_id", note["note_id"], proposal_id)
    return {"note_id": note["note_id"]}


# ── matter.deadline ──────────────────────────────────────────────────────────

_BASIS = {"trigger_event", "trigger_date", "rule", "calculation"}


def _deadline(conn, p: Any) -> dict:
    p = _only(p, {"title", "due_date", "kind", "court", "notes", "basis"})
    kind = p.get("kind") or "filing"
    if kind not in DEADLINE_KINDS:
        raise _bad("kind", f"kind must be one of {', '.join(DEADLINE_KINDS)}")
    basis = p.get("basis")
    if not isinstance(basis, dict):
        raise _bad("basis", "basis is required: {trigger_event, trigger_date, rule, calculation} — how the date was worked out")
    extra = sorted(set(basis) - _BASIS)
    if extra:
        raise _bad(f"basis.{extra[0]}", f"basis has only {', '.join(sorted(_BASIS))}")
    clean_basis = {
        "trigger_event": _text(basis, "trigger_event", required=True, limit=300),
        "trigger_date": _day(basis, "trigger_date", required=True),
        "rule": _text(basis, "rule", required=True, limit=300),
        "calculation": _text(basis, "calculation", required=True, limit=1000),
    }
    return {"title": _text(p, "title", required=True, limit=300), "due_date": _day(p, "due_date", required=True), "kind": kind,
            "court": _text(p, "court", required=False, limit=200), "notes": _text(p, "notes", required=False, limit=2000), "basis": clean_basis}


def _deadline_dupes(conn, matter_id: str, p: dict) -> list[dict]:
    rows = conn.execute("""SELECT deadline_id FROM court_deadlines WHERE matter_id = %s AND status = 'open'
                            AND (due_date = %s::date OR lower(btrim(title)) = lower(btrim(%s))) LIMIT 3""",
                        (matter_id, p["due_date"], p["title"])).fetchall()
    return [{"kind": "deadline", "id": r["deadline_id"]} for r in rows]


def _apply_deadline(conn, approver: str, matter_id: str, p: dict, proposal_id: str) -> dict:
    from app.firm import calendar

    b = p["basis"]
    how = f"Worked out by an agent: {b['trigger_event']} on {b['trigger_date']}; {b['rule']}; {b['calculation']}"
    notes = "\n\n".join(x for x in (p.get("notes"), how) if x)
    made = calendar.create_deadline(conn, approver, {"matter_id": matter_id, "title": p["title"], "kind": p["kind"], "due_date": p["due_date"],
                                                     "court": p.get("court"), "notes": notes[:4000]})
    _tag(conn, "court_deadlines", "deadline_id", made["id"], proposal_id)
    return {"deadline_id": made["id"], "needs_confirmation": made.get("confirmed") is False}


# ── matter.timeline_event ────────────────────────────────────────────────────

def _event(conn, p: Any) -> dict:
    p = _only(p, {"title", "occurred_on", "detail", "kind"})
    kind = p.get("kind") or "event"
    if kind not in EVENT_KINDS:
        raise _bad("kind", f"kind must be one of {', '.join(EVENT_KINDS)}")
    return {"title": _text(p, "title", required=True, limit=300), "occurred_on": _day(p, "occurred_on", required=True),
            "detail": _text(p, "detail", required=False, limit=5000), "kind": kind}


def _event_dupes(conn, matter_id: str, p: dict) -> list[dict]:
    rows = conn.execute("""SELECT event_id FROM matter_events WHERE matter_id = %s AND occurred_on = %s::date
                            AND lower(btrim(title)) = lower(btrim(%s)) LIMIT 3""", (matter_id, p["occurred_on"], p["title"])).fetchall()
    return [{"kind": "timeline_event", "id": r["event_id"]} for r in rows]


def _apply_event(conn, approver: str, matter_id: str, p: dict, proposal_id: str) -> dict:
    from app.firm import matters

    data = {k: v for k, v in p.items() if v is not None}
    made = matters.add_event(conn, approver, matter_id, data)
    _tag(conn, "matter_events", "event_id", made["event_id"], proposal_id)
    return {"event_id": made["event_id"]}


# ── document.draft ───────────────────────────────────────────────────────────

_FILENAME_BAD = re.compile(r"[\\/:*?\"<>|\x00-\x1f]+")


def _draft(conn, p: Any) -> dict:
    p = _only(p, {"title", "text", "folder", "document_type"})
    folder = _text(p, "folder", required=False, limit=500)
    if folder:
        from app.firm import FirmError
        from app.workspaces import clean_path

        try:
            folder = clean_path(folder)
        except FirmError as exc:
            raise _bad("folder", exc.detail) from None
    return {"title": _text(p, "title", required=True, limit=200), "text": _text(p, "text", required=True, limit=200_000),
            "folder": folder or None, "document_type": _text(p, "document_type", required=False, limit=80)}


def _draft_check(conn, matter_id: str, p: dict) -> None:
    """What only the matter can tell: the folder exists, the document type is one of the firm's."""
    if p.get("folder") and not conn.execute(
            "SELECT 1 FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s AND path = %s", (matter_id, p["folder"])).fetchone():
        raise _bad("folder", "There is no folder with that path on this matter (see the matter workspace for its folders)")
    if p.get("document_type"):
        from app.documents import profile as doc_profile
        from app.firm import FirmError

        try:
            doc_profile.for_upload(conn, {"document_type": p["document_type"]})
        except FirmError as exc:
            raise _bad("document_type", exc.detail) from None


def _draft_dupes(conn, matter_id: str, p: dict) -> list[dict]:
    rows = conn.execute("""SELECT document_id FROM documents WHERE matter_id = %s AND archived_at IS NULL
                            AND lower(btrim(title)) IN (lower(btrim(%s)), lower(btrim(%s)) || '.docx') LIMIT 3""",
                        (matter_id, p["title"], p["title"])).fetchall()
    return [{"kind": "document", "id": r["document_id"]} for r in rows]


def draft_filename(title: str) -> str:
    name = _FILENAME_BAD.sub(" ", title).strip(" .") or "Draft"
    return f"{name[:150]}.docx"


def _apply_draft(conn, approver: str, matter_id: str, p: dict, proposal_id: str) -> dict:
    from app.agents import docx_draft
    from app.api.routers import uploads
    from app.config import settings
    from app.documents import profile as doc_profile
    from app.ingest.upload_batch import create_upload_batch, process_upload_batch

    _draft_check(conn, matter_id, p)
    uploads._require_matter_access(matter_id, approver)          # as the approver: team, walls, view-only, closed
    profile = doc_profile.for_upload(conn, {k: v for k, v in {"document_type": p.get("document_type"), "status": "Draft"}.items() if v})
    data = docx_draft.render(p["title"], p["text"])
    batch = create_upload_batch(matter_id=matter_id, files=[(draft_filename(p["title"]), data)], created_by=approver,
                                container_kind="matter", container_id=matter_id, folder_prefix=p.get("folder") or "", profile=profile)
    if settings.ingest_mode == "queue":
        from app.workers.ingest import enqueue

        enqueue(batch["batch_id"])
        return {"batch_id": batch["batch_id"], "queued": True}
    done = process_upload_batch(batch["batch_id"], created_by=approver)
    row = conn.execute("SELECT f.document_id, f.status, f.error FROM upload_batch_files f WHERE f.batch_id = %s", (batch["batch_id"],)).fetchone()
    if not row or not row["document_id"]:
        raise AgentError(422, "apply_failed", (row and row["error"]) or f"The draft could not be filed ({done.get('status')})")
    _tag(conn, "documents", "document_id", row["document_id"], proposal_id)
    return {"document_id": row["document_id"], "batch_id": batch["batch_id"]}


# ── the registry ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Kind:
    name: str
    description: str
    risk: str                      # low: may be approved in bulk; high: one at a time, by a lawyer
    lawyer_approves: bool          # the approver must be a lawyer (and have edit on the matter)
    grounding_required: bool
    validate: Callable[[Any, Any], dict]
    duplicates: Callable[[Any, str, dict], list[dict]]
    apply: Callable[[Any, str, str, dict, str], dict]
    schema: dict
    check: Callable[[Any, str, dict], None] | None = None


def _s(props: dict, required: list[str]) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": required}


_DATE = {"type": "string", "format": "date", "description": "YYYY-MM-DD"}

KINDS: dict[str, Kind] = {k.name: k for k in (
    Kind("matter.note", "Put a note on the matter for the team to read.", "low", False, False, _note, _note_dupes, _apply_note,
         _s({"text": {"type": "string", "minLength": 1, "maxLength": 5000}, "pinned": {"type": "boolean", "default": False}}, ["text"])),
    Kind("matter.timeline_event", "Add an entry to the matter's chronology.", "low", False, False, _event, _event_dupes, _apply_event,
         _s({"title": {"type": "string", "minLength": 1, "maxLength": 300}, "occurred_on": _DATE,
             "detail": {"type": "string", "maxLength": 5000}, "kind": {"type": "string", "enum": list(EVENT_KINDS), "default": "event"}},
            ["title", "occurred_on"])),
    Kind("matter.deadline", "Put a court or compliance deadline in the firm diary. Court dates still need a second lawyer to confirm them after approval.",
         "high", True, True, _deadline, _deadline_dupes, _apply_deadline,
         _s({"title": {"type": "string", "minLength": 1, "maxLength": 300}, "due_date": _DATE,
             "kind": {"type": "string", "enum": list(DEADLINE_KINDS), "default": "filing"}, "court": {"type": "string", "maxLength": 200},
             "notes": {"type": "string", "maxLength": 2000},
             "basis": _s({"trigger_event": {"type": "string", "maxLength": 300}, "trigger_date": _DATE, "rule": {"type": "string", "maxLength": 300},
                          "calculation": {"type": "string", "maxLength": 1000}}, ["trigger_event", "trigger_date", "rule", "calculation"])},
            ["title", "due_date", "basis"])),
    Kind("document.draft", "File a new draft document (Word) in the matter. Markdown: # headings, - bullets, 1. numbered, **bold**. Never replaces a document.",
         "high", True, True, _draft, _draft_dupes, _apply_draft,
         _s({"title": {"type": "string", "minLength": 1, "maxLength": 200}, "text": {"type": "string", "minLength": 1, "maxLength": 200000},
             "folder": {"type": "string", "maxLength": 500, "description": "an existing folder path on the matter"},
             "document_type": {"type": "string", "maxLength": 80, "description": "one of the firm's document classes"}}, ["title", "text"]),
         check=_draft_check),
)}

LOW_RISK = tuple(k for k, v in KINDS.items() if v.risk == "low")


def get(name: Any) -> Kind:
    if not isinstance(name, str) or name not in KINDS:
        raise AgentError(422, "kind_unknown", f"Unknown kind. Kinds: {', '.join(KINDS)}", field="kind")
    return KINDS[name]
