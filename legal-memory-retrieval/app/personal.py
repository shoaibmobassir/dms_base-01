"""What is a person's own: recently opened, favourites, saved searches; and the links between related
documents (plan 21, S10).

None of this grants access. Every list is read through the same access rules as the rest of the system,
so a favourite or a recent entry for something the person can no longer open simply stops showing.
"""
from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from app.api.acl import ACL_CLAUSE, doc_read
from app.db.connection import connect

log = logging.getLogger(__name__)

RECENT_TYPES = ("document", "matter")
FAVOURITE_TYPES = ("document",)          # matters use pins ("My matters"), which predate this
SEARCH_KINDS = ("documents", "matters", "search")
KEEP_RECENTS = 200

# How a link reads from the other document's side.
RELATIONS = {
    "related": "related",
    "supersedes": "superseded_by",
    "superseded_by": "supersedes",
    "attachment_of": "has_attachment",
    "has_attachment": "attachment_of",
    "translation_of": "translation_of",
    "reply_to": "replied_by",
    "replied_by": "reply_to",
    "exhibit_to": "has_exhibit",
    "has_exhibit": "exhibit_to",
}
RELATION_LABELS = {
    "related": "Related to", "supersedes": "Supersedes", "superseded_by": "Superseded by",
    "attachment_of": "Attachment of", "has_attachment": "Has attachment", "translation_of": "Translation of",
    "reply_to": "Reply to", "replied_by": "Replied to by", "exhibit_to": "Exhibit to", "has_exhibit": "Has exhibit",
}


class PersonalError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _me(member_id: str | None) -> str:
    if not member_id:
        raise PersonalError(400, "Sign in first")
    return member_id


def _rows(conn, sql: str, params: dict) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


_DOC_COLUMNS = """d.document_id, d.doc_number, d.title, d.document_type, d.status, d.doc_date, d.mime_type, d.matter_id,
                  m.matter_number, m.title AS matter_title, d.home_kind"""
_DOC_FROM = """documents d LEFT JOIN permissions p ON p.matter_id = d.matter_id LEFT JOIN matters m ON m.matter_id = d.matter_id"""


def _readable_document(conn, member_id: str | None, document_id: str) -> dict:
    row = conn.execute(
        f"SELECT d.document_id, d.title, d.matter_id FROM {_DOC_FROM} WHERE d.document_id = %(id)s AND d.archived_at IS NULL AND {doc_read('d')}",
        {"id": document_id, "member_id": member_id}).fetchone()
    if row is None:
        raise PersonalError(404, "Document not found or access denied")
    return dict(row)


# ── recently opened ──────────────────────────────────────────────────────────

def touch(member_id: str | None, object_type: str, object_id: str) -> None:
    """Remember that this person just opened this. Never fails the request it is called from."""
    if not member_id or object_type not in RECENT_TYPES or not object_id:
        return
    try:
        with connect() as conn:
            conn.execute(
                """INSERT INTO member_recents (member_id, object_type, object_id) VALUES (%s, %s, %s)
                   ON CONFLICT (member_id, object_type, object_id) DO UPDATE SET last_at = now(), hits = member_recents.hits + 1""",
                (member_id, object_type, object_id))
            # Keep the list short: drop what fell off the end.
            conn.execute(
                """DELETE FROM member_recents r WHERE r.member_id = %(m)s AND r.object_type = %(t)s AND r.last_at <
                       (SELECT min(last_at) FROM (SELECT last_at FROM member_recents WHERE member_id = %(m)s AND object_type = %(t)s
                                                  ORDER BY last_at DESC LIMIT %(keep)s) kept)""",
                {"m": member_id, "t": object_type, "keep": KEEP_RECENTS})
            conn.commit()
    except Exception:  # noqa: BLE001 - a convenience list must never break opening a document
        log.warning("could not record a recent %s for %s", object_type, member_id, exc_info=True)


def recents(conn, member_id: str | None, object_type: str = "document", limit: int = 20) -> list[dict]:
    me = _me(member_id)
    if object_type not in RECENT_TYPES:
        raise PersonalError(422, f"type must be one of {', '.join(RECENT_TYPES)}")
    params = {"member_id": me, "limit": max(1, min(int(limit), 100))}
    if object_type == "matter":
        return _rows(conn, f"""
            SELECT m.matter_id, m.matter_number, m.matter_code, m.title, m.client_name, m.status, r.last_at
            FROM member_recents r JOIN matters m ON m.matter_id = r.object_id
            LEFT JOIN permissions p ON p.matter_id = m.matter_id
            WHERE r.member_id = %(member_id)s AND r.object_type = 'matter' AND {ACL_CLAUSE}
            ORDER BY r.last_at DESC LIMIT %(limit)s""", params)
    return _rows(conn, f"""
        SELECT {_DOC_COLUMNS}, r.last_at,
               EXISTS (SELECT 1 FROM member_favourites f WHERE f.member_id = %(member_id)s AND f.object_type = 'document'
                                                           AND f.object_id = d.document_id) AS is_favourite
        FROM member_recents r JOIN documents d ON d.document_id = r.object_id
        LEFT JOIN permissions p ON p.matter_id = d.matter_id LEFT JOIN matters m ON m.matter_id = d.matter_id
        WHERE r.member_id = %(member_id)s AND r.object_type = 'document' AND d.archived_at IS NULL AND {doc_read('d')}
        ORDER BY r.last_at DESC LIMIT %(limit)s""", params)


# ── favourites ───────────────────────────────────────────────────────────────

def favourites(conn, member_id: str | None, limit: int = 200) -> list[dict]:
    me = _me(member_id)
    return _rows(conn, f"""
        SELECT {_DOC_COLUMNS}, f.created_at AS favourited_at, true AS is_favourite
        FROM member_favourites f JOIN documents d ON d.document_id = f.object_id
        LEFT JOIN permissions p ON p.matter_id = d.matter_id LEFT JOIN matters m ON m.matter_id = d.matter_id
        WHERE f.member_id = %(member_id)s AND f.object_type = 'document' AND d.archived_at IS NULL AND {doc_read('d')}
        ORDER BY f.created_at DESC LIMIT %(limit)s""", {"member_id": me, "limit": max(1, min(int(limit), 500))})


def set_favourite(conn, member_id: str | None, object_type: str, object_id: str, on: bool) -> dict:
    me = _me(member_id)
    if object_type not in FAVOURITE_TYPES:
        raise PersonalError(422, f"type must be one of {', '.join(FAVOURITE_TYPES)}")
    if on:
        _readable_document(conn, me, object_id)  # a favourite is only ever something the person can open
        conn.execute("INSERT INTO member_favourites (member_id, object_type, object_id) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                     (me, object_type, object_id))
    else:
        conn.execute("DELETE FROM member_favourites WHERE member_id = %s AND object_type = %s AND object_id = %s", (me, object_type, object_id))
    conn.commit()
    return {"object_type": object_type, "object_id": object_id, "is_favourite": on}


# ── saved searches ───────────────────────────────────────────────────────────

def _clean_search(name: Any, kind: Any, params: Any) -> tuple[str, str, dict]:
    name = " ".join(str(name or "").split())
    if not 1 <= len(name) <= 80:
        raise PersonalError(422, "Give the search a name of up to 80 characters")
    if kind not in SEARCH_KINDS:
        raise PersonalError(422, f"kind must be one of {', '.join(SEARCH_KINDS)}")
    if not isinstance(params, dict):
        raise PersonalError(422, "params must be an object")
    kept = {str(k)[:60]: v for k, v in params.items() if v not in (None, "", [], {}) and isinstance(v, (str, int, float, bool, list))}
    if len(json.dumps(kept)) > 4000:
        raise PersonalError(422, "This search is too large to save")
    return name, kind, kept


def saved_searches(conn, member_id: str | None, kind: str | None = None) -> list[dict]:
    """The person's own searches, then the ones colleagues shared with the firm."""
    me = _me(member_id)
    return _rows(conn, """
        SELECT s.search_id, s.name, s.kind, s.params, s.shared, s.created_at, s.member_id = %(me)s AS mine, mb.name AS owner_name
        FROM saved_searches s JOIN members mb ON mb.member_id = s.member_id
        WHERE (s.member_id = %(me)s OR s.shared) AND (%(kind)s::text IS NULL OR s.kind = %(kind)s)
        ORDER BY (s.member_id = %(me)s) DESC, lower(s.name)""", {"me": me, "kind": kind})


def save_search(conn, member_id: str | None, name: Any, kind: Any, params: Any, shared: bool = False) -> dict:
    me = _me(member_id)
    name, kind, kept = _clean_search(name, kind, params)
    if conn.execute("SELECT 1 FROM saved_searches WHERE member_id = %s AND kind = %s AND lower(name) = lower(%s)", (me, kind, name)).fetchone():
        raise PersonalError(409, f"You already have a saved search called “{name}”")
    sid = "SRCH-" + uuid.uuid4().hex[:12].upper()
    conn.execute("INSERT INTO saved_searches (search_id, member_id, name, kind, params, shared) VALUES (%s, %s, %s, %s, %s::jsonb, %s)",
                 (sid, me, name, kind, json.dumps(kept), bool(shared)))
    conn.commit()
    return next(s for s in saved_searches(conn, me) if s["search_id"] == sid)


def _own_search(conn, me: str, search_id: str) -> dict:
    row = conn.execute("SELECT * FROM saved_searches WHERE search_id = %s", (search_id,)).fetchone()
    if row is None or (row["member_id"] != me and not row["shared"]):
        raise PersonalError(404, "Saved search not found")
    if row["member_id"] != me:
        raise PersonalError(403, "Only the person who saved this search can change it")
    return dict(row)


def update_search(conn, member_id: str | None, search_id: str, changes: dict) -> dict:
    me = _me(member_id)
    row = _own_search(conn, me, search_id)
    name, kind, kept = _clean_search(changes.get("name", row["name"]), row["kind"], changes.get("params", row["params"]))
    if name.lower() != row["name"].lower() and conn.execute(
            "SELECT 1 FROM saved_searches WHERE member_id = %s AND kind = %s AND lower(name) = lower(%s)", (me, kind, name)).fetchone():
        raise PersonalError(409, f"You already have a saved search called “{name}”")
    conn.execute("UPDATE saved_searches SET name = %s, params = %s::jsonb, shared = %s WHERE search_id = %s",
                 (name, json.dumps(kept), bool(changes.get("shared", row["shared"])), search_id))
    conn.commit()
    return next(s for s in saved_searches(conn, me) if s["search_id"] == search_id)


def delete_search(conn, member_id: str | None, search_id: str) -> None:
    me = _me(member_id)
    _own_search(conn, me, search_id)
    conn.execute("DELETE FROM saved_searches WHERE search_id = %s", (search_id,))
    conn.commit()


# ── related documents ────────────────────────────────────────────────────────

def related(conn, member_id: str | None, document_id: str) -> list[dict]:
    """Documents linked to this one, in either direction, that the reader may open."""
    _readable_document(conn, member_id, document_id)
    rows = _rows(conn, f"""
        SELECT x.relation, x.note, x.created_at, x.outgoing, {_DOC_COLUMNS}
        FROM (SELECT related_document_id AS other, relation, note, created_at, true AS outgoing FROM document_relations WHERE document_id = %(id)s
              UNION ALL
              SELECT document_id, relation, note, created_at, false FROM document_relations WHERE related_document_id = %(id)s) x
        JOIN documents d ON d.document_id = x.other
        LEFT JOIN permissions p ON p.matter_id = d.matter_id LEFT JOIN matters m ON m.matter_id = d.matter_id
        WHERE d.archived_at IS NULL AND {doc_read('d')}
        ORDER BY x.created_at DESC""", {"id": document_id, "member_id": member_id})
    for r in rows:
        r["relation"] = r["relation"] if r.pop("outgoing") else RELATIONS.get(r["relation"], "related")
        r["relation_label"] = RELATION_LABELS.get(r["relation"], "Related to")
    return rows


def relate(conn, member_id: str | None, document_id: str, other_id: str, relation: str = "related", note: str = "") -> list[dict]:
    """Link two documents. Needs edit access to this one and read access to the other."""
    from app import access
    from app.audit import events as audit

    me = _me(member_id)
    if relation not in RELATIONS:
        raise PersonalError(422, f"relation must be one of {', '.join(RELATIONS)}")
    if document_id == other_id:
        raise PersonalError(422, "A document cannot be related to itself")
    doc = _readable_document(conn, me, document_id)
    _readable_document(conn, me, other_id)
    if access.document_access(conn, me, document_id)["level"] not in ("edit", "manage"):
        raise PersonalError(403, "You can read this document but not change what it is linked to")
    exists = conn.execute(
        """SELECT 1 FROM document_relations WHERE (document_id = %(a)s AND related_document_id = %(b)s)
                                              OR (document_id = %(b)s AND related_document_id = %(a)s)""",
        {"a": document_id, "b": other_id}).fetchone()
    if exists:
        raise PersonalError(409, "These two documents are already linked")
    conn.execute("INSERT INTO document_relations (document_id, related_document_id, relation, note, created_by) VALUES (%s, %s, %s, %s, %s)",
                 (document_id, other_id, relation, (note or "").strip()[:500], me))
    conn.commit()
    audit.record("document.relate", member_id=me, object_type="document", object_id=document_id, matter_id=doc["matter_id"],
                 detail={"related_document_id": other_id, "relation": relation})
    return related(conn, me, document_id)


def unrelate(conn, member_id: str | None, document_id: str, other_id: str) -> list[dict]:
    from app import access
    from app.audit import events as audit

    me = _me(member_id)
    doc = _readable_document(conn, me, document_id)
    if access.document_access(conn, me, document_id)["level"] not in ("edit", "manage"):
        raise PersonalError(403, "You can read this document but not change what it is linked to")
    gone = conn.execute(
        """DELETE FROM document_relations WHERE (document_id = %(a)s AND related_document_id = %(b)s)
                                             OR (document_id = %(b)s AND related_document_id = %(a)s) RETURNING 1""",
        {"a": document_id, "b": other_id}).fetchone()
    if gone is None:
        raise PersonalError(404, "These two documents are not linked")
    conn.commit()
    audit.record("document.unrelate", member_id=me, object_type="document", object_id=document_id, matter_id=doc["matter_id"],
                 detail={"related_document_id": other_id})
    return related(conn, me, document_id)
