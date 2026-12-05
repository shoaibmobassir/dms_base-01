"""Matters: open, edit, close; staffing with dates; timeline events; arguments; related matters."""
from __future__ import annotations

import re

from datetime import date
from typing import Any

from app import access
from app.audit import events as audit
from app.firm import FirmError, check_version, db_today, emit, guard, new_id, one, refresh_matter_profile, require_level
from app.firm import numbering, profile_fields, settings as firm_settings
from app import clock

# The lifecycle (plan 21 S4): Pending -> Open <-> On hold -> Closed -> Archived.
STATUSES = ("Pending", "Open", "On hold", "Closed", "Archived")
# Statuses a plain edit may set. Pending ends with open_matter (conflict check), Archived with unarchive_matter.
EDIT_STATUSES = ("Open", "On hold", "Closed")
# A matter that is still someone's live work.
LIVE_STATUSES = ("Pending", "Open", "On hold")
ROLES = ("Lead", "Counsel", "Associate", "Junior", "Paralegal", "Knowledge Manager")
EDITABLE = ("title", "opposing_party", "practice_area", "matter_type", "jurisdiction", "court", "office", "status",
            "closed_date", "outcome", "claim_amount", "legal_issues", "facts")
MAX_TEXT = 500
MAX_LIST = 50


def _text(value: Any, field: str, required: bool = False, limit: int = MAX_TEXT) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise FirmError(422, f"{field} is required")
        return None
    text = str(value).strip()
    if len(text) > limit:
        raise FirmError(422, f"{field} is limited to {limit} characters")
    return text


def _list(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_LIST:
        raise FirmError(422, f"{field} must be a list of at most {MAX_LIST} items")
    return [t for t in (_text(v, field, limit=2000) for v in value) if t]


def _member(conn, member_id: str, field: str = "member") -> dict:
    row = one(conn, "SELECT member_id, name FROM members WHERE member_id = %s", (member_id,))
    if row is None:
        raise FirmError(422, f"Unknown {field} {member_id}")
    return row


def _matter(conn, matter_id: str) -> dict:
    row = one(conn, "SELECT * FROM matters WHERE matter_id = %s", (matter_id,))
    if row is None:
        raise FirmError(404, "Matter not found or access denied")
    return row


def _code(practice: str, office: str | None, year: int, n: int) -> str:
    prefix = "".join(ch for ch in practice.upper() if ch.isalpha())[:4] or "GEN"
    place = "".join(ch for ch in (office or "HQ").upper() if ch.isalpha())[:3] or "HQ"
    return f"{prefix}/{place}/{n:05d}/{year}"


# ── conflict check before a matter opens ─────────────────────────────────────

def _names(text: str | None) -> list[str]:
    """The separate names in an "other side" field ("A Ltd; B Ltd")."""
    return [n.strip() for n in (text or "").replace("\n", ";").split(";") if n.strip()]


def _covering_check(conn, check_id: str, client_name: str, opposing: str | None) -> dict:
    """The conflict check ``check_id``, provided it looked at the right names: every party on
    the other side, or the client itself when no other side is named yet."""
    from app.firm.clients import _norm

    check = one(conn, "SELECT * FROM conflict_checks WHERE check_id = %s", (check_id,))
    if check is None:
        raise FirmError(422, "Unknown conflict check")
    covered = {_norm(n) for n in check["names"]}
    for name in _names(opposing) or [client_name]:
        if _norm(name) not in covered:
            raise FirmError(422, f"The conflict check does not cover {name}; run a check that includes it")
    if check["decision"] == "conflict":
        raise FirmError(409, "The conflict check found a conflict; the matter cannot be opened")
    return check


def _cleared(check: dict | None) -> bool:
    return bool(check) and check["decision"] in ("clear", "waived")


def filing_block(conn, matter_id: str) -> str | None:
    """Why documents and email cannot be filed into this matter right now, or None."""
    row = one(conn, "SELECT status FROM matters WHERE matter_id = %s", (matter_id,))
    if row and row["status"] == "Pending" and not firm_settings.get(conn, "matters.pending_accepts_documents"):
        return "This matter is still pending. It opens once its conflict check is cleared; documents can be added after that."
    if row and row["status"] in access.FROZEN and firm_settings.get(conn, "matters.closed_read_only"):
        return f"This matter is {row['status'].lower()}, so it is read-only. Reopen it to add documents."
    return None


def abilities(conn, member_id: str | None, matter_id: str) -> dict:
    """What this person may do on this matter: the page shows controls from this, the server enforces the same.

    edit: add and change its contents. manage: change its details, team and access. lifecycle: close, reopen,
    archive (stays true on a read-only matter for those who manage it). delete: see ``delete_matter``.
    """
    own = access.matter_level(conn, member_id, matter_id, frozen_ok=True)
    now = access.matter_level(conn, member_id, matter_id)
    status = (one(conn, "SELECT status FROM matters WHERE matter_id = %s", (matter_id,)) or {}).get("status")
    holder = access.has_permission(conn, member_id, "matters.delete")
    # Risk administers matters it has no place on (walls, deleting an empty one) without reading them.
    reaches = own != "none" or access.has_permission(conn, member_id, "walls.manage")
    return {
        "level": now,
        "edit": now in ("edit", "manage"),
        "manage": now == "manage",
        "lifecycle": own == "manage",
        "read_only": own in ("edit", "manage") and now == "read",
        "access": access.manages_access(conn, member_id, matter_id),
        "delete": reaches and (holder or (status == "Pending" and own == "manage")),
    }


# ── matters ──────────────────────────────────────────────────────────────────

@guard
def create_matter(conn, actor: str | None, data: dict) -> dict:
    """Open a matter: the creator (or the named lead) leads it; access defaults to the team."""
    access.require_permission(conn, actor, "matters.create")
    title = _text(data.get("title"), "title", required=True)
    client = one(conn, "SELECT client_id, name, status FROM clients WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND client_id = %s", (data.get("client_id"),))
    if client is None:
        raise FirmError(422, "Choose an existing client (new clients go through intake and a conflict check)")
    if client["status"] != "active":
        raise FirmError(422, f"{client['name']} is {client['status']}: clear the conflict check before opening matters")
    practice = _canonical_practice(conn, _text(data.get("practice_area"), "practice_area", required=True))
    # The same person sending the same matter again within moments (a double click, a retry after a dropped
    # connection) gets the matter they already made, not a second one (F04).
    again = one(conn, """SELECT matter_id FROM matters
                         WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id)
                           AND created_by_member_id IS NOT DISTINCT FROM %s AND client_id = %s AND lower(title) = lower(%s)
                           AND lower(practice_area) = lower(%s) AND created_at > now() - interval '2 minutes'
                         ORDER BY created_at DESC LIMIT 1""", (actor, client["client_id"], title, practice))
    if again:
        return {**get_matter_brief(conn, again["matter_id"]), "replayed": True}
    # The template (if one is chosen) supplies the folder tree and starting values; what the person typed wins.
    template = None
    if data.get("template_id"):
        from app.firm import templates

        template = templates._template(conn, data["template_id"])
        if not template["active"]:
            raise FirmError(422, "That template is retired")
    # Who can see it: what was asked for, else the template's default, else the firm's.
    mode = data.get("access_mode") or (template or {}).get("access_mode") or firm_settings.get(conn, "matters.default_access")
    if mode not in access.MODES:
        raise FirmError(422, f"access_mode must be one of {', '.join(access.MODES)}")
    lead = data.get("lead_member_id") or actor
    if not lead:
        raise FirmError(422, "A matter needs a lead")
    _member(conn, lead, "lead")
    # Whoever leads must be someone who may open matters and change content (plan 29 W3; never a read-only role).
    if lead != actor and actor is not None and not (access.has_permission(conn, lead, "matters.create") and access.may_edit_content(conn, lead)):
        raise FirmError(409, "The lead must be someone who may open matters; choose another lead or lead it yourself")
    team = data.get("team") or []
    for t in team:
        # One lead, named once (F02): the lead is chosen with lead_member_id, never by a second "Lead" in the team.
        if str(t.get("role") or "").strip().lower() == "lead" and t.get("member_id") != lead:
            raise FirmError(422, "A matter has one lead: choose the lead on its own, and give everyone else another role")
        _member(conn, t.get("member_id", ""))
        if (t.get("role") or "Associate") not in ROLES:
            raise FirmError(422, f"role must be one of {', '.join(ROLES)}")
    from app.access import walls

    walled = walls.screened_from_client(conn, client["client_id"], [lead, *[t.get("member_id", "") for t in team]])
    if walled:
        raise FirmError(409, f"{', '.join(w['name'] for w in walled)} cannot be put on a matter of this client: screened by a client wall",
                        {"screened": [w["member_id"] for w in walled]})
    from app.access import opposing as opposing_walls

    opposed = opposing_walls.kept_off_client(conn, client["client_id"], [lead, *[t.get("member_id", "") for t in team]])
    if opposed:
        raise FirmError(409, f"{', '.join(sorted({w['name'] for w in opposed}))} cannot be put on a matter of this client: "
                             f"on the other side of the wall \"{opposed[0]['wall']}\"", {"screened": sorted({w["member_id"] for w in opposed})})
    opened = data.get("opened_date") or db_today(conn)
    year = int(str(opened)[:4])
    number = one(conn, "SELECT nextval('matter_number_seq') AS n")["n"]
    matter_id = f"MTR-{year}-{number:05d}"
    seq, matter_number = numbering.next_matter_number(conn, client["client_id"], year)
    code = _text(data.get("matter_code"), "matter_code", limit=40)
    if not code:
        # The firm's matter-code convention (plan 48): fixed now, in this transaction, so the team can record time at once.
        from app.ops import codes as ops_codes

        code = ops_codes.matter_code(conn, client_id=client["client_id"], practice=practice, office=data.get("office"),
                                     opened=date.fromisoformat(str(opened)[:10]), n=number, client_seq=seq,
                                     client_number=(one(conn, "SELECT client_number FROM clients WHERE client_id = %s",
                                                        (client["client_id"],)) or {}).get("client_number"))
    if one(conn, "SELECT 1 AS ok FROM matters WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id) AND lower(matter_code) = lower(%s)", (code,)):
        raise FirmError(409, f"Matter code {code} is already used")
    opposing = _text(data.get("opposing_party"), "opposing_party")
    # A matter opens only against a cleared conflict check (firm setting); until then it is Pending.
    required = firm_settings.get(conn, "matters.require_conflict_check")
    check = _covering_check(conn, data["conflict_check_id"], client["name"], opposing) if data.get("conflict_check_id") else None
    status = "Open" if _cleared(check) or not required else "Pending"
    matter_type = _text(data.get("matter_type"), "matter_type") or "General"
    profile = profile_fields.clean_values(conn, "matter", data.get("profile"), (template or {}).get("default_profile") or {},
                                          applies=matter_type, enforce_required=True)

    conn.execute(
        """INSERT INTO matters (matter_id, matter_code, title, client_id, client_name, opposing_party, practice_area,
                                matter_type, jurisdiction, court, opened_date, status, office, claim_amount,
                                legal_issues, facts, created_by_member_id, created_at, updated_at,
                                client_matter_seq, matter_number, conflict_check_id, conflict_recorded_by, conflict_recorded_at,
                                profile, template_id)
           VALUES (%(id)s, %(code)s, %(title)s, %(client_id)s, %(client_name)s, %(opp)s, %(practice)s, %(type)s,
                   %(jur)s, %(court)s, %(opened)s, %(status)s, %(office)s, %(claim)s, %(issues)s, %(facts)s,
                   %(actor)s, now(), now(),
                   %(seq)s, %(number)s, %(check)s, %(check_by)s, CASE WHEN %(check)s::text IS NULL THEN NULL ELSE now() END,
                   %(profile)s::jsonb, %(template)s)""",
        {"id": matter_id, "code": code, "title": title, "client_id": client["client_id"], "client_name": client["name"],
         "status": status, "seq": seq, "number": matter_number, "check": check["check_id"] if check else None,
         "check_by": actor if check else None, "profile": profile_fields.to_json(profile),
         "template": template["template_id"] if template else None,
         "opp": opposing, "practice": practice,
         "type": matter_type, "jur": _text(data.get("jurisdiction"), "jurisdiction"),
         "court": _text(data.get("court"), "court"), "opened": opened, "office": _text(data.get("office"), "office"),
         "claim": data.get("claim_amount"), "issues": _list(data.get("legal_issues"), "legal_issues"),
         "facts": _list(data.get("facts"), "facts"), "actor": actor},
    )
    walls.apply_to_new_matter(conn, matter_id, client["client_id"])  # a walled client's screens reach its new matters
    # The insert trigger created matter_access (open); set the chosen mode.
    conn.execute("UPDATE matter_access SET mode = %s, updated_by = %s, updated_at = now() WHERE matter_id = %s",
                 (mode, actor, matter_id))
    staff = [{"member_id": lead, "role": "Lead"}] + [t for t in team if t.get("member_id") != lead]
    for s in staff:
        conn.execute("INSERT INTO matter_members (matter_id, member_id, role_on_matter, started_at) VALUES (%s, %s, %s, %s) "
                     "ON CONFLICT DO NOTHING", (matter_id, s["member_id"], s.get("role") or "Associate", opened))
        if mode == "restricted":  # restricted is grants-only
            conn.execute(
                """INSERT INTO matter_grants (grant_id, matter_id, principal_type, principal_id, level, reason, granted_by)
                   VALUES (%s, %s, 'member', %s, %s, 'Matter team at opening', %s) ON CONFLICT DO NOTHING""",
                (new_id("GRT"), matter_id, s["member_id"], "manage" if s["role"] == "Lead" else "edit", actor))
    folders_added: list[str] = []
    if template:
        from app.firm import templates

        folders_added = templates.add_folders(conn, actor, matter_id, template["template_id"], data.get("optional_folders"))
    emit(conn, "matter.created", "matter", matter_id, actor=actor, matter_id=matter_id,
         payload={"title": title, "code": code, "number": matter_number, "status": status,
                  "template_id": template["template_id"] if template else None, "folders": len(folders_added)})
    conn.commit()
    audit.record("matter.create", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"code": code, "number": matter_number, "status": status, "client_id": client["client_id"], "mode": mode,
                         "lead": lead, "conflict_check_id": check["check_id"] if check else None})
    refresh_matter_profile(matter_id)
    if status == "Open":
        _notify_pending_time(conn, matter_id, actor)
    return get_matter_brief(conn, matter_id)


def _notify_pending_time(conn, matter_id: str, actor: str | None) -> None:
    try:
        from app.ops import time as ops_time

        ops_time.notify_on_open(conn, matter_id, actor)
    except Exception:  # noqa: BLE001 — a notification must never undo an opened matter
        conn.rollback()


def _canonical_practice(conn, typed: str) -> str:
    """A practice area is spelled once per firm (F05): "corporate", "Corporate " and "CORPORATE" are the spelling the
    firm already uses most; a genuinely new area is kept as typed, with its spaces tidied."""
    tidy = " ".join(typed.split())
    row = one(conn, """SELECT practice_area FROM matters
                       WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id)
                         AND lower(btrim(practice_area)) = lower(%s)
                       GROUP BY practice_area ORDER BY count(*) DESC, practice_area LIMIT 1""", (tidy,))
    if row:
        return row["practice_area"]
    row = one(conn, """SELECT label FROM lookup_values
                       WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id)
                         AND list_key = 'practice_area' AND active AND lower(label) = lower(%s) LIMIT 1""", (tidy,))
    return row["label"] if row else tidy


def get_matter_brief(conn, matter_id: str) -> dict:
    row = one(conn, """SELECT m.matter_id, m.matter_code, m.matter_number, m.title, m.client_id, m.client_name, m.practice_area,
                              m.matter_type, m.status, m.opened_date, m.closed_date, m.outcome, m.row_version,
                              a.mode AS access_mode, m.conflict_check_id, cc.decision AS conflict_decision, m.template_id
                       FROM matters m LEFT JOIN matter_access a USING (matter_id)
                       LEFT JOIN conflict_checks cc ON cc.check_id = m.conflict_check_id
                       WHERE m.matter_id = %s""", (matter_id,))
    return row


@guard
def update_matter(conn, actor: str | None, matter_id: str, changes: dict, row_version: int | None) -> dict:
    require_level(conn, actor, matter_id, "manage")
    before = _matter(conn, matter_id)
    # A save always says which version of the matter it was made from (F03): without that, a stale screen silently
    # overwrites someone else's change.
    if row_version is None:
        raise FirmError(428, "Reload the matter and save again: the save did not say which version it was made from",
                        {"row_version": before["row_version"]})
    check_version(before["row_version"], row_version, "matter")
    changes = dict(changes)
    # Profile fields arrive as {field: value}; only the fields named change, the rest keep their values.
    new_profile = None
    if "profile" in changes:
        applies = changes.get("matter_type") or before["matter_type"]
        new_profile = profile_fields.clean_values(conn, "matter", changes.pop("profile"), before.get("profile") or {}, applies=applies)
        if new_profile == (before.get("profile") or {}):
            new_profile = None
    unknown = set(changes) - set(EDITABLE)
    if unknown:
        raise FirmError(422, f"Cannot change {', '.join(sorted(unknown))}")
    clean: dict[str, Any] = {}
    for key, value in changes.items():
        if key in ("legal_issues", "facts"):
            clean[key] = _list(value, key)
        elif key == "status":
            if value == before["status"]:
                continue
            if value not in EDIT_STATUSES:
                raise FirmError(422, f"status must be one of {', '.join(EDIT_STATUSES)}")
            if before["status"] == "Pending":
                raise FirmError(409, "A pending matter opens once its conflict check is cleared (use Open matter)")
            if before["status"] == "Archived":
                raise FirmError(409, "An archived matter must be brought back from the archive first")
            clean[key] = value
        elif key == "title":
            clean[key] = _text(value, key, required=True)
        elif key in ("closed_date", "claim_amount"):
            clean[key] = value
        else:
            clean[key] = _text(value, key, limit=2000 if key == "outcome" else MAX_TEXT)
    if clean.get("status") == "Closed" and not (clean.get("closed_date") or before["closed_date"]):
        clean["closed_date"] = clock.today().isoformat()
    if clean.get("status") in ("Open", "On hold") and "closed_date" not in clean:
        clean["closed_date"] = None
    if not clean and new_profile is None:
        return get_matter_brief(conn, matter_id)
    sets = ", ".join([f"{k} = %({k})s" for k in clean] + (["profile = %(profile_json)s::jsonb"] if new_profile is not None else []))
    conn.execute(f"UPDATE matters SET {sets}, updated_at = now(), row_version = row_version + 1 WHERE matter_id = %(mid)s",
                 {**clean, "mid": matter_id, "profile_json": profile_fields.to_json(new_profile or {})})
    diff = {k: {"from": before.get(k), "to": v} for k, v in clean.items() if before.get(k) != v}
    if new_profile is not None:
        old_profile = before.get("profile") or {}
        for key in sorted(set(old_profile) | set(new_profile)):
            if old_profile.get(key) != new_profile.get(key):
                diff[f"profile.{key}"] = {"from": old_profile.get(key), "to": new_profile.get(key)}
    emit(conn, "matter.updated", "matter", matter_id, actor=actor, matter_id=matter_id, payload={"fields": sorted(diff)})
    conn.commit()
    audit.record("matter.update", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={k: {"from": str(v["from"]), "to": str(v["to"])} for k, v in diff.items()})
    refresh_matter_profile(matter_id)
    return get_matter_brief(conn, matter_id)


# ── closing and reopening ────────────────────────────────────────────────────

def _open_items(conn, matter_id: str) -> dict:
    deadlines = conn.execute(
        """SELECT deadline_id, title, kind, due_date, owner_member_id, (confirmed_by_member_id IS NOT NULL) AS confirmed
           FROM court_deadlines WHERE matter_id = %s AND status = 'open' ORDER BY due_date""",
        (matter_id,),
    ).fetchall()
    requests = conn.execute(
        "SELECT request_id FROM access_requests WHERE matter_id = %s AND status = 'pending'", (matter_id,),
    ).fetchall()
    return {"deadlines": [dict(d) for d in deadlines], "pending_requests": len(requests)}


@guard
def close_check(conn, actor: str | None, matter_id: str) -> dict:
    """What is still open on the matter: shown before closing it."""
    require_level(conn, actor, matter_id, "manage", frozen_ok=True)
    m = _matter(conn, matter_id)
    return {"matter_id": matter_id, "status": m["status"], **_open_items(conn, matter_id)}


@guard
def close_matter(conn, actor: str | None, matter_id: str, outcome: str, closed_date: str | None = None,
                 resolve_deadlines: bool = False, row_version: int | None = None) -> dict:
    """Resolve a matter: close it with an outcome. Open court dates must be handled first (or marked done here)."""
    require_level(conn, actor, matter_id, "manage", frozen_ok=True)
    before = _matter(conn, matter_id)
    check_version(before["row_version"], row_version, "matter")
    if before["status"] in ("Closed", "Archived"):
        raise FirmError(409, "The matter is already closed")
    if before["status"] == "Pending":
        raise FirmError(409, "A pending matter was never opened: open it first, or delete it")
    outcome = _text(outcome, "outcome", required=True, limit=2000)
    day = str(closed_date or clock.today().isoformat())
    if day < str(before.get("opened_date") or "0000-00-00"):
        raise FirmError(422, "The closing date is before the matter was opened")
    items = _open_items(conn, matter_id)
    if items["deadlines"] and not resolve_deadlines:
        raise FirmError(409, f"{len(items['deadlines'])} court date(s) are still open: complete them, or mark them done in this step",
                        {"open_deadlines": len(items["deadlines"])})
    if items["deadlines"]:
        conn.execute("UPDATE court_deadlines SET status = 'done' WHERE matter_id = %s AND status = 'open'", (matter_id,))
    conn.execute(
        "UPDATE matters SET status = 'Closed', outcome = %(o)s, closed_date = %(d)s, updated_at = now(), "
        "row_version = row_version + 1 WHERE matter_id = %(m)s",
        {"o": outcome, "d": day, "m": matter_id},
    )
    from app import records

    records.on_close(conn, matter_id)  # it now falls under its retention schedule
    emit(conn, "matter.closed", "matter", matter_id, actor=actor, matter_id=matter_id, payload={"outcome": outcome[:200]})
    conn.commit()
    audit.record("matter.close", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"outcome": outcome[:500], "closed_date": day, "deadlines_marked_done": len(items["deadlines"]) if resolve_deadlines else 0})
    refresh_matter_profile(matter_id)
    return get_matter_brief(conn, matter_id)


@guard
def reopen_matter(conn, actor: str | None, matter_id: str, reason: str) -> dict:
    """Reopen a closed matter; the reason is recorded."""
    require_level(conn, actor, matter_id, "manage", frozen_ok=True)
    before = _matter(conn, matter_id)
    if before["status"] != "Closed":
        raise FirmError(409, "Only a closed matter can be reopened")
    reason = _text(reason, "reason", required=True, limit=1000)
    conn.execute(
        "UPDATE matters SET status = 'Open', closed_date = NULL, updated_at = now(), row_version = row_version + 1 WHERE matter_id = %s",
        (matter_id,),
    )
    from app import records

    records.on_reopen(conn, matter_id)  # live again: nothing is due
    emit(conn, "matter.reopened", "matter", matter_id, actor=actor, matter_id=matter_id, payload={"reason": reason[:200]})
    conn.commit()
    audit.record("matter.reopen", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"reason": reason, "previous_outcome": str(before.get("outcome") or "")[:500]})
    refresh_matter_profile(matter_id)
    return get_matter_brief(conn, matter_id)


# ── delete ───────────────────────────────────────────────────────────────────

def delete_blockers(conn, matter_id: str) -> dict:
    """What the matter holds that must never be lost by deleting it. Empty = it can be deleted."""
    counts = one(conn, """
        SELECT (SELECT count(*) FROM documents WHERE matter_id = %(m)s) AS documents,
               (SELECT count(*) FROM arguments WHERE matter_id = %(m)s) AS arguments,
               (SELECT count(*) FROM projects WHERE matter_id = %(m)s) AS projects""", {"m": matter_id})
    return {k: v for k, v in counts.items() if v}


@guard
def delete_matter(conn, actor: str | None, matter_id: str, reason: str) -> dict:
    """Remove a matter that was created by mistake. Its number is not given to another matter.

    Who: holders of the ``matters.delete`` permission (administrators, Risk) who can see the matter; and the
    people who manage a matter that is still Pending (it was never opened, so nothing rests on it).
    Never when it holds documents (including ones in the trash), arguments or projects: such a
    matter is closed and archived instead, and its records follow the retention rules.
    """
    own = access.matter_level(conn, actor, matter_id, frozen_ok=True)
    before = one(conn, "SELECT * FROM matters WHERE matter_id = %s FOR UPDATE", (matter_id,))
    if before is None or (own == "none" and not access.has_permission(conn, actor, "walls.manage")):
        raise FirmError(404, "Matter not found or access denied")
    if not (access.has_permission(conn, actor, "matters.delete") or (before["status"] == "Pending" and own == "manage")):
        raise FirmError(403, "Only an administrator or Risk can delete a matter. A matter that is no longer needed is closed and archived.")
    reason = _text(reason, "reason", required=True, limit=1000)
    from app import records

    try:
        records.require_not_held(conn, matter_id, "deleting it")
    except records.RecordsError as exc:
        raise FirmError(exc.status, exc.detail, exc.extra) from exc
    holds = delete_blockers(conn, matter_id)
    if holds:
        said = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in holds.items())
        raise FirmError(409, f"This matter holds {said}, so it cannot be deleted. Close and archive it instead.", {"holds": holds})
    # Rows an upload or a sync left behind for documents that are gone (the matter holds none, checked above).
    conn.execute("DELETE FROM source_file_permissions WHERE source_file_id IN (SELECT source_file_id FROM source_files WHERE matter_id = %s)", (matter_id,))
    conn.execute("DELETE FROM source_files WHERE matter_id = %s", (matter_id,))
    conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (matter_id,))
    conn.execute("DELETE FROM upload_batches WHERE matter_id = %s", (matter_id,))
    conn.execute(
        """INSERT INTO matter_tombstones (matter_id, client_id, client_matter_seq, matter_number, matter_code, title, status, deleted_by, reason)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (matter_id) DO NOTHING""",
        (matter_id, before.get("client_id"), before.get("client_matter_seq"), before.get("matter_number"), before.get("matter_code"),
         before["title"], before["status"], actor, reason))
    conn.execute("DELETE FROM matters WHERE matter_id = %s", (matter_id,))  # team, grants, timeline, dates go with it
    gone = {"matter_number": before.get("matter_number"), "matter_code": before.get("matter_code"), "title": before["title"],
            "client_id": before.get("client_id"), "status": before["status"], "reason": reason}
    emit(conn, "matter.deleted", "matter", matter_id, actor=actor, payload=gone)
    conn.commit()
    audit.record("matter.delete", member_id=actor, object_type="matter", object_id=matter_id, detail=gone)
    return {"deleted": True, "matter_id": matter_id, "matter_number": before.get("matter_number")}


# ── pending -> open, closed -> archived ──────────────────────────────────────

def _status_change(conn, actor: str | None, matter_id: str, before: dict, status: str, topic: str, extra_sql: str = "",
                   detail: dict | None = None) -> dict:
    conn.execute(
        f"UPDATE matters SET status = %s{extra_sql}, updated_at = now(), row_version = row_version + 1 WHERE matter_id = %s",
        (status, matter_id),
    )
    emit(conn, topic, "matter", matter_id, actor=actor, matter_id=matter_id, payload={"from": before["status"], "to": status})
    conn.commit()
    audit.record("matter.status_changed", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"from": before["status"], "to": status, **(detail or {})})
    refresh_matter_profile(matter_id)
    return get_matter_brief(conn, matter_id)


@guard
def record_conflict_check(conn, actor: str | None, matter_id: str, check_id: str) -> dict:
    """Attach the conflict check that covers this matter's parties. It does not open the matter."""
    require_level(conn, actor, matter_id, "manage", frozen_ok=True)
    before = _matter(conn, matter_id)
    if before["status"] == "Archived":
        raise FirmError(409, "An archived matter cannot be changed")
    check = _covering_check(conn, check_id, before["client_name"] or "", before["opposing_party"])
    conn.execute(
        """UPDATE matters SET conflict_check_id = %s, conflict_recorded_by = %s, conflict_recorded_at = now(),
                              updated_at = now(), row_version = row_version + 1 WHERE matter_id = %s""",
        (check["check_id"], actor, matter_id),
    )
    emit(conn, "matter.conflict_recorded", "matter", matter_id, actor=actor, matter_id=matter_id,
         payload={"check_id": check["check_id"], "decision": check["decision"]})
    conn.commit()
    audit.record("matter.conflict_recorded", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"check_id": check["check_id"], "decision": check["decision"], "previous_check_id": before["conflict_check_id"]})
    return get_matter_brief(conn, matter_id)


@guard
def open_matter(conn, actor: str | None, matter_id: str) -> dict:
    """Pending -> Open. Needs a cleared (or waived) conflict check on record when the firm requires one."""
    require_level(conn, actor, matter_id, "manage", frozen_ok=True)
    before = _matter(conn, matter_id)
    if before["status"] != "Pending":
        raise FirmError(409, "Only a pending matter can be opened this way")
    if firm_settings.get(conn, "matters.require_conflict_check"):
        if not before["conflict_check_id"]:
            raise FirmError(409, "Record a conflict check for this matter first")
        check = _covering_check(conn, before["conflict_check_id"], before["client_name"] or "", before["opposing_party"])
        if not _cleared(check):
            raise FirmError(409, "The conflict check is waiting for a decision from Risk")
    opened = _status_change(conn, actor, matter_id, before, "Open", "matter.opened",
                            detail={"conflict_check_id": before["conflict_check_id"]})
    _notify_pending_time(conn, matter_id, actor)
    return opened


@guard
def archive_matter(conn, actor: str | None, matter_id: str) -> dict:
    """Closed -> Archived: the matter leaves everyday lists; nothing is deleted."""
    require_level(conn, actor, matter_id, "manage", frozen_ok=True)
    before = _matter(conn, matter_id)
    if before["status"] != "Closed":
        raise FirmError(409, "Only a closed matter can be archived")
    return _status_change(conn, actor, matter_id, before, "Archived", "matter.archived", extra_sql=", archived_at = now()")


@guard
def unarchive_matter(conn, actor: str | None, matter_id: str, reason: str) -> dict:
    """Archived -> Closed; the reason is recorded."""
    require_level(conn, actor, matter_id, "manage", frozen_ok=True)
    before = _matter(conn, matter_id)
    if before["status"] != "Archived":
        raise FirmError(409, "The matter is not archived")
    reason = _text(reason, "reason", required=True, limit=1000)
    return _status_change(conn, actor, matter_id, before, "Closed", "matter.unarchived", extra_sql=", archived_at = NULL",
                          detail={"reason": reason})


# ── staffing ─────────────────────────────────────────────────────────────────

@guard
def set_staff(conn, actor: str | None, matter_id: str, member_id: str, role: str, started_at: str | None,
              ended_at: str | None, access_level: str | None = None) -> dict:
    """Add someone to the matter team or change their role, access and dates (plan 29 W4).

    ``access_level`` is what this person may do on the matter: read, edit or manage (the lead always manages).
    Making someone Lead is one step: the previous lead stays on the team as Counsel, with edit access.
    Ending someone's time (``ended_at``) also ends any access granted to them by name on this matter.
    """
    require_level(conn, actor, matter_id, "manage", frozen_ok=True)
    _member(conn, member_id)
    if role not in ROLES:
        raise FirmError(422, f"role must be one of {', '.join(ROLES)}")
    if access_level is not None and access_level not in ("read", "edit", "manage"):
        raise FirmError(422, "access must be read, edit or manage")
    if role == "Lead":
        # Only someone who may change content can lead a matter (a read-only role cannot).
        if not access.may_edit_content(conn, member_id):
            raise FirmError(409, "This person's roles allow reading only, so they cannot lead a matter")
        access_level = "manage"
    if started_at and ended_at and str(ended_at) < str(started_at):
        raise FirmError(422, "ended_at is before started_at")
    if role != "Lead":
        leads = [r["member_id"] for r in conn.execute(
            "SELECT member_id FROM matter_members WHERE matter_id = %s AND lower(role_on_matter) = 'lead' "
            "AND (ended_at IS NULL OR ended_at >= current_date)", (matter_id,))]
        if leads == [member_id]:
            raise FirmError(409, "The matter needs a lead: make someone else lead first")
    if role == "Lead" and ended_at and str(ended_at) < db_today(conn):
        raise FirmError(422, "A lead's assignment cannot have ended")
    if not one(conn, "SELECT 1 AS ok FROM members WHERE member_id = %s AND active", (member_id,)):
        raise FirmError(409, "This person is deactivated and cannot be staffed on a matter")
    screened = one(conn, "SELECT 1 AS ok FROM matter_screens WHERE matter_id = %s AND member_id = %s", (matter_id, member_id))
    if screened:
        raise FirmError(409, "This person is screened from the matter and cannot be staffed on it")
    has_access_col = access._ACCESS_COL(conn) == "access"
    if role == "Lead":
        # The previous lead steps down to Counsel (one lead at a time; the handover is one action).
        conn.execute(
            f"""UPDATE matter_members SET role_on_matter = 'Counsel'{", access = 'edit'" if has_access_col else ""}
                WHERE matter_id = %s AND member_id <> %s AND lower(role_on_matter) = 'lead'""", (matter_id, member_id))
    if has_access_col:
        conn.execute(
            """INSERT INTO matter_members (matter_id, member_id, role_on_matter, started_at, ended_at, access)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (matter_id, member_id) DO UPDATE SET role_on_matter = EXCLUDED.role_on_matter,
                   started_at = EXCLUDED.started_at, ended_at = EXCLUDED.ended_at,
                   access = coalesce(EXCLUDED.access, matter_members.access)""",
            (matter_id, member_id, role, started_at, ended_at, access_level),
        )
    else:
        conn.execute(
            """INSERT INTO matter_members (matter_id, member_id, role_on_matter, started_at, ended_at)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (matter_id, member_id) DO UPDATE SET role_on_matter = EXCLUDED.role_on_matter,
                   started_at = EXCLUDED.started_at, ended_at = EXCLUDED.ended_at""",
            (matter_id, member_id, role, started_at, ended_at),
        )
    if ended_at:
        # Their place on the team ends: so does access granted to them by name on this matter.
        conn.execute(
            """UPDATE matter_grants SET expires_at = %s::date + interval '1 day'
               WHERE matter_id = %s AND principal_type = 'member' AND principal_id = %s
                 AND (expires_at IS NULL OR expires_at > %s::date + interval '1 day')""", (ended_at, matter_id, member_id, ended_at))
    emit(conn, "matter.team", "matter", matter_id, actor=actor, matter_id=matter_id,
         payload={"member_id": member_id, "role": role, "ended_at": ended_at, "access": access_level})
    conn.commit()
    audit.record("matter.team.set", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"member_id": member_id, "role": role, "started_at": started_at, "ended_at": ended_at, "access": access_level})
    return {"matter_id": matter_id, "team": team(conn, matter_id)}


@guard
def remove_staff(conn, actor: str | None, matter_id: str, member_id: str) -> dict:
    require_level(conn, actor, matter_id, "manage", frozen_ok=True)
    row = one(conn, "SELECT role_on_matter FROM matter_members WHERE matter_id = %s AND member_id = %s", (matter_id, member_id))
    if row is None:
        raise FirmError(404, "Not on the matter team")
    if (row["role_on_matter"] or "").lower() == "lead":
        raise FirmError(409, "Make someone else lead before removing the lead")
    conn.execute("DELETE FROM matter_members WHERE matter_id = %s AND member_id = %s", (matter_id, member_id))
    # Removing someone also removes access granted to them by name on this matter.
    conn.execute("UPDATE matter_grants SET expires_at = now() WHERE matter_id = %s AND principal_type = 'member' AND principal_id = %s"
                 " AND (expires_at IS NULL OR expires_at > now())", (matter_id, member_id))
    emit(conn, "matter.team", "matter", matter_id, actor=actor, matter_id=matter_id, payload={"member_id": member_id, "removed": True})
    conn.commit()
    audit.record("matter.team.remove", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"member_id": member_id})
    return {"matter_id": matter_id, "team": team(conn, matter_id)}


def team(conn, matter_id: str) -> list[dict]:
    """The team with each person's access on the matter as the server applies it (plan 29 W4)."""
    rows = conn.execute(
        f"""SELECT mm.member_id, mb.name, mb.role, mm.role_on_matter, mm.started_at, mm.ended_at, {access._ACCESS_COL(conn)} AS access,
                  (mm.ended_at IS NULL OR mm.ended_at >= current_date) AS active
           FROM matter_members mm JOIN members mb USING (member_id) WHERE mm.matter_id = %s
           ORDER BY (lower(mm.role_on_matter) = 'lead') DESC, active DESC, mb.name""", (matter_id,)).fetchall()
    out = []
    for r in rows:
        r = dict(r)
        level = access.LEVELS[access.staff_level(r["role_on_matter"], r["access"])]
        r["access"] = "read" if not access.may_edit_content(conn, r["member_id"]) else level
        out.append(r)
    return out


# ── timeline events ──────────────────────────────────────────────────────────

EVENT_KINDS = ("event", "filing", "hearing", "order", "correspondence", "meeting", "milestone")


def _event_fields(conn, matter_id: str, data: dict, partial: bool) -> dict:
    out: dict[str, Any] = {}
    if not partial or "occurred_on" in data:
        if not data.get("occurred_on"):
            raise FirmError(422, "occurred_on is required")
        out["occurred_on"] = data["occurred_on"]
    if not partial or "title" in data:
        out["title"] = _text(data.get("title"), "title", required=True)
    if "detail" in data:
        out["detail"] = _text(data.get("detail"), "detail", limit=5000) or ""
    if "kind" in data:
        if data["kind"] not in EVENT_KINDS:
            raise FirmError(422, f"kind must be one of {', '.join(EVENT_KINDS)}")
        out["kind"] = data["kind"]
    if data.get("source_document_id"):
        doc = one(conn, "SELECT matter_id FROM documents WHERE document_id = %s", (data["source_document_id"],))
        if doc is None or doc["matter_id"] != matter_id:
            raise FirmError(422, "The source document must belong to this matter")
        out["source_document_id"] = data["source_document_id"]
    return out


@guard
def add_event(conn, actor: str | None, matter_id: str, data: dict) -> dict:
    require_level(conn, actor, matter_id, "edit")
    fields = _event_fields(conn, matter_id, data, partial=False)
    event_id = new_id("EVT")
    cols = ["event_id", "matter_id", "created_by", *fields]
    conn.execute(f"INSERT INTO matter_events ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
                 (event_id, matter_id, actor, *fields.values()))
    emit(conn, "matter.timeline", "matter_event", event_id, actor=actor, matter_id=matter_id, payload={"title": fields["title"]})
    conn.commit()
    audit.record("matter.event.add", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"event_id": event_id, "title": fields["title"], "occurred_on": str(fields["occurred_on"])})
    return one(conn, "SELECT * FROM matter_events WHERE event_id = %s", (event_id,))


@guard
def update_event(conn, actor: str | None, matter_id: str, event_id: str, data: dict, row_version: int | None) -> dict:
    require_level(conn, actor, matter_id, "edit")
    row = one(conn, "SELECT * FROM matter_events WHERE event_id = %s AND matter_id = %s", (event_id, matter_id))
    if row is None:
        raise FirmError(404, "Timeline entry not found")
    check_version(row["row_version"], row_version, "timeline entry")
    fields = _event_fields(conn, matter_id, data, partial=True)
    if fields:
        sets = ", ".join(f"{k} = %({k})s" for k in fields)
        conn.execute(f"UPDATE matter_events SET {sets}, updated_at = now(), row_version = row_version + 1 WHERE event_id = %(eid)s",
                     {**fields, "eid": event_id})
        emit(conn, "matter.timeline", "matter_event", event_id, actor=actor, matter_id=matter_id, payload={"updated": sorted(fields)})
        conn.commit()
        audit.record("matter.event.update", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                     detail={"event_id": event_id, "fields": sorted(fields)})
    return one(conn, "SELECT * FROM matter_events WHERE event_id = %s", (event_id,))


@guard
def delete_event(conn, actor: str | None, matter_id: str, event_id: str) -> None:
    require_level(conn, actor, matter_id, "edit")
    row = one(conn, "DELETE FROM matter_events WHERE event_id = %s AND matter_id = %s RETURNING title", (event_id, matter_id))
    if row is None:
        raise FirmError(404, "Timeline entry not found")
    emit(conn, "matter.timeline", "matter_event", event_id, actor=actor, matter_id=matter_id, payload={"deleted": True})
    conn.commit()
    audit.record("matter.event.delete", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"event_id": event_id, "title": row["title"]})


# ── arguments ────────────────────────────────────────────────────────────────

POSITIONS = ("claimant", "respondent", "applicant", "defendant", "our client", "opposing party", "court")


def _argument_fields(data: dict, partial: bool) -> dict:
    out: dict[str, Any] = {}
    for key, required, limit in (("issue", True, 500), ("position", False, 100), ("argument", True, 20000), ("outcome", False, 2000)):
        if not partial or key in data:
            value = _text(data.get(key), key, required=required and not partial, limit=limit)
            if required and partial and key in data and not value:
                raise FirmError(422, f"{key} is required")
            out[key] = value
    if "supporting_documents" in data:
        out["supporting_documents"] = _list(data.get("supporting_documents"), "supporting_documents")
    return out


@guard
def add_argument(conn, actor: str | None, matter_id: str, data: dict) -> dict:
    require_level(conn, actor, matter_id, "edit")
    fields = _argument_fields(data, partial=False)
    if fields.get("supporting_documents"):
        _check_docs(conn, matter_id, fields["supporting_documents"])
    arg_id = new_id("ARG")
    cols = ["argument_id", "matter_id", "author_member_id", "created_at", "updated_at", *fields]
    conn.execute(f"INSERT INTO arguments ({', '.join(cols)}) VALUES (%s, %s, %s, now(), now(){', %s' * len(fields)})",
                 (arg_id, matter_id, actor, *fields.values()))
    emit(conn, "matter.arguments", "argument", arg_id, actor=actor, matter_id=matter_id, payload={"issue": fields["issue"]})
    conn.commit()
    audit.record("matter.argument.add", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"argument_id": arg_id, "issue": fields["issue"]})
    return one(conn, "SELECT * FROM arguments WHERE argument_id = %s", (arg_id,))


def _check_docs(conn, matter_id: str, doc_ids: list[str]) -> None:
    found = {r["document_id"] for r in conn.execute(
        "SELECT document_id FROM documents WHERE document_id = ANY(%s) AND matter_id = %s", (doc_ids, matter_id))}
    missing = [d for d in doc_ids if d not in found]
    if missing:
        raise FirmError(422, f"Supporting documents must belong to this matter: {', '.join(missing)}")


@guard
def update_argument(conn, actor: str | None, matter_id: str, argument_id: str, data: dict, row_version: int | None) -> dict:
    require_level(conn, actor, matter_id, "edit")
    row = one(conn, "SELECT * FROM arguments WHERE argument_id = %s AND matter_id = %s", (argument_id, matter_id))
    if row is None:
        raise FirmError(404, "Argument not found")
    check_version(row["row_version"], row_version, "argument")
    fields = _argument_fields(data, partial=True)
    if fields.get("supporting_documents"):
        _check_docs(conn, matter_id, fields["supporting_documents"])
    if fields:
        sets = ", ".join(f"{k} = %({k})s" for k in fields)
        conn.execute(f"UPDATE arguments SET {sets}, updated_at = now(), row_version = row_version + 1 WHERE argument_id = %(aid)s",
                     {**fields, "aid": argument_id})
        emit(conn, "matter.arguments", "argument", argument_id, actor=actor, matter_id=matter_id, payload={"updated": sorted(fields)})
        conn.commit()
        audit.record("matter.argument.update", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                     detail={"argument_id": argument_id, "fields": sorted(fields)})
    return one(conn, "SELECT * FROM arguments WHERE argument_id = %s", (argument_id,))


@guard
def delete_argument(conn, actor: str | None, matter_id: str, argument_id: str) -> None:
    require_level(conn, actor, matter_id, "edit")
    row = one(conn, "DELETE FROM arguments WHERE argument_id = %s AND matter_id = %s RETURNING issue", (argument_id, matter_id))
    if row is None:
        raise FirmError(404, "Argument not found")
    emit(conn, "matter.arguments", "argument", argument_id, actor=actor, matter_id=matter_id, payload={"deleted": True})
    conn.commit()
    audit.record("matter.argument.delete", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"argument_id": argument_id, "issue": row["issue"]})


# ── related matters ──────────────────────────────────────────────────────────

RELATIONS = ("related", "follow_up_to", "parallel_proceeding", "appeal_of", "same_transaction", "precedent_for")


@guard
def link_matters(conn, actor: str | None, matter_id: str, related_id: str, relation: str, note: str) -> dict:
    """Link two matters (plan 29, owner decision Q3): the person manages this matter and can open the other.

    A link never reveals a matter: the Related list shows it only to people who can open both, and the other
    matter's news says a matter was linked without naming it.
    """
    if matter_id == related_id:
        raise FirmError(422, "A matter cannot be related to itself")
    if relation not in RELATIONS:
        raise FirmError(422, f"relation must be one of {', '.join(RELATIONS)}")
    require_level(conn, actor, matter_id, "manage")
    try:
        require_level(conn, actor, related_id, "read", frozen_ok=True)
    except (access.AccessError, FirmError) as exc:
        raise FirmError(404, "Matter not found or access denied") from exc
    a, b = sorted((matter_id, related_id))
    conn.execute(
        """INSERT INTO matter_links (matter_id, related_matter_id, relation, note, created_by) VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (matter_id, related_matter_id) DO UPDATE SET relation = EXCLUDED.relation, note = EXCLUDED.note""",
        (a, b, relation, _text(note, "note", limit=1000) or "", actor),
    )
    emit(conn, "matter.related", "matter", matter_id, actor=actor, matter_id=matter_id, payload={"linked": related_id})
    # The other matter hears that a matter was linked, not which (its readers may not be able to open this one).
    emit(conn, "matter.related", "matter", related_id, actor=actor, matter_id=related_id, payload={"linked_from_elsewhere": True})
    conn.commit()
    audit.record("matter.link", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"related_matter_id": related_id, "relation": relation})
    return {"matter_id": matter_id, "related_matter_id": related_id, "relation": relation}


def related_suggestions(conn, actor: str | None, *, client_id: str | None = None, opposing_party: str | None = None,
                        title: str | None = None, exclude: str | None = None, limit: int = 8) -> list[dict]:
    """Matters that may belong with this one (plan 29 W3), for intake and for the Related tab.

    Only matters the person can open are considered (the matter ACL, which already keeps walls, screens and hidden
    matters out, and this firm only), and never one already linked to ``exclude``. Each comes with why it is suggested.
    """
    from app.api.acl import ACL_CLAUSE

    words = [w for w in re.findall(r"[a-z0-9]{4,}", (title or "").lower()) if w not in _STOP][:6]
    opposing = (opposing_party or "").strip()
    params: dict[str, Any] = {"member_id": actor, "client": client_id, "opp": f"%{opposing}%" if len(opposing) >= 3 else None,
                              "exclude": exclude, "words": words or None, "limit": max(1, min(limit, 20))}
    rows = conn.execute(f"""
        SELECT m.matter_id, m.matter_number, m.matter_code, m.title, m.client_name, m.status, m.opposing_party,
               (m.client_id = %(client)s) AS same_client,
               (%(opp)s::text IS NOT NULL AND (m.opposing_party ILIKE %(opp)s OR m.title ILIKE %(opp)s)) AS same_side,
               (SELECT count(*) FROM unnest(coalesce(%(words)s::text[], '{{}}')) w WHERE lower(m.title) LIKE '%%' || w || '%%') AS shared_words
        FROM matters m LEFT JOIN permissions p ON p.matter_id = m.matter_id
        WHERE {ACL_CLAUSE}
          AND m.matter_id IS DISTINCT FROM %(exclude)s
          AND NOT EXISTS (SELECT 1 FROM matter_links l WHERE %(exclude)s::text IS NOT NULL
                          AND ((l.matter_id = %(exclude)s AND l.related_matter_id = m.matter_id)
                            OR (l.related_matter_id = %(exclude)s AND l.matter_id = m.matter_id)))
          AND ((m.client_id = %(client)s)
               OR (%(opp)s::text IS NOT NULL AND (m.opposing_party ILIKE %(opp)s OR m.title ILIKE %(opp)s))
               OR (%(words)s::text[] IS NOT NULL AND EXISTS (SELECT 1 FROM unnest(%(words)s::text[]) w WHERE lower(m.title) LIKE '%%' || w || '%%')))
        ORDER BY (m.client_id = %(client)s) DESC NULLS LAST, 4 DESC, m.opened_date DESC NULLS LAST
        LIMIT %(limit)s""", params).fetchall()
    out = []
    for r in rows:
        why = []
        if r["same_client"]:
            why.append("same client")
        if r["same_side"]:
            why.append("same other side")
        if r["shared_words"]:
            why.append("similar title")
        out.append({k: r[k] for k in ("matter_id", "matter_number", "matter_code", "title", "client_name", "status")} | {"why": ", ".join(why)})
    out.sort(key=lambda x: (-(("same client" in x["why"]) * 2 + ("same other side" in x["why"]) * 2 + ("similar title" in x["why"]))))
    return out


_STOP = {"matter", "matters", "limited", "private", "against", "with", "from", "this", "that", "advice", "general", "review"}


@guard
def unlink_matters(conn, actor: str | None, matter_id: str, related_id: str) -> None:
    """Undo a link: the same right as making one (manage this matter)."""
    require_level(conn, actor, matter_id, "manage")
    a, b = sorted((matter_id, related_id))
    row = one(conn, "DELETE FROM matter_links WHERE matter_id = %s AND related_matter_id = %s RETURNING relation", (a, b))
    if row is None:
        raise FirmError(404, "These matters are not linked")
    emit(conn, "matter.related", "matter", matter_id, actor=actor, matter_id=matter_id, payload={"unlinked": related_id})
    conn.commit()
    audit.record("matter.unlink", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"related_matter_id": related_id})


# ── notes ────────────────────────────────────────────────────────────────────

def notes(conn, actor: str | None, matter_id: str) -> list[dict]:
    """What the team wants the next person to know. Anyone who can read the matter reads them; pinned ones first."""
    require_level(conn, actor, matter_id, "read", frozen_ok=True)
    rows = conn.execute(
        """SELECT n.note_id, n.text, n.pinned, n.author_member_id, mb.name AS author_name, n.created_at, n.updated_at
           FROM matter_notes n LEFT JOIN members mb ON mb.member_id = n.author_member_id
           WHERE n.matter_id = %s ORDER BY n.pinned DESC, n.created_at DESC""", (matter_id,)).fetchall()
    manages = access.matter_level(conn, actor, matter_id) == "manage"
    return [{**dict(r), "mine": r["author_member_id"] == actor and actor is not None,
             "can_change": actor is None or manages or (r["author_member_id"] == actor and access.matter_level(conn, actor, matter_id) == "edit")} for r in rows]


def _note_text(text: Any) -> str:
    text = (text or "").strip() if isinstance(text, str) else ""
    if not text or len(text) > 5000:
        raise FirmError(422, "Write the note (at most 5000 characters)")
    return text


@guard
def add_note(conn, actor: str | None, matter_id: str, text: str, pinned: bool = False) -> dict:
    require_level(conn, actor, matter_id, "edit")
    note_id = new_id("MNOTE")
    conn.execute("INSERT INTO matter_notes (note_id, matter_id, text, pinned, author_member_id) VALUES (%s, %s, %s, %s, %s)",
                 (note_id, matter_id, _note_text(text), bool(pinned), actor))
    emit(conn, "matter.note", "matter", matter_id, actor=actor, matter_id=matter_id, payload={"note_id": note_id})
    conn.commit()
    audit.record("matter.note.add", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id, detail={"note_id": note_id})
    return next(n for n in notes(conn, actor, matter_id) if n["note_id"] == note_id)


def _own_note(conn, actor: str | None, matter_id: str, note_id: str) -> dict:
    level = require_level(conn, actor, matter_id, "edit")
    row = one(conn, "SELECT * FROM matter_notes WHERE note_id = %s AND matter_id = %s", (note_id, matter_id))
    if row is None:
        raise FirmError(404, "Note not found")
    if actor is not None and level != "manage" and row["author_member_id"] != actor:
        raise FirmError(403, "Only the person who wrote a note, or someone who manages the matter, can change it")
    return row


@guard
def update_note(conn, actor: str | None, matter_id: str, note_id: str, changes: dict) -> dict:
    row = _own_note(conn, actor, matter_id, note_id)
    text = _note_text(changes["text"]) if "text" in changes else row["text"]
    pinned = bool(changes["pinned"]) if "pinned" in changes else row["pinned"]
    conn.execute("UPDATE matter_notes SET text = %s, pinned = %s, updated_at = now() WHERE note_id = %s", (text, pinned, note_id))
    emit(conn, "matter.note", "matter", matter_id, actor=actor, matter_id=matter_id, payload={"note_id": note_id})
    conn.commit()
    audit.record("matter.note.edit", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id, detail={"note_id": note_id})
    return next(n for n in notes(conn, actor, matter_id) if n["note_id"] == note_id)


@guard
def delete_note(conn, actor: str | None, matter_id: str, note_id: str) -> None:
    row = _own_note(conn, actor, matter_id, note_id)
    conn.execute("DELETE FROM matter_notes WHERE note_id = %s", (note_id,))
    emit(conn, "matter.note", "matter", matter_id, actor=actor, matter_id=matter_id, payload={"note_id": note_id, "removed": True})
    conn.commit()
    audit.record("matter.note.delete", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"note_id": note_id, "text": row["text"][:500]})

