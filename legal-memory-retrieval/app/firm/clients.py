"""Client intake with conflict checks.

1. Someone who may take on clients runs a conflict check on the names involved (the
   prospective client, its group companies, the other side).
2. The check searches every client (name, aliases, subsidiaries) and every matter's
   opposing party — across the whole firm, walls included, because a conflict hidden
   behind a wall is still a conflict. The requester sees hits on matters they can see;
   hits on matters they cannot see say only that one exists and to ask Risk. Risk sees all.
3. A check with no hits is clear. A check with hits waits for Risk (conflicts.decide):
   clear, conflict or waived.
4. The client is created against the check: active once it is clear/waived, prospective
   while it waits, declined on a conflict.
"""
from __future__ import annotations

import json
import re
from typing import Any

from app import access
from app.audit import events as audit
from app.firm import FirmError, emit, guard, new_id, one

SIMILARITY = 0.45
DECISIONS = ("clear", "conflict", "waived")
MAX_NAMES = 12


def _norm(name: str) -> str:
    """Company names compared without legal-form noise."""
    text = re.sub(r"[^\w\s&]", " ", name.lower())
    text = re.sub(r"\b(private|pvt|limited|ltd|llp|llc|inc|plc|corporation|corp|company|co|gmbh|sa|ag|bv|the)\b", " ", text)
    return " ".join(text.split())


def _search(conn, name: str, for_matter_id: str | None = None) -> list[dict]:
    q, nq = name.lower().strip(), _norm(name)
    if len(nq) < 2:
        return []
    hits: list[dict] = []
    for r in conn.execute(
        """SELECT client_id, name, status,
                  greatest(similarity(lower(name), %(q)s), similarity(lower(name), %(nq)s),
                           coalesce((SELECT max(greatest(similarity(lower(a), %(q)s), similarity(lower(a), %(nq)s)))
                                     FROM unnest(aliases || subsidiaries) a), 0)) AS score
           FROM clients
           WHERE lower(name) %% %(nq)s OR lower(name) LIKE '%%' || %(nq)s || '%%'
              OR EXISTS (SELECT 1 FROM unnest(aliases || subsidiaries) a
                         WHERE lower(a) %% %(nq)s OR lower(a) LIKE '%%' || %(nq)s || '%%')
           ORDER BY score DESC LIMIT 10""", {"q": q, "nq": nq}):
        if r["score"] >= SIMILARITY or nq in _norm(r["name"]):
            hits.append({"kind": "existing_client", "query": name, "client_id": r["client_id"], "name": r["name"],
                         "status": r["status"], "score": round(float(r["score"]), 2)})
    for r in conn.execute(
        """SELECT m.matter_id, m.matter_code, m.title, m.opposing_party, m.client_name, m.status,
                  similarity(lower(m.opposing_party), %(nq)s) AS score
           FROM matters m
           WHERE m.opposing_party IS NOT NULL
             AND m.matter_id IS DISTINCT FROM %(self)s  -- the matter being checked is not a conflict with itself
             AND (lower(m.opposing_party) %% %(nq)s OR lower(m.opposing_party) LIKE '%%' || %(nq)s || '%%')
           ORDER BY score DESC LIMIT 20""", {"nq": nq, "self": for_matter_id}):
        if r["score"] >= SIMILARITY or nq in _norm(r["opposing_party"]):
            hits.append({"kind": "adverse_party", "query": name, "matter_id": r["matter_id"], "matter_code": r["matter_code"],
                         "title": r["title"], "opposing_party": r["opposing_party"], "client_name": r["client_name"],
                         "status": r["status"], "score": round(float(r["score"]), 2)})
    return hits


def _view(conn, member_id: str | None, check: dict) -> dict:
    """The check as this member may see it: hits on matters they cannot see are redacted."""
    full = member_id is None or access.has_permission(conn, member_id, "conflicts.decide")
    results = []
    for h in check["results"] or []:
        if h["kind"] == "adverse_party" and not full and not access.can_see_matter(conn, member_id, h["matter_id"]):
            results.append({"kind": "adverse_party", "query": h["query"], "redacted": True,
                            "note": "A matter you cannot see involves this name as the other side — ask Risk."})
        else:
            results.append(h)
    out = {k: check[k] for k in ("check_id", "names", "purpose", "requested_by", "requested_at", "decision",
                                 "decided_by", "decided_at", "notes")}
    out["results"] = results
    out["status"] = check["decision"] or "awaiting_risk"
    who = conn.execute("SELECT name FROM members WHERE member_id = %s", (check["requested_by"],)).fetchone() if check["requested_by"] else None
    out["requested_by_name"] = who["name"] if who else None
    return out


def _may_request(conn, member_id: str | None) -> None:
    if member_id is None:
        return
    if not (access.has_permission(conn, member_id, "clients.create") or access.has_permission(conn, member_id, "conflicts.decide")):
        raise FirmError(403, "Only people who take on clients (or Risk) can run conflict checks")


@guard
def run_check(conn, actor: str | None, names: list[str], purpose: str = "", for_matter_id: str | None = None) -> dict:
    """Search the firm for the names. ``for_matter_id``: the check is for that (pending) matter, whose own
    "other side" must not count as a hit against itself."""
    _may_request(conn, actor)
    if for_matter_id is not None and one(conn, "SELECT 1 AS ok FROM matters WHERE matter_id = %s", (for_matter_id,)) is None:
        raise FirmError(422, "Unknown matter")
    clean = [n.strip() for n in names if isinstance(n, str) and n.strip()]
    if not clean or len(clean) > MAX_NAMES:
        raise FirmError(422, f"Give between 1 and {MAX_NAMES} names")
    results = [h for n in clean for h in _search(conn, n, for_matter_id)]
    check_id = new_id("CHK")
    decision = None if results else "clear"
    conn.execute(
        """INSERT INTO conflict_checks (check_id, names, purpose, requested_by, results, decision, decided_at, notes)
           VALUES (%s, %s, %s, %s, %s::jsonb, %s, CASE WHEN %s::text IS NULL THEN NULL ELSE now() END, %s)""",
        (check_id, clean, (purpose or "")[:500], actor, json.dumps(results, default=str), decision, decision,
         "No matches in clients or opposing parties" if decision else ""),
    )
    emit(conn, "conflict.checked", "conflict_check", check_id, actor=actor, payload={"hits": len(results), "decision": decision})
    conn.commit()
    audit.record("conflict.check", member_id=actor, object_type="conflict_check", object_id=check_id,
                 matter_id=for_matter_id, detail={"names": clean, "hits": len(results), "decision": decision})
    return _view(conn, actor, one(conn, "SELECT * FROM conflict_checks WHERE check_id = %s", (check_id,)))


@guard
def get_check(conn, actor: str | None, check_id: str) -> dict:
    row = one(conn, "SELECT * FROM conflict_checks WHERE check_id = %s", (check_id,))
    if row is None or (actor is not None and row["requested_by"] != actor
                       and not access.has_permission(conn, actor, "conflicts.decide")):
        raise FirmError(404, "Conflict check not found")
    return _view(conn, actor, row)


@guard
def list_checks(conn, actor: str | None, scope: str = "mine") -> list[dict]:
    if scope == "to_decide":
        access.require_permission(conn, actor, "conflicts.decide")
        rows = conn.execute("SELECT * FROM conflict_checks WHERE decision IS NULL ORDER BY requested_at").fetchall()
    else:
        rows = conn.execute("SELECT * FROM conflict_checks WHERE requested_by IS NOT DISTINCT FROM %s "
                            "ORDER BY requested_at DESC LIMIT 50", (actor,)).fetchall()
    return [_view(conn, actor, r) for r in rows]


@guard
def decide(conn, actor: str | None, check_id: str, decision: str, notes: str = "") -> dict:
    access.require_permission(conn, actor, "conflicts.decide")
    if decision not in DECISIONS:
        raise FirmError(422, f"decision must be one of {', '.join(DECISIONS)}")
    if decision in ("conflict", "waived") and not (notes or "").strip():
        raise FirmError(422, "Record why (notes) when declaring or waiving a conflict")
    row = one(conn, "SELECT * FROM conflict_checks WHERE check_id = %s FOR UPDATE", (check_id,))
    if row is None:
        raise FirmError(404, "Conflict check not found")
    conn.execute("UPDATE conflict_checks SET decision = %s, decided_by = %s, decided_at = now(), notes = %s WHERE check_id = %s",
                 (decision, actor, (notes or "")[:2000], check_id))
    status = "declined" if decision == "conflict" else "active"
    for c in conn.execute("UPDATE clients SET status = %s WHERE intake_check_id = %s RETURNING client_id", (status, check_id)).fetchall():
        emit(conn, "client.updated", "client", c["client_id"], actor=actor, payload={"status": status})
    emit(conn, "conflict.decided", "conflict_check", check_id, actor=actor, payload={"decision": decision})
    conn.commit()
    audit.record("conflict.decide", member_id=actor, object_type="conflict_check", object_id=check_id,
                 detail={"decision": decision, "from": row["decision"], "notes": notes})
    return _view(conn, actor, one(conn, "SELECT * FROM conflict_checks WHERE check_id = %s", (check_id,)))


@guard
def create_client(conn, actor: str | None, data: dict) -> dict:
    """A new client, opened against a conflict check that covered its name."""
    access.require_permission(conn, actor, "clients.create")
    name = (data.get("name") or "").strip()
    if not name or len(name) > 300:
        raise FirmError(422, "name is required (at most 300 characters)")
    check = one(conn, "SELECT * FROM conflict_checks WHERE check_id = %s", (data.get("check_id"),))
    if check is None:
        raise FirmError(422, "Run a conflict check on the client's name first")
    if _norm(name) not in {_norm(n) for n in check["names"]}:
        raise FirmError(422, "The conflict check does not cover this name; run a check that includes it")
    if check["decision"] == "conflict":
        raise FirmError(409, "The conflict check found a conflict; the client cannot be taken on")
    if one(conn, "SELECT 1 AS ok FROM clients WHERE lower(name) = lower(%s) AND merged_into IS NULL", (name,)):
        raise FirmError(409, f"{name} is already a client")
    # The same client entered a second time under a slightly different name is the usual way a firm ends up with
    # two files for one client: say so, and go on only when the person confirms they are different clients.
    if not data.get("confirm_not_duplicate"):
        from app.firm import client_extras

        tax = str((data.get("profile") or {}).get("tax_id") or (data.get("profile") or {}).get("registration_number") or "")
        twins = [t for t in client_extras.similar(conn, None, name, tax) if t["certain"]]
        if twins:
            raise FirmError(409, f"This looks like an existing client: {twins[0]['name']} ({twins[0]['why']}). "
                                 "Use that client, or confirm that this is a different one.", {"similar": twins})
    # The key carries the client's running number (CLI-00903 is client 00903). The sequence makes
    # it safe when two people take on clients at the same moment; a key already used by an older
    # record is skipped.
    while True:
        # The id is a database key (one sequence for every firm); the running number is the firm's own.
        client_id = f"CLI-{one(conn, 'SELECT nextval(%s) AS n', ('client_id_seq',))['n']:05d}"
        if not one(conn, "SELECT 1 AS ok FROM clients WHERE client_id = %s", (client_id,)):
            break
    seq = one(conn, "SELECT next_firm_number('client') AS n")["n"]
    status = "active" if check["decision"] in ("clear", "waived") else "prospective"
    from app.firm import profile_fields

    profile = profile_fields.clean_values(conn, "client", data.get("profile"), enforce_required=True)

    def lst(key: str) -> list[str]:
        return [str(x).strip() for x in (data.get(key) or []) if str(x).strip()][:30]

    conn.execute(
        """INSERT INTO clients (client_id, client_seq, name, industry, size, headquarters, locations, subsidiaries,
                                preferred_lawyer_ids, aliases, status, intake_check_id, created_by_member_id, created_at, profile)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, '{}', %s, %s, %s, %s, now(), %s::jsonb)""",
        (client_id, seq, name, (data.get("industry") or "")[:100] or None, (data.get("size") or "")[:50] or None,
         (data.get("headquarters") or "")[:100] or None, lst("locations"), lst("subsidiaries"), lst("aliases"),
         status, check["check_id"], actor, profile_fields.to_json(profile)),
    )
    from app.firm import numbering

    client_number = numbering.assign_client_number(conn, client_id)
    emit(conn, "client.created", "client", client_id, actor=actor, payload={"name": name, "status": status, "number": client_number})
    conn.commit()
    audit.record("client.create", member_id=actor, object_type="client", object_id=client_id,
                 detail={"name": name, "number": client_number, "status": status, "check_id": check["check_id"]})
    return one(conn, "SELECT client_id, client_number, name, industry, headquarters, status, intake_check_id FROM clients "
                     "WHERE client_id = %s", (client_id,))


# ── keeping a client up to date ──────────────────────────────────────────────

CHANGEABLE_STATUS = ("active", "on_hold", "inactive")
NOTE_KINDS = ("prefers", "avoid", "terms")


def _client(conn, client_id: str) -> dict:
    row = one(conn, "SELECT * FROM clients WHERE client_id = %s", (client_id,))
    if row is None:
        raise FirmError(404, "Client not found")
    return row


def _short_list(value: Any, field: str) -> list[str]:
    if not isinstance(value, list):
        raise FirmError(422, f"{field} must be a list")
    return [str(x).strip()[:200] for x in value if str(x).strip()][:30]


@guard
def update_client(conn, actor: str | None, client_id: str, data: dict) -> dict:
    """Edit a client's details, or put it on hold / make it inactive (not while it has open matters)."""
    access.require_permission(conn, actor, "clients.create")
    before = _client(conn, client_id)
    clean: dict[str, Any] = {}
    for key in ("industry", "size", "headquarters"):
        if key in data:
            clean[key] = (str(data[key] or "").strip()[:100]) or None
    for key in ("aliases", "locations", "subsidiaries"):
        if key in data:
            clean[key] = _short_list(data[key], key)
    if "name" in data:
        name = str(data["name"] or "").strip()
        if not name or len(name) > 300:
            raise FirmError(422, "name is required (at most 300 characters)")
        if one(conn, "SELECT 1 AS ok FROM clients WHERE lower(name) = lower(%s) AND client_id <> %s", (name, client_id)):
            raise FirmError(409, f"{name} is already a client")
        clean["name"] = name
    if "status" in data and data["status"] != before["status"]:
        status = data["status"]
        if status not in CHANGEABLE_STATUS:
            raise FirmError(422, f"status must be one of {', '.join(CHANGEABLE_STATUS)}")
        if before["status"] in ("prospective", "declined"):
            raise FirmError(409, "This client is still going through intake; its conflict check decides its status")
        if status == "inactive":
            n = one(conn, "SELECT count(*) AS n FROM matters WHERE client_id = %s AND status IN ('Pending', 'Open', 'On hold')", (client_id,))["n"]
            if n:
                raise FirmError(409, f"{n} matter(s) for this client are still open: close them first", {"open_matters": n})
        clean["status"] = status
    new_profile = None
    if "profile" in data:
        from app.firm import profile_fields

        new_profile = profile_fields.clean_values(conn, "client", data["profile"], before.get("profile") or {})
        if new_profile == (before.get("profile") or {}):
            new_profile = None
    if not clean and new_profile is None:
        return _client(conn, client_id)
    sets = ", ".join([f"{k} = %({k})s" for k in clean] + (["profile = %(profile_json)s::jsonb"] if new_profile is not None else []))
    conn.execute(f"UPDATE clients SET {sets} WHERE client_id = %(cid)s",
                 {**clean, "cid": client_id, "profile_json": json.dumps(new_profile or {}, default=str)})
    if "name" in clean:  # matters carry the client's name for lists and search
        conn.execute("UPDATE matters SET client_name = %s WHERE client_id = %s", (clean["name"], client_id))
    changed = {k: {"from": str(before.get(k)), "to": str(v)} for k, v in clean.items() if before.get(k) != v}
    if new_profile is not None:
        old_profile = before.get("profile") or {}
        for key in sorted(set(old_profile) | set(new_profile)):
            if old_profile.get(key) != new_profile.get(key):
                changed[f"profile.{key}"] = {"from": str(old_profile.get(key)), "to": str(new_profile.get(key))}
    emit(conn, "client.updated", "client", client_id, actor=actor, payload={"fields": sorted(changed)})
    conn.commit()
    audit.record("client.update", member_id=actor, object_type="client", object_id=client_id, detail=changed)
    return _client(conn, client_id)


def _may_note(conn, actor: str | None, client_id: str) -> bool:
    if actor is None:
        return False
    if access.has_permission(conn, actor, "clients.create"):
        return True
    return bool(one(
        conn,
        "SELECT 1 AS ok FROM matter_members mm JOIN matters m USING (matter_id) WHERE m.client_id = %s AND mm.member_id = %s",
        (client_id, actor),
    ))


@guard
def add_client_note(conn, actor: str | None, client_id: str, kind: str, text: str, source_matter_id: str | None = None) -> dict:
    """A note about how the client likes to work, traceable to the matter it came from."""
    _client(conn, client_id)
    if not _may_note(conn, actor, client_id):
        raise FirmError(403, "Only partners and people staffed on this client's matters can add notes")
    if kind not in NOTE_KINDS:
        raise FirmError(422, f"kind must be one of {', '.join(NOTE_KINDS)}")
    text = (text or "").strip()
    if not text or len(text) > 2000:
        raise FirmError(422, "Write the note (at most 2000 characters)")
    if source_matter_id and not one(conn, "SELECT 1 AS ok FROM matters WHERE matter_id = %s AND client_id = %s", (source_matter_id, client_id)):
        raise FirmError(422, "That matter does not belong to this client")
    note_id = new_id("NOTE")
    conn.execute(
        "INSERT INTO client_notes (note_id, client_id, kind, text, source_matter_id, author_member_id) VALUES (%s, %s, %s, %s, %s, %s)",
        (note_id, client_id, kind, text, source_matter_id, actor),
    )
    emit(conn, "client.note", "client", client_id, actor=actor, payload={"kind": kind})
    conn.commit()
    audit.record("client.note.add", member_id=actor, object_type="client", object_id=client_id, detail={"kind": kind, "note_id": note_id})
    return one(conn, "SELECT note_id, client_id, kind, text, source_matter_id, author_member_id, created_at FROM client_notes WHERE note_id = %s", (note_id,))


@guard
def delete_client_note(conn, actor: str | None, client_id: str, note_id: str) -> None:
    row = one(conn, "SELECT * FROM client_notes WHERE note_id = %s AND client_id = %s", (note_id, client_id))
    if row is None:
        raise FirmError(404, "Note not found")
    if row["author_member_id"] != actor and not access.has_permission(conn, actor, "clients.create"):
        raise FirmError(403, "Only the author or a partner can remove a note")
    conn.execute("DELETE FROM client_notes WHERE note_id = %s", (note_id,))
    emit(conn, "client.note", "client", client_id, actor=actor, payload={"removed": True})
    conn.commit()
    audit.record("client.note.delete", member_id=actor, object_type="client", object_id=client_id, detail={"note_id": note_id})
