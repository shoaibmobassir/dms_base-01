"""Clients and matters kept in step with a practice system (plan 23, pile 2).

A firm that opens its clients and matters in a billing or practice system keeps doing so. That system calls
us with what it has: "this is client X", "this is matter Y for client X, led by Z, now closed". Each call
says the whole of what the caller knows about one record and can be repeated safely: the first call makes
the record here, later calls bring it up to date. The record remembers which system it came from and what
that system calls it, so nothing is ever matched by a name that merely looks alike.

What the sync will not do:

- **Skip the conflict gate.** A client or matter that arrives is searched against the firm like any other.
  With no match it is live at once; with a possible match it waits for Risk exactly as if a person had
  entered it. (A firm whose conflict checks live wholly elsewhere switches the gate off in Settings.)
- **Reach into a file.** The service account holds a role with no place on any matter: it can bring records
  in, and cannot list, read or change a document.
- **Guess a lead.** A new matter needs a lead who is a person here, named by email address.

The other direction needs nothing here: a webhook on ``matter.*`` tells the practice system that the
workspace exists (see ``app.integrations.webhooks``), and ``lookup`` answers "what do you call my record?".
"""
from __future__ import annotations

import re
from typing import Any

from app import access, clock
from app.audit import events as audit
from app.firm import FirmError, emit, guard, one
from app.firm import clients as firm_clients
from app.firm import matters as firm_matters

PERMISSION = "integrations.sync"
_SYSTEM = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")
STATUSES = ("open", "closed")


def _who(conn, actor: str | None, system: str, source_id: str) -> tuple[str, str]:
    access.require_permission(conn, actor, PERMISSION)
    system, source_id = (system or "").strip().lower(), (source_id or "").strip()
    if not _SYSTEM.match(system):
        raise FirmError(422, "The system's name is 2 to 40 lower-case letters, digits, hyphens or underscores (for example: elite, clio)")
    if not source_id or len(source_id) > 120:
        raise FirmError(422, "The record's id in the other system is required (at most 120 characters)")
    return system, source_id


def _name(value: Any, what: str, limit: int = 300) -> str:
    text = " ".join(str(value or "").split())
    if not text or len(text) > limit:
        raise FirmError(422, f"{what} is required (at most {limit} characters)")
    return text


def _client_out(conn, client_id: str, created: bool) -> dict[str, Any]:
    row = one(conn, "SELECT client_id, client_number, name, status, source_system, source_id FROM clients WHERE client_id = %s", (client_id,))
    return {**row, "created": created, "waiting_for_conflict_decision": row["status"] == "prospective"}


@guard
def upsert_client(conn, actor: str | None, system: str, source_id: str, data: dict) -> dict[str, Any]:
    """Make or bring up to date the client the other system calls ``source_id``."""
    system, source_id = _who(conn, actor, system, source_id)
    name = _name(data.get("name"), "name")
    known = one(conn, "SELECT client_id, name, merged_into FROM clients WHERE source_system = %s AND source_id = %s", (system, source_id))
    if known:
        client_id = known["merged_into"] or known["client_id"]     # merged here since: the record it became
        if not known["merged_into"] and known["name"] != name:
            firm_clients.update_client(conn, actor, client_id, {"name": name})
        conn.execute("UPDATE clients SET source_synced_at = now() WHERE client_id = %s", (known["client_id"],))
        conn.commit()
        return _client_out(conn, client_id, False)
    # A client already here under exactly this name, not yet tied to any system: this is that client.
    same = one(conn, "SELECT client_id FROM clients WHERE lower(name) = lower(%s) AND merged_into IS NULL AND source_id IS NULL", (name,))
    if same:
        client_id = same["client_id"]
    else:
        if one(conn, "SELECT 1 AS ok FROM clients WHERE lower(name) = lower(%s) AND merged_into IS NULL", (name,)):
            raise FirmError(409, f"{name} is already a client here, tied to another record of a practice system")
        check = firm_clients.run_check(conn, actor, [name], purpose=f"Client received from {system} ({source_id})")
        made = firm_clients.create_client(conn, actor, {"name": name, "check_id": check["check_id"], "confirm_not_duplicate": True,
                                                         "industry": data.get("industry"), "headquarters": data.get("headquarters")})
        client_id = made["client_id"]
    conn.execute("UPDATE clients SET source_system = %s, source_id = %s, source_synced_at = now() WHERE client_id = %s", (system, source_id, client_id))
    emit(conn, "client.updated", "client", client_id, actor=actor, payload={"source_system": system, "source_id": source_id})
    conn.commit()
    audit.record("integration.client.linked", member_id=actor, object_type="client", object_id=client_id,
                 detail={"system": system, "source_id": source_id, "name": name, "adopted_existing": bool(same)})
    return _client_out(conn, client_id, not same)


def _matter_out(conn, matter_id: str, created: bool, notes: list[str]) -> dict[str, Any]:
    row = one(conn, """SELECT matter_id, matter_number, title, status, client_id, source_system, source_id,
                              (SELECT mb.email FROM matter_members mm JOIN members mb USING (member_id)
                                WHERE mm.matter_id = m.matter_id AND lower(mm.role_on_matter) = 'lead'
                                  AND (mm.ended_at IS NULL OR mm.ended_at >= current_date) LIMIT 1) AS lead_email
                       FROM matters m WHERE matter_id = %s""", (matter_id,))
    return {**row, "created": created, "waiting_for_conflict_decision": row["status"] == "Pending", "notes": notes}


def _close(conn, actor: str | None, matter: dict, outcome: str, day: str | None, system: str) -> None:
    """Close on the practice system's word. The same steps as a person closing it, on the sync's own authority."""
    day = str(day or clock.today().isoformat())
    if day < str(matter.get("opened_date") or "0000-00-00"):
        raise FirmError(422, "The closing date is before the matter was opened")
    open_dates = one(conn, "SELECT count(*) AS n FROM court_deadlines WHERE matter_id = %s AND status = 'open'", (matter["matter_id"],))["n"]
    conn.execute("UPDATE matters SET status = 'Closed', outcome = %s, closed_date = %s, updated_at = now(), row_version = row_version + 1 WHERE matter_id = %s",
                 (outcome[:2000], day, matter["matter_id"]))
    from app import records

    records.on_close(conn, matter["matter_id"])
    emit(conn, "matter.closed", "matter", matter["matter_id"], actor=actor, matter_id=matter["matter_id"], payload={"outcome": outcome[:200], "by": system})
    conn.commit()
    audit.record("matter.close", member_id=actor, object_type="matter", object_id=matter["matter_id"], matter_id=matter["matter_id"],
                 detail={"outcome": outcome[:500], "closed_date": day, "closed_in": system, "court_dates_left_open": open_dates})


def _reopen(conn, actor: str | None, matter: dict, system: str) -> None:
    conn.execute("UPDATE matters SET status = 'Open', closed_date = NULL, updated_at = now(), row_version = row_version + 1 WHERE matter_id = %s",
                 (matter["matter_id"],))
    from app import records

    records.on_reopen(conn, matter["matter_id"])
    emit(conn, "matter.reopened", "matter", matter["matter_id"], actor=actor, matter_id=matter["matter_id"], payload={"reason": f"Reopened in {system}"})
    conn.commit()
    audit.record("matter.reopen", member_id=actor, object_type="matter", object_id=matter["matter_id"], matter_id=matter["matter_id"],
                 detail={"reason": f"Reopened in {system}", "previous_outcome": str(matter.get("outcome") or "")[:500]})


@guard
def upsert_matter(conn, actor: str | None, system: str, source_id: str, data: dict) -> dict[str, Any]:
    """Make or bring up to date the matter the other system calls ``source_id``."""
    system, source_id = _who(conn, actor, system, source_id)
    title = _name(data.get("title"), "title", 500)
    status = str(data.get("status") or "open").strip().lower()
    if status not in STATUSES:
        raise FirmError(422, "status is open or closed")
    notes: list[str] = []
    matter = one(conn, "SELECT * FROM matters WHERE source_system = %s AND source_id = %s", (system, source_id))
    created = matter is None
    if created:
        client = one(conn, "SELECT client_id, name, status, merged_into FROM clients WHERE source_system = %s AND source_id = %s",
                     (system, str(data.get("client_source_id") or "").strip()))
        if client is None:
            raise FirmError(422, "Send the client first: no client here carries that client_source_id")
        if client["merged_into"]:
            client = one(conn, "SELECT client_id, name, status FROM clients WHERE client_id = %s", (client["merged_into"],))
        if client["status"] != "active":
            raise FirmError(409, f"{client['name']} is waiting for a conflict decision here; the matter can be sent once Risk has decided")
        email = str(data.get("lead_email") or "").strip().lower()
        lead = one(conn, "SELECT member_id FROM members WHERE lower(email) = %s AND active", (email,)) if email else None
        if lead is None:
            raise FirmError(422, "lead_email must be the email address of an active person here: a matter needs a lead who can open it")
        opposing = " ".join(str(data.get("opposing_party") or "").split())[:500] or None
        check = firm_clients.run_check(conn, actor, firm_matters._names(opposing) or [client["name"]], purpose=f"Matter received from {system} ({source_id})")
        number = " ".join(str(data.get("number") or "").split())[:60] or None
        if number and one(conn, "SELECT 1 AS ok FROM matters WHERE lower(matter_number) = lower(%s)", (number,)):
            raise FirmError(409, f"Matter number {number} is already in use here")
        made = firm_matters.create_matter(conn, actor, {
            "title": title, "client_id": client["client_id"], "lead_member_id": lead["member_id"], "opposing_party": opposing,
            "practice_area": " ".join(str(data.get("practice_area") or "General").split())[:120], "matter_type": data.get("matter_type"),
            "opened_date": data.get("opened_date"), "conflict_check_id": check["check_id"] if check["decision"] != "conflict" else None})
        if number:      # the firm numbers its matters in the other system: the same number is used here
            conn.execute("UPDATE matters SET matter_number = %s WHERE matter_id = %s", (number, made["matter_id"]))
        conn.execute("UPDATE matters SET source_system = %s, source_id = %s, source_synced_at = now() WHERE matter_id = %s", (system, source_id, made["matter_id"]))
        emit(conn, "matter.updated", "matter", made["matter_id"], actor=actor, matter_id=made["matter_id"], payload={"source_system": system, "source_id": source_id})
        conn.commit()
        audit.record("integration.matter.linked", member_id=actor, object_type="matter", object_id=made["matter_id"], matter_id=made["matter_id"],
                     detail={"system": system, "source_id": source_id, "number": number})
        matter = one(conn, "SELECT * FROM matters WHERE matter_id = %s", (made["matter_id"],))
    else:
        if matter["title"] != title and matter["status"] != "Archived":
            conn.execute("UPDATE matters SET title = %s, updated_at = now(), row_version = row_version + 1 WHERE matter_id = %s", (title, matter["matter_id"]))
            emit(conn, "matter.updated", "matter", matter["matter_id"], actor=actor, matter_id=matter["matter_id"], payload={"title": title})
            conn.commit()
            audit.record("matter.update", member_id=actor, object_type="matter", object_id=matter["matter_id"], matter_id=matter["matter_id"],
                         detail={"changed": ["title"], "from": {"title": matter["title"]}, "by": system})
        conn.execute("UPDATE matters SET source_synced_at = now() WHERE matter_id = %s", (matter["matter_id"],))
        conn.commit()
        email = str(data.get("lead_email") or "").strip().lower()
        if email and email != (_matter_out(conn, matter["matter_id"], False, [])["lead_email"] or "").lower():
            notes.append("The lead differs from the one sent. A change of lead is made here by the matter's managers; it was not applied.")
        matter = one(conn, "SELECT * FROM matters WHERE matter_id = %s", (matter["matter_id"],))

    if status == "closed" and matter["status"] == "Open":
        _close(conn, actor, matter, _name(data.get("outcome") or f"Closed in {system}", "outcome", 2000), data.get("closed_date"), system)
    elif status == "closed" and matter["status"] == "Pending":
        notes.append("The matter is waiting for a conflict decision here and was not closed.")
    elif status == "open" and matter["status"] == "Closed":
        _reopen(conn, actor, matter, system)
    elif status == "open" and matter["status"] == "Archived":
        notes.append("The matter is archived here. An archived matter is restored by a person, with a reason; it was not reopened.")
    if not created or status == "closed":
        from app.firm import refresh_matter_profile

        refresh_matter_profile(matter["matter_id"])
    return _matter_out(conn, matter["matter_id"], created, notes)


@guard
def lookup(conn, actor: str | None, system: str, kind: str, source_id: str) -> dict[str, Any]:
    """What this firm calls the record the other system calls ``source_id``."""
    system, source_id = _who(conn, actor, system, source_id)
    if kind == "clients":
        row = one(conn, "SELECT client_id FROM clients WHERE source_system = %s AND source_id = %s", (system, source_id))
        if row:
            return _client_out(conn, row["client_id"], False)
    elif kind == "matters":
        row = one(conn, "SELECT matter_id FROM matters WHERE source_system = %s AND source_id = %s", (system, source_id))
        if row:
            return _matter_out(conn, row["matter_id"], False, [])
    raise FirmError(404, "Nothing here carries that id")
