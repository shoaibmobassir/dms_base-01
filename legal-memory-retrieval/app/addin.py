"""What the Outlook add-in needs (plan 25, part C): where a message is filed, where it should go, and filing it.

Suggestions are suggestions. They come from what the firm already filed (the same conversation, the same people) and
from the person's recent matters, never from a model; the person always chooses (plan 23: an automatic file on a
predicted matter is how similar client names leak). Every matter offered is one the person can add documents to now.
"""
from __future__ import annotations

import base64
import binascii
from typing import Any

from app import access
from app.api.acl import ACL_CLAUSE, doc_read
from app.audit import events as audit
from app.config import settings
from app.mail.parse import base_subject, parse_eml

MAX_SUGGESTIONS = 8


class AddinError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _norm_id(message_id: str | None) -> str | None:
    value = (message_id or "").strip().strip("<>").strip().lower()
    return value or None


def _can_file(conn, member_id: str | None, matter_id: str) -> bool:
    from app.firm.matters import filing_block

    level = access.matter_level(conn, member_id, matter_id)
    return access.LEVELS.index(level) >= access.LEVELS.index("edit") and not filing_block(conn, matter_id)


def _matter_card(conn, matter_id: str) -> dict:
    row = conn.execute("SELECT matter_id, matter_number, matter_code, title, client_name, status FROM matters WHERE matter_id = %s",
                       (matter_id,)).fetchone()
    return dict(row) if row else {"matter_id": matter_id}


def filed_in(conn, member_id: str | None, message_id: str | None) -> list[dict]:
    """The matters this message is already filed in, among those the person can see (a wall hides the rest)."""
    mid = _norm_id(message_id)
    if not mid:
        return []
    rows = conn.execute(
        f"""SELECT e.matter_id, e.document_id, d.doc_number, e.filed_at, m.name AS filed_by_name
            FROM emails e JOIN documents d USING (document_id) LEFT JOIN members m ON m.member_id = e.filed_by
            LEFT JOIN permissions p ON p.matter_id = d.matter_id
            WHERE lower(e.message_id) = %(mid)s AND d.archived_at IS NULL AND {ACL_CLAUSE} AND {doc_read('d')}
            ORDER BY e.filed_at""",
        {"mid": mid, "member_id": member_id}).fetchall()
    return [{**_matter_card(conn, r["matter_id"]), "document_id": r["document_id"], "doc_number": r["doc_number"],
             "filed_at": r["filed_at"], "filed_by_name": r["filed_by_name"]} for r in rows]


def suggest(conn, member_id: str | None, *, message_id: str | None, subject: str | None, people: list[str]) -> dict[str, Any]:
    """Where this message probably belongs, with the reason for each, best first."""
    already = filed_in(conn, member_id, message_id)
    taken = {a["matter_id"] for a in already}
    picks: dict[str, dict] = {}

    def offer(matter_id: str, reason: str, weight: float) -> None:
        if matter_id in taken or not _can_file(conn, member_id, matter_id):
            return
        cur = picks.get(matter_id)
        if cur is None or weight > cur["weight"]:
            picks[matter_id] = {**_matter_card(conn, matter_id), "reason": reason, "weight": weight}

    params: dict[str, Any] = {"member_id": member_id}
    base = base_subject(subject).strip()
    if base:
        params["subject"] = base.lower()
        for r in conn.execute(
            f"""SELECT d.matter_id, count(*) AS n FROM emails e JOIN documents d USING (document_id)
                LEFT JOIN permissions p ON p.matter_id = d.matter_id
                WHERE lower(e.base_subject) = %(subject)s AND d.archived_at IS NULL AND {ACL_CLAUSE}
                GROUP BY d.matter_id ORDER BY n DESC LIMIT 5""", params).fetchall():
            offer(r["matter_id"], "Same conversation filed here", 3 + min(r["n"], 5) / 10)
    addresses = sorted({p.strip().lower() for p in people if p and "@" in p})
    if addresses:
        params["people"] = addresses
        for r in conn.execute(
            f"""SELECT d.matter_id, count(*) AS n FROM emails e JOIN documents d USING (document_id)
                LEFT JOIN permissions p ON p.matter_id = d.matter_id
                WHERE e.people && %(people)s::text[] AND d.archived_at IS NULL AND {ACL_CLAUSE}
                GROUP BY d.matter_id ORDER BY n DESC LIMIT 5""", params).fetchall():
            offer(r["matter_id"], f"{r['n']} {'message' if r['n'] == 1 else 'messages'} with these people filed here", 2 + min(r["n"], 20) / 40)
    for r in conn.execute(
        f"""SELECT r.object_id AS matter_id FROM member_recents r LEFT JOIN permissions p ON p.matter_id = r.object_id
            WHERE r.member_id = %(member_id)s AND r.object_type = 'matter' AND {ACL_CLAUSE}
            ORDER BY r.last_at DESC LIMIT 6""", params).fetchall():
        offer(r["matter_id"], "You opened it recently", 1)
    for r in conn.execute(
        """SELECT matter_id FROM matter_members WHERE member_id = %(member_id)s AND (ended_at IS NULL OR ended_at > now())
           ORDER BY started_at DESC NULLS LAST LIMIT 6""", params).fetchall():
        offer(r["matter_id"], "You are on the team", 0.5)
    ranked = sorted(picks.values(), key=lambda m: -m["weight"])[:MAX_SUGGESTIONS]
    for m in ranked:
        m.pop("weight", None)
    return {"filed_in": already, "suggestions": ranked}


def search_matters(conn, member_id: str | None, q: str) -> list[dict]:
    """Matters the person can file into, by number, reference, title or client."""
    q = (q or "").strip()
    if len(q) < 2:
        return []
    rows = conn.execute(
        f"""SELECT m.matter_id FROM matters m LEFT JOIN permissions p ON p.matter_id = m.matter_id
            WHERE (m.title ILIKE %(like)s OR m.matter_number ILIKE %(like)s OR m.matter_code ILIKE %(like)s OR m.client_name ILIKE %(like)s)
              AND {ACL_CLAUSE}
            ORDER BY m.opened_date DESC NULLS LAST LIMIT 30""",
        {"like": f"%{q}%", "member_id": member_id}).fetchall()
    out = [_matter_card(conn, r["matter_id"]) for r in rows if _can_file(conn, member_id, r["matter_id"])]
    return out[:15]


def file_message(conn, member_id: str | None, matter_id: str, eml_base64: str) -> dict[str, Any]:
    """File the message open in Outlook (its full MIME source) into a matter, through the ordinary filing path."""
    from app.mail import filing
    from app.mail.inbound import _file_into

    try:
        raw = base64.b64decode(eml_base64, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise AddinError(422, "The message could not be read") from exc
    if not raw:
        raise AddinError(422, "The message is empty")
    if len(raw) > settings.max_upload_file_mb * 1024 * 1024:
        raise AddinError(413, f"Messages are limited to {settings.max_upload_file_mb} MB")
    try:
        message = parse_eml(raw)
    except Exception as exc:  # noqa: BLE001
        raise AddinError(422, "The message could not be read") from exc
    if access.matter_level(conn, member_id, matter_id) == "none":
        raise AddinError(404, "Matter not found")
    already = filing.already_filed(conn, matter_id, message)
    document_id, reason = _file_into(conn, matter_id, member_id, message, raw, "api")
    if not document_id:
        why = {"no_access": "You cannot add documents to this matter",
               "matter_not_open": "This matter is not open, so it does not take new documents",
               "refused": "The message was refused by the upload checks"}.get(reason, "The message was not filed")
        raise AddinError(403 if reason == "no_access" else 409 if reason == "matter_not_open" else 422, why)
    if not already:
        audit.record("email.filed", member_id=member_id, object_type="document", object_id=document_id, matter_id=matter_id,
                     detail={"via": "outlook_addin", "message_id": message.message_id})
    number = conn.execute("SELECT doc_number FROM documents WHERE document_id = %s", (document_id,)).fetchone()
    return {"document_id": document_id, "doc_number": number["doc_number"] if number else None, "already": bool(already),
            "matter": _matter_card(conn, matter_id)}
