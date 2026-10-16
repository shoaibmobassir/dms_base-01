"""More of what a client record needs (plan 23, pile 1): the group it belongs to, the people to talk to, a
warning before the same client is entered twice, and merging two records into one.

Merging is the one with consequences. Everything that pointed at the record going away (matters, documents,
notes, walls, contacts, child entities) is pointed at the one that stays; the old name becomes an alias and the
old number keeps finding the client. Matter numbers are not rewritten: a number people have quoted for years
must keep meaning the same matter.
"""
from __future__ import annotations

import re
from typing import Any

from app import access
from app.audit import events as audit
from app.firm import FirmError, emit, guard, new_id, one

PERMISSION = "clients.create"
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SUFFIXES = re.compile(r"\b(private|pvt|limited|ltd|llp|llc|inc|incorporated|corp|corporation|co|company|plc|gmbh|sa|ag|bv|the)\b\.?", re.I)


def _key(name: str) -> str:
    """A name without the words that differ between two entries of the same client (Ltd, Pvt, punctuation)."""
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", _SUFFIXES.sub(" ", (name or "").lower())).split())


def _client(conn, client_id: str) -> dict:
    row = one(conn, "SELECT * FROM clients WHERE client_id = %s", (client_id,))
    if row is None:
        raise FirmError(404, "Client not found")
    return row


def _may_edit(conn, actor: str | None) -> None:
    access.require_permission(conn, actor, PERMISSION)


# ── near-duplicates ──────────────────────────────────────────────────────────

@guard
def similar(conn, actor: str | None, name: str = "", tax_id: str = "", exclude: str | None = None) -> list[dict]:
    """Clients that look like the same client: the same name once "Ltd", "Pvt" and punctuation are set aside, a
    close spelling, an alias, or the same tax or registration number. For the "is this client already here?" check."""
    if actor is not None and not (access.has_permission(conn, actor, PERMISSION) or access.has_permission(conn, actor, "matters.create")):
        raise FirmError(403, "Requires the 'clients.create' permission")
    name, tax = (name or "").strip(), re.sub(r"\s+", "", (tax_id or "")).upper()
    if len(name) < 2 and len(tax) < 4:
        return []
    key = _key(name)
    rows = conn.execute(
        """SELECT client_id, client_number, name, status, aliases, profile,
                  similarity(lower(name), lower(%(name)s)) AS score
           FROM clients
           WHERE merged_into IS NULL AND client_id IS DISTINCT FROM %(exclude)s
             AND ((%(name)s <> '' AND (similarity(lower(name), lower(%(name)s)) >= 0.4 OR lower(%(name)s) = ANY(SELECT lower(a) FROM unnest(aliases) a)))
                  OR (%(tax)s <> '' AND (upper(regexp_replace(coalesce(profile->>'tax_id', ''), '\\s+', '', 'g')) = %(tax)s
                                         OR upper(regexp_replace(coalesce(profile->>'registration_number', ''), '\\s+', '', 'g')) = %(tax)s)))
           ORDER BY score DESC LIMIT 25""", {"name": name, "tax": tax, "exclude": exclude}).fetchall()
    out = []
    for r in rows:
        profile = r["profile"] or {}
        same_tax = bool(tax) and tax in {re.sub(r"\s+", "", str(profile.get(k) or "")).upper() for k in ("tax_id", "registration_number")}
        same_name = bool(key) and (_key(r["name"]) == key or key in {_key(a) for a in (r["aliases"] or [])})
        if not (same_tax or same_name or float(r["score"]) >= 0.55):
            continue
        out.append({"client_id": r["client_id"], "client_number": r["client_number"], "name": r["name"], "status": r["status"],
                    "why": "the same tax or registration number" if same_tax else "the same name" if same_name else "a similar name",
                    "certain": same_tax or same_name})
    return sorted(out, key=lambda x: not x["certain"])[:10]


# ── group ────────────────────────────────────────────────────────────────────

@guard
def set_parent(conn, actor: str | None, client_id: str, parent_id: str | None) -> dict:
    """Say which client this one belongs to (its group), or that it stands alone."""
    _may_edit(conn, actor)
    client = _client(conn, client_id)
    if parent_id:
        parent = _client(conn, parent_id)
        if parent_id == client_id:
            raise FirmError(422, "A client cannot be its own group")
        if parent["merged_into"]:
            raise FirmError(409, "That client record was merged into another; choose the one it was merged into")
        # No loops: the parent must not already sit under this client.
        seen, at = {client_id}, parent
        while at and at["parent_client_id"]:
            if at["parent_client_id"] in seen:
                raise FirmError(409, f"{parent['name']} already belongs to {client['name']}; that would make a loop")
            seen.add(at["client_id"])
            at = one(conn, "SELECT client_id, parent_client_id FROM clients WHERE client_id = %s", (at["parent_client_id"],))
    conn.execute("UPDATE clients SET parent_client_id = %s WHERE client_id = %s", (parent_id or None, client_id))
    emit(conn, "client.updated", "client", client_id, actor=actor, payload={"parent_client_id": parent_id})
    conn.commit()
    audit.record("client.group", member_id=actor, object_type="client", object_id=client_id,
                 detail={"from": client["parent_client_id"], "to": parent_id or None})
    return group(conn, client_id)


def group(conn, client_id: str) -> dict:
    """The client's place in its group: the parent, and the entities under it."""
    row = _client(conn, client_id)
    parent = one(conn, "SELECT client_id, client_number, name, status FROM clients WHERE client_id = %s", (row["parent_client_id"],)) if row["parent_client_id"] else None
    children = [dict(r) for r in conn.execute(
        """SELECT c.client_id, c.client_number, c.name, c.status,
                  (SELECT count(*) FROM matters m WHERE m.client_id = c.client_id) AS matters
           FROM clients c WHERE c.parent_client_id = %s AND c.merged_into IS NULL ORDER BY c.name""", (client_id,)).fetchall()]
    return {"client_id": client_id, "parent": parent, "children": children}


# ── contacts ─────────────────────────────────────────────────────────────────

def contacts(conn, client_id: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT contact_id, name, title, email, phone, notes, is_primary, created_at FROM client_contacts WHERE client_id = %s ORDER BY is_primary DESC, lower(name)",
        (client_id,)).fetchall()]


def _clean_contact(data: dict, current: dict | None = None) -> dict:
    cur = current or {}

    def text(key: str, limit: int) -> str:
        return " ".join(str(data.get(key, cur.get(key, "")) or "").split())[:limit]
    name = text("name", 200)
    if not name:
        raise FirmError(422, "A contact needs a name")
    email = text("email", 200).lower()
    if email and not _EMAIL.match(email):
        raise FirmError(422, "That does not look like an email address")
    notes = str(data.get("notes", cur.get("notes", "")) or "").strip()[:1000]
    return {"name": name, "title": text("title", 200), "email": email, "phone": text("phone", 60), "notes": notes,
            "is_primary": bool(data.get("is_primary", cur.get("is_primary", False)))}


@guard
def save_contact(conn, actor: str | None, client_id: str, data: dict, contact_id: str | None = None) -> list[dict]:
    _may_edit(conn, actor)
    _client(conn, client_id)
    current = one(conn, "SELECT * FROM client_contacts WHERE contact_id = %s AND client_id = %s", (contact_id, client_id)) if contact_id else None
    if contact_id and current is None:
        raise FirmError(404, "Contact not found")
    c = _clean_contact(data, current)
    if c["is_primary"]:
        conn.execute("UPDATE client_contacts SET is_primary = false WHERE client_id = %s AND contact_id IS DISTINCT FROM %s", (client_id, contact_id))
    cid = contact_id or new_id("CON")
    conn.execute(
        """INSERT INTO client_contacts (contact_id, client_id, name, title, email, phone, notes, is_primary, created_by)
           VALUES (%(id)s, %(client)s, %(name)s, %(title)s, %(email)s, %(phone)s, %(notes)s, %(is_primary)s, %(by)s)
           ON CONFLICT (contact_id) DO UPDATE SET name = EXCLUDED.name, title = EXCLUDED.title, email = EXCLUDED.email, phone = EXCLUDED.phone,
               notes = EXCLUDED.notes, is_primary = EXCLUDED.is_primary, updated_at = now()""",
        {**c, "id": cid, "client": client_id, "by": actor})
    emit(conn, "client.updated", "client", client_id, actor=actor, payload={"contact": cid})
    conn.commit()
    audit.record("client.contact.save", member_id=actor, object_type="client", object_id=client_id, detail={"contact_id": cid, "name": c["name"]})
    return contacts(conn, client_id)


@guard
def delete_contact(conn, actor: str | None, client_id: str, contact_id: str) -> list[dict]:
    _may_edit(conn, actor)
    gone = conn.execute("DELETE FROM client_contacts WHERE contact_id = %s AND client_id = %s RETURNING name", (contact_id, client_id)).fetchone()
    if gone is None:
        raise FirmError(404, "Contact not found")
    emit(conn, "client.updated", "client", client_id, actor=actor, payload={"contact": contact_id, "removed": True})
    conn.commit()
    audit.record("client.contact.delete", member_id=actor, object_type="client", object_id=client_id, detail={"contact_id": contact_id, "name": gone["name"]})
    return contacts(conn, client_id)


# ── merge ────────────────────────────────────────────────────────────────────

def _tables_with_client(conn) -> list[str]:
    """Every table that carries a client_id (found from the database, so a table added later is not missed)."""
    return [r["table_name"] for r in conn.execute(
        """SELECT c.table_name FROM information_schema.columns c JOIN information_schema.tables t USING (table_schema, table_name)
           WHERE c.table_schema = current_schema() AND c.column_name = 'client_id' AND t.table_type = 'BASE TABLE'
             AND c.table_name NOT IN ('clients', 'client_number_aliases', 'client_screens') ORDER BY 1""").fetchall()]


@guard
def merge_plan(conn, actor: str | None, from_id: str, into_id: str) -> dict:
    """What merging would move. Changes nothing."""
    _may_edit(conn, actor)
    if from_id == into_id:
        raise FirmError(422, "Choose two different client records")
    source, target = _client(conn, from_id), _client(conn, into_id)
    for row, label in ((source, "The record to merge"), (target, "The record to keep")):
        if row["merged_into"]:
            raise FirmError(409, f"{label} was already merged into another")
    from app.access import opposing

    wall = opposing.between_clients(conn, from_id, into_id)
    if wall:
        raise FirmError(409, f"These two clients are on opposite sides of the wall \"{wall['name']}\" and cannot be made one")
    counts = {t: conn.execute(f"SELECT count(*) AS n FROM {t} WHERE client_id = %s", (from_id,)).fetchone()["n"] for t in _tables_with_client(conn)}
    walls = conn.execute("SELECT count(*) AS n FROM client_screens WHERE client_id = %s", (from_id,)).fetchone()["n"]
    return {"from": {"client_id": from_id, "client_number": source["client_number"], "name": source["name"]},
            "into": {"client_id": into_id, "client_number": target["client_number"], "name": target["name"]},
            "moves": {**{k: v for k, v in counts.items() if v}, **({"client_screens": walls} if walls else {})},
            "children": conn.execute("SELECT count(*) AS n FROM clients WHERE parent_client_id = %s", (from_id,)).fetchone()["n"]}


@guard
def merge(conn, actor: str | None, from_id: str, into_id: str, reason: str) -> dict:
    """Make one client of two. Everything of the first becomes the second's; the first record stays as a marker
    that says where it went, and its name and number keep finding the client."""
    plan = merge_plan(conn, actor, from_id, into_id)
    why = (reason or "").strip()
    if len(why) < 3:
        raise FirmError(422, "Say why these two records are the same client")
    source = one(conn, "SELECT * FROM clients WHERE client_id = %s FOR UPDATE", (from_id,))
    target = one(conn, "SELECT * FROM clients WHERE client_id = %s FOR UPDATE", (into_id,))
    # A matter's running number is unique within its client, so the matters coming across take the next free
    # running numbers of the client that stays. The matter number people quote is not touched.
    conn.execute(
        """UPDATE matters m SET client_id = %(into)s, client_matter_seq = base.n + moved.pos
           FROM (SELECT matter_id, row_number() OVER (ORDER BY client_matter_seq NULLS LAST, matter_id) AS pos FROM matters WHERE client_id = %(from)s) moved,
                (SELECT greatest((SELECT coalesce(max(client_matter_seq), 0) FROM matters WHERE client_id = %(into)s),
                                 (SELECT coalesce(max(client_matter_seq), 0) FROM matter_tombstones WHERE client_id = %(into)s)) AS n) base
           WHERE m.matter_id = moved.matter_id""", {"into": into_id, "from": from_id})
    for table in _tables_with_client(conn):
        if table != "matters":
            conn.execute(f"UPDATE {table} SET client_id = %s WHERE client_id = %s", (into_id, from_id))
    conn.execute("UPDATE matters SET client_name = %s WHERE client_id = %s", (target["name"], into_id))
    # A wall on either record covers the merged client: screens move, and reach the matters that came across.
    conn.execute("""INSERT INTO client_screens (client_id, member_id, reason, created_by, created_at)
                    SELECT %s, member_id, reason, created_by, created_at FROM client_screens WHERE client_id = %s
                    ON CONFLICT (client_id, member_id) DO NOTHING""", (into_id, from_id))
    conn.execute("DELETE FROM client_screens WHERE client_id = %s", (from_id,))
    from app.access import opposing

    opposing.client_merged(conn, from_id, into_id)
    conn.execute("""INSERT INTO matter_screens (matter_id, member_id, reason, created_by, via_client)
                    SELECT m.matter_id, s.member_id, left('Client wall: ' || s.reason, 500), s.created_by, true
                    FROM client_screens s JOIN matters m ON m.client_id = s.client_id WHERE s.client_id = %s
                    ON CONFLICT (matter_id, member_id) DO NOTHING""", (into_id,))
    conn.execute("UPDATE clients SET parent_client_id = %s WHERE parent_client_id = %s AND client_id <> %s", (into_id, from_id, into_id))
    aliases = list(dict.fromkeys([*(target["aliases"] or []), source["name"], *(source["aliases"] or [])]))
    aliases = [a for a in aliases if a and a.lower() != target["name"].lower()][:60]
    subsidiaries = list(dict.fromkeys([*(target["subsidiaries"] or []), *(source["subsidiaries"] or [])]))[:60]
    profile = {**(source["profile"] or {}), **{k: v for k, v in (target["profile"] or {}).items() if v not in (None, "", [])}}
    import json

    conn.execute("UPDATE clients SET aliases = %s, subsidiaries = %s, profile = %s::jsonb WHERE client_id = %s",
                 (aliases, subsidiaries, json.dumps(profile, default=str), into_id))
    if source["client_number"]:
        conn.execute("INSERT INTO client_number_aliases (client_number, client_id, from_client) VALUES (%s, %s, %s) ON CONFLICT (firm_id, client_number) DO UPDATE SET client_id = EXCLUDED.client_id",
                     (source["client_number"], into_id, from_id))
    conn.execute("UPDATE client_number_aliases SET client_id = %s WHERE client_id = %s", (into_id, from_id))
    conn.execute("UPDATE clients SET merged_into = %s, merged_at = now(), merged_by = %s, status = 'inactive', parent_client_id = NULL WHERE client_id = %s",
                 (into_id, actor, from_id))
    emit(conn, "client.updated", "client", into_id, actor=actor, payload={"merged_from": from_id})
    conn.commit()
    audit.record("client.merge", member_id=actor, object_type="client", object_id=into_id,
                 detail={"from": plan["from"], "into": plan["into"], "moved": plan["moves"], "reason": why[:1000]})
    return {"merged": True, "into": plan["into"], "from": plan["from"], "moved": plan["moves"]}


def resolve_number(conn, number: str) -> str | None:
    """The client a number means today: its own, or the client a merged record's number now belongs to."""
    row = one(conn, """SELECT client_id FROM clients WHERE client_number = %(n)s AND merged_into IS NULL
                       UNION ALL SELECT client_id FROM client_number_aliases WHERE client_number = %(n)s LIMIT 1""", {"n": (number or "").strip()})
    return row["client_id"] if row else None


def extras(conn, client_id: str) -> dict[str, Any]:
    """What the client page shows beyond the record itself."""
    row = _client(conn, client_id)
    into = one(conn, "SELECT client_id, client_number, name FROM clients WHERE client_id = %s", (row["merged_into"],)) if row["merged_into"] else None
    return {"group": group(conn, client_id), "contacts": contacts(conn, client_id), "merged_into": into,
            "former_numbers": [r["client_number"] for r in conn.execute(
                "SELECT client_number FROM client_number_aliases WHERE client_id = %s ORDER BY 1", (client_id,)).fetchall()]}
