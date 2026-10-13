"""Filing email into a matter (plan 21, S13a).

An email becomes a document like any other (stored, versioned, searchable, under the matter's access), with a
row in ``emails`` saying what it is as a message: who, when, which conversation. Rules:

- The same message is filed **once per matter**: adding it again points at the copy already there, whoever
  filed it and however it arrived (dragged in, sent to the matter's address, synced from a mailbox).
- Its attachments are filed beside it as documents of their own and linked to it (signature pictures are not).
- Messages of one conversation are shown together, oldest first.
"""
from __future__ import annotations

import io
import json
import logging
from pathlib import Path
from typing import Any

from app.api.acl import ACL_CLAUSE, doc_acl
from app.db.connection import connect
from app.mail.parse import ParsedEmail, parse_eml

log = logging.getLogger(__name__)

EMAIL_CLASS = "Email"
EMAIL_SUFFIXES = (".eml", ".msg")
MIME = {".eml": "message/rfc822", ".msg": "application/vnd.ms-outlook"}


def is_email_file(name: str) -> bool:
    return Path(name or "").suffix.lower() in EMAIL_SUFFIXES


def read(name: str, data: bytes) -> ParsedEmail | None:
    """The message in a file, or None when the file is not a readable email."""
    if not is_email_file(name):
        return None
    try:
        if Path(name).suffix.lower() == ".msg":
            from app.mail.msg import read_msg

            return read_msg(data)
        return parse_eml(data)
    except Exception:  # noqa: BLE001 - an unreadable email is still stored as a file
        log.warning("could not read %s as an email", name, exc_info=True)
        return None


def already_filed(conn, matter_id: str | None, message: ParsedEmail | None) -> str | None:
    """The document that already holds this message in this matter, if any."""
    if not matter_id or message is None:
        return None
    row = conn.execute(
        """SELECT e.document_id FROM emails e JOIN documents d USING (document_id)
           WHERE e.matter_id = %s AND lower(e.message_id) = lower(%s) AND d.archived_at IS NULL LIMIT 1""",
        (matter_id, message.message_id)).fetchone()
    return row["document_id"] if row else None


def register(conn, document_id: str, matter_id: str | None, message: ParsedEmail, *, filed_by: str | None, source: str = "upload") -> dict[str, Any]:
    """Record a just-stored document as an email and give it an email's name, class, date and author. The caller commits."""
    title = message.subject or "(no subject)"
    conn.execute(
        """INSERT INTO emails (document_id, matter_id, message_id, thread_key, in_reply_to, subject, base_subject, from_name, from_address,
                               to_list, cc_list, bcc_list, people, sent_at, attachment_count, source, filed_by)
           VALUES (%(d)s, %(m)s, %(mid)s, %(thread)s, %(reply)s, %(subject)s, %(base)s, %(fn)s, %(fa)s,
                   %(to)s::jsonb, %(cc)s::jsonb, %(bcc)s::jsonb, %(people)s, %(sent)s, %(n)s, %(source)s, %(by)s)
           ON CONFLICT (document_id) DO NOTHING""",
        {"d": document_id, "m": matter_id, "mid": message.message_id, "thread": message.thread_key, "reply": message.in_reply_to,
         "subject": message.subject, "base": message.clean_subject.lower(), "fn": message.from_name, "fa": message.from_address,
         "to": json.dumps(message.to), "cc": json.dumps(message.cc), "bcc": json.dumps(message.bcc), "people": message.people(),
         "sent": message.sent_at, "n": sum(1 for a in message.attachments if not a.inline), "source": source, "by": filed_by})
    # A reply whose own References were stripped joins the conversation its subject belongs to, when the matter has one.
    if message.thread_key.startswith("subject:"):
        known = conn.execute(
            """SELECT thread_key FROM emails WHERE matter_id = %s AND base_subject = %s AND document_id <> %s AND thread_key LIKE 'id:%%'
               ORDER BY sent_at NULLS LAST LIMIT 1""", (matter_id, message.clean_subject.lower(), document_id)).fetchone()
        if known:
            conn.execute("UPDATE emails SET thread_key = %s WHERE document_id = %s", (known["thread_key"], document_id))
    else:
        conn.execute("""UPDATE emails SET thread_key = %s WHERE matter_id = %s AND base_subject = %s AND thread_key LIKE 'subject:%%'""",
                     (message.thread_key, matter_id, message.clean_subject.lower()))
    klass = conn.execute("SELECT label FROM lookup_values WHERE list_key = 'document_class' AND lower(label) = 'email' AND active").fetchone()
    conn.execute(
        """UPDATE documents SET title = %s, document_type = coalesce(%s, document_type), author_name = %s,
                                doc_date = coalesce(%s::date, doc_date),
                                mime_type = CASE WHEN mime_type = 'application/vnd.ms-outlook' THEN mime_type ELSE 'message/rfc822' END
           WHERE document_id = %s""",
        (title[:500], klass["label"] if klass else None, message.from_name or message.from_address or None,
         message.sent_at.date().isoformat() if message.sent_at else None, document_id))
    conn.execute("UPDATE document_versions SET title = %s WHERE document_id = %s", (title[:500], document_id))
    return {"document_id": document_id, "message_id": message.message_id, "thread_key": message.thread_key}


ACCESS_CHOICES = ("inherit", "participants", "me")


def access_choice(conn, asked: str | None) -> str:
    """Who reads a message being filed: what the filer chose (when the firm lets filers choose), else the firm's default."""
    from app.firm import settings as firm_settings

    default = firm_settings.get(conn, "email.default_access")
    if asked and asked in ACCESS_CHOICES and firm_settings.get(conn, "email.access_override"):
        return asked
    return default if default in ACCESS_CHOICES else "inherit"


def apply_access(conn, document_ids: list[str], message: ParsedEmail, choice: str, filed_by: str | None) -> None:
    """Narrow who can read a filed message (and its attachments) inside the matter. The caller commits.

    inherit: whoever can read its folder (nothing to do). me: private to the filer. participants: the filer and
    the firm's people who are on the message; the matter's managers can always open it, as with any restricted document.
    """
    if choice == "inherit" or not filed_by or not document_ids:
        return
    visibility = "private" if choice == "me" else "restricted"
    on_it = [] if choice == "me" else [r["member_id"] for r in conn.execute(
        "SELECT member_id FROM members WHERE active AND lower(email) = ANY(%s) AND member_id <> %s", (message.people(), filed_by)).fetchall()]
    for did in document_ids:
        conn.execute(
            """INSERT INTO document_access (document_id, visibility, owner_member_id, updated_by) VALUES (%s, %s, %s, %s)
               ON CONFLICT (document_id) DO UPDATE SET visibility = EXCLUDED.visibility, updated_by = EXCLUDED.updated_by, updated_at = now()""",
            (did, visibility, filed_by, filed_by))
        conn.execute("DELETE FROM document_shares WHERE document_id = %s", (did,))
        for member in on_it:
            conn.execute("INSERT INTO document_shares (document_id, principal_type, principal_id, level, added_by) VALUES (%s, 'member', %s, 'read', %s)",
                         (did, member, filed_by))


def file_attachments(document_id: str, matter_id: str, message: ParsedEmail, *, filed_by: str | None, folder_path: str = "") -> list[str]:
    """File the message's attachments beside it as documents of their own, each linked to the message.

    Uses the same upload path as a person adding files, so type checks, virus scan, text and indexing all apply.
    An attachment the firm's policy refuses is left out and logged; one already in the matter is linked, not copied.
    """
    from app.ingest.upload_batch import create_upload_batch, process_upload_batch
    from app.ingest.upload_policy import UploadRejected

    wanted = [a for a in message.attachments if not a.inline]
    filed: list[str] = []
    for a in wanted:
        try:
            batch = create_upload_batch(matter_id=matter_id, files=[(a.filename, io.BytesIO(a.data))], created_by=filed_by,
                                        folder_prefix=folder_path, profile={"attachment_of": document_id,
                                                                            "doc_date": message.sent_at.date().isoformat() if message.sent_at else None})
            process_upload_batch(batch["batch_id"], created_by=filed_by)
        except (UploadRejected, ValueError) as exc:
            log.info("attachment %s of %s not filed: %s", a.filename, document_id, exc)
            continue
        except Exception:  # noqa: BLE001 - one bad attachment must not lose the others
            log.exception("attachment %s of %s failed", a.filename, document_id)
            continue
        with connect() as conn:
            row = conn.execute("SELECT document_id FROM upload_batch_files WHERE batch_id = %s AND document_id IS NOT NULL LIMIT 1",
                               (batch["batch_id"],)).fetchone()
            if not row or row["document_id"] == document_id:
                continue
            conn.execute(
                """INSERT INTO document_relations (document_id, related_document_id, relation, note, created_by)
                   SELECT %(a)s, %(e)s, 'attachment_of', '', %(by)s
                   WHERE NOT EXISTS (SELECT 1 FROM document_relations WHERE (document_id = %(a)s AND related_document_id = %(e)s)
                                                                         OR (document_id = %(e)s AND related_document_id = %(a)s))""",
                {"a": row["document_id"], "e": document_id, "by": filed_by})
            conn.commit()
            filed.append(row["document_id"])
    return filed


# ── reading ──────────────────────────────────────────────────────────────────

_COLUMNS = """e.document_id, d.doc_number, e.subject, e.from_name, e.from_address, e.to_list AS "to", e.cc_list AS cc, e.sent_at,
              e.attachment_count, e.thread_key, e.source, e.filed_by, fb.name AS filed_by_name, e.filed_at, e.matter_id"""
_FROM = """emails e JOIN documents d USING (document_id) LEFT JOIN permissions p ON p.matter_id = d.matter_id
           LEFT JOIN members fb ON fb.member_id = e.filed_by"""
_READABLE = f"d.archived_at IS NULL AND {ACL_CLAUSE} AND {doc_acl('d')}"


def details(conn, document_id: str, member_id: str | None) -> dict | None:
    """The message behind a document (None for a document that is not an email or cannot be read)."""
    row = conn.execute(f"SELECT {_COLUMNS}, e.bcc_list AS bcc, e.message_id, e.in_reply_to FROM {_FROM} WHERE e.document_id = %(d)s AND {_READABLE}",
                       {"d": document_id, "member_id": member_id}).fetchone()
    if row is None:
        return None
    out = dict(row)
    out["thread"] = [dict(r) for r in conn.execute(
        f"""SELECT e.document_id, d.doc_number, e.subject, e.from_name, e.from_address, e.sent_at, e.attachment_count
            FROM {_FROM} WHERE e.matter_id = %(m)s AND e.thread_key = %(t)s AND {_READABLE} ORDER BY e.sent_at NULLS LAST, e.filed_at""",
        {"m": out["matter_id"], "t": out["thread_key"], "member_id": member_id}).fetchall()]
    return out


def matter_emails(conn, matter_id: str, member_id: str | None, *, q: str | None = None, person: str | None = None,
                  limit: int = 100, offset: int = 0) -> dict[str, Any]:
    """A matter's email as conversations, the most recently active first."""
    params: dict[str, Any] = {"m": matter_id, "member_id": member_id, "limit": max(1, min(limit, 200)), "offset": max(0, offset)}
    where = ["e.matter_id = %(m)s", _READABLE]
    if q and q.strip():
        params["q"] = f"%{q.strip()}%"
        where.append("(e.subject ILIKE %(q)s OR e.from_name ILIKE %(q)s OR e.from_address ILIKE %(q)s OR d.body ILIKE %(q)s)")
    if person and person.strip():
        params["person"] = person.strip().lower()
        where.append("%(person)s = ANY(e.people)")
    clause = " AND ".join(where)
    threads = [dict(r) for r in conn.execute(
        f"""SELECT e.thread_key, count(*) AS messages, min(e.sent_at) AS first_at, max(e.sent_at) AS last_at,
                   sum(e.attachment_count) AS attachments,
                   (array_agg(e.subject ORDER BY e.sent_at NULLS LAST, e.filed_at))[1] AS subject,
                   (array_agg(e.document_id ORDER BY e.sent_at DESC NULLS LAST, e.filed_at DESC))[1] AS latest_document_id,
                   (array_agg(coalesce(nullif(e.from_name, ''), e.from_address) ORDER BY e.sent_at DESC NULLS LAST, e.filed_at DESC))[1] AS latest_from,
                   array_agg(DISTINCT coalesce(nullif(e.from_name, ''), e.from_address)) AS senders
            FROM {_FROM} WHERE {clause}
            GROUP BY e.thread_key ORDER BY max(e.sent_at) DESC NULLS LAST LIMIT %(limit)s OFFSET %(offset)s""", params).fetchall()]
    total = conn.execute(f"SELECT count(DISTINCT e.thread_key) AS n, count(*) AS messages FROM {_FROM} WHERE {clause}", params).fetchone()
    return {"total": total["n"], "messages": total["messages"], "items": threads}


def thread(conn, matter_id: str, thread_key: str, member_id: str | None) -> list[dict]:
    return [dict(r) for r in conn.execute(
        f"""SELECT {_COLUMNS}, left(d.body, 4000) AS text FROM {_FROM}
            WHERE e.matter_id = %(m)s AND e.thread_key = %(t)s AND {_READABLE} ORDER BY e.sent_at NULLS LAST, e.filed_at""",
        {"m": matter_id, "t": thread_key, "member_id": member_id}).fetchall()]
