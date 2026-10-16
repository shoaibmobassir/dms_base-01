"""Email sent to a matter (plan 21, S13b).

Every matter has an address of its own. A message sent, copied or forwarded to it by someone at the firm who
may add documents to that matter is filed there, as if they had dragged it in. Anything else waits in the
**filing inbox** with the reason said plainly: it is never filed on a guess and never silently dropped.

    lawyer ── Cc: 00903-0004.k7m2qx9d@file.firm.example ──▶ mail server ──▶ POST /api/mail/inbound ──▶ matter

The mail server is the firm's own (or its provider's inbound hook); it proves itself with a shared secret.
"""
from __future__ import annotations

import io
import re
import secrets
from typing import Any

from app import access
from app.audit import events as audit
from app.config import settings
from app.mail import filing
from app.mail.parse import ParsedEmail, parse_eml

TOKEN_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"   # no look-alikes: read aloud and typed without mistakes
_TOKEN_IN_ADDRESS = re.compile(r"(?:^|[.+_-])([a-hjkmnp-z2-9]{8})@", re.I)

REASONS = {
    "no_address": "It was not sent to any matter's address.",
    "unknown_address": "The matter address it was sent to does not exist.",
    "unknown_sender": "It did not come from an address of someone at the firm.",
    "no_access": "The sender cannot add documents to that matter.",
    "matter_not_open": "That matter is not open for filing.",
    "unreadable": "The message could not be read.",
    "refused": "The file was refused by the upload rules.",
}


class MailError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def domain() -> str:
    return (getattr(settings, "mail_inbound_domain", "") or "").strip().lower()


# ── a matter's address ───────────────────────────────────────────────────────

def _token(conn, matter_id: str) -> str:
    row = conn.execute("SELECT filing_token FROM matters WHERE matter_id = %s", (matter_id,)).fetchone()
    if row is None:
        raise MailError(404, "Matter not found or access denied")
    if row["filing_token"]:
        return row["filing_token"]
    for _ in range(20):
        token = "".join(secrets.choice(TOKEN_ALPHABET) for _ in range(8))
        done = conn.execute("UPDATE matters SET filing_token = %s WHERE matter_id = %s AND filing_token IS NULL "
                            "AND NOT EXISTS (SELECT 1 FROM matters WHERE filing_token = %s) RETURNING filing_token", (token, matter_id, token)).fetchone()
        if done:
            conn.commit()
            return token
        again = conn.execute("SELECT filing_token FROM matters WHERE matter_id = %s", (matter_id,)).fetchone()
        if again and again["filing_token"]:
            return again["filing_token"]
    raise MailError(500, "Could not make an address for this matter")


def address_for(conn, member_id: str | None, matter_id: str) -> dict[str, Any]:
    """The matter's filing address, for people who can add documents to it."""
    try:
        access.require_matter_level(conn, member_id, matter_id, "read")
    except access.AccessError as exc:
        raise MailError(exc.status, exc.detail) from exc
    if not domain():
        return {"matter_id": matter_id, "address": None, "ready": False,
                "note": "Filing by email is not set up for this firm yet."}
    matter = conn.execute("SELECT matter_number FROM matters WHERE matter_id = %s", (matter_id,)).fetchone()
    token = _token(conn, matter_id)
    label = re.sub(r"[^a-z0-9-]+", "-", (matter["matter_number"] or "matter").lower()).strip("-") or "matter"
    return {"matter_id": matter_id, "address": f"{label}.{token}@{domain()}", "ready": True,
            "note": "Send, copy or forward an email here from your firm address and it is filed on this matter."}


def new_address(conn, member_id: str | None, matter_id: str) -> dict[str, Any]:
    """Replace the matter's address (the old one leaked, or mail is arriving that should not)."""
    try:
        access.require_matter_level(conn, member_id, matter_id, "manage")
    except access.AccessError as exc:
        raise MailError(exc.status, exc.detail) from exc
    conn.execute("UPDATE matters SET filing_token = NULL WHERE matter_id = %s", (matter_id,))
    conn.commit()
    audit.record("matter.filing_address.replace", member_id=member_id, object_type="matter", object_id=matter_id, matter_id=matter_id)
    return address_for(conn, member_id, matter_id)


# ── a message arrives ────────────────────────────────────────────────────────

def tokens_in(recipients: list[str]) -> list[str]:
    """The filing tokens in those of the addresses that are ours."""
    ours = [r for r in recipients if domain() and r.lower().endswith("@" + domain())]
    return [m.group(1).lower() for r in ours for m in [_TOKEN_IN_ADDRESS.search(r)] if m]


def _matter_for(conn, recipients: list[str]) -> tuple[str | None, str]:
    """(matter_id, reason): the matter one of these addresses belongs to."""
    ours = [r for r in recipients if domain() and r.lower().endswith("@" + domain())]
    if not ours:
        return None, "no_address"
    tokens = tokens_in(recipients)
    if not tokens:
        return None, "unknown_address"
    row = conn.execute("SELECT matter_id FROM matters WHERE filing_token = ANY(%s) ORDER BY matter_id LIMIT 1", (tokens,)).fetchone()
    return (row["matter_id"], "") if row else (None, "unknown_address")


def _sender(conn, address: str) -> str | None:
    if not address:
        return None
    row = conn.execute("SELECT member_id FROM members WHERE lower(email) = lower(%s) AND active ORDER BY member_id LIMIT 1", (address,)).fetchone()
    return row["member_id"] if row else None


def _file_into(conn, matter_id: str, member_id: str, message: ParsedEmail, raw: bytes, source: str) -> tuple[str | None, str]:
    """File through the same path as an upload. Returns (document_id, reason)."""
    from app.firm.matters import filing_block
    from app.ingest.upload_batch import create_upload_batch, process_upload_batch
    from app.ingest.upload_policy import UploadRejected

    if filing_block(conn, matter_id):
        return None, "matter_not_open"
    if access.LEVELS.index(access.matter_level(conn, member_id, matter_id)) < access.LEVELS.index("edit"):
        return None, "no_access"
    already = filing.already_filed(conn, matter_id, message)
    if already:
        return already, ""
    name = (re.sub(r"[^\w .()-]+", " ", message.clean_subject or "message").strip()[:80] or "message") + ".eml"
    try:
        batch = create_upload_batch(matter_id=matter_id, files=[(name, io.BytesIO(raw))], created_by=member_id, profile={"email_source": source})
        process_upload_batch(batch["batch_id"], created_by=member_id)
    except (UploadRejected, ValueError):
        return None, "refused"
    row = conn.execute("SELECT document_id, status FROM upload_batch_files WHERE batch_id = %s LIMIT 1", (batch["batch_id"],)).fetchone()
    if not row or not row["document_id"] or row["status"] not in ("indexed", "skipped"):
        return None, "refused"
    return row["document_id"], ""


def receive(conn, raw: bytes, envelope_to: list[str] | None = None, envelope_from: str | None = None) -> dict[str, Any]:
    """A message handed over by the mail server. Filed when the address and the sender both check out; otherwise
    kept in the filing inbox with the reason."""
    limit = settings.max_upload_file_mb * 1024 * 1024
    if not raw:
        raise MailError(422, "Empty message")
    if len(raw) > limit:
        raise MailError(413, f"Messages are limited to {settings.max_upload_file_mb} MB")
    try:
        message = parse_eml(raw)
    except Exception:  # noqa: BLE001
        message = None
    recipients = [a.lower() for a in (envelope_to or [])]
    if message is not None:
        recipients += [p["address"] for p in [*message.to, *message.cc, *message.bcc]]
    recipients = list(dict.fromkeys(recipients))
    sender_address = (message.from_address if message else "") or (envelope_from or "").strip().lower()
    matter_id, reason = _matter_for(conn, recipients)
    member_id = _sender(conn, sender_address)
    document_id = None
    if message is None:
        reason = "unreadable"
    elif not reason and member_id is None:
        reason = "unknown_sender"
    elif not reason:
        document_id, reason = _file_into(conn, matter_id, member_id, message, raw, "address")
    if document_id:
        audit.record("email.filed", member_id=member_id, object_type="document", object_id=document_id, matter_id=matter_id,
                     detail={"via": "address", "message_id": message.message_id})
        return {"filed": True, "document_id": document_id, "matter_id": matter_id}
    inbox_id = "INB-" + secrets.token_hex(6).upper()
    conn.execute(
        """INSERT INTO mail_inbox (inbox_id, raw, sender_address, sender_member_id, recipients, subject, message_id, sent_at, matter_id, reason)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (inbox_id, raw, sender_address, member_id, recipients, (message.subject if message else "")[:500],
         message.message_id if message else None, message.sent_at if message else None, matter_id, reason))
    conn.commit()
    audit.record("email.held", member_id=member_id, outcome="denied" if reason in ("no_access", "unknown_sender") else "success",
                 object_type="matter" if matter_id else None, object_id=matter_id, matter_id=matter_id,
                 detail={"inbox_id": inbox_id, "reason": reason, "sender": sender_address})
    return {"filed": False, "inbox_id": inbox_id, "reason": reason, "why": REASONS[reason]}


# ── the filing inbox ─────────────────────────────────────────────────────────

def _sees_all(conn, member_id: str | None) -> bool:
    return member_id is None or access.has_permission(conn, member_id, "walls.manage") or access.has_permission(conn, member_id, "settings.manage")


def inbox(conn, member_id: str | None, status: str = "pending") -> list[dict]:
    """Messages waiting to be filed: a person's own; Risk and administrators see everyone's (subject and sender,
    not the content: opening one means filing it somewhere they can read)."""
    if status not in ("pending", "filed", "discarded"):
        raise MailError(422, "status must be pending, filed or discarded")
    everything = _sees_all(conn, member_id)
    rows = conn.execute(
        """SELECT i.inbox_id, i.received_at, i.sender_address, i.sender_member_id, sm.name AS sender_name, i.subject, i.sent_at,
                  i.matter_id, i.reason, i.status, i.filed_document_id, i.decided_at, i.recipients
           FROM mail_inbox i LEFT JOIN members sm ON sm.member_id = i.sender_member_id
           WHERE i.status = %(status)s AND (%(all)s OR i.sender_member_id = %(me)s)
           ORDER BY i.received_at DESC LIMIT 300""", {"status": status, "all": everything, "me": member_id}).fetchall()
    out = []
    for r in rows:
        row = dict(r)
        row["why"] = REASONS.get(row["reason"], row["reason"])
        row["mine"] = row["sender_member_id"] == member_id and member_id is not None
        out.append(row)
    return out


def _held(conn, member_id: str | None, inbox_id: str) -> dict:
    row = conn.execute("SELECT * FROM mail_inbox WHERE inbox_id = %s FOR UPDATE", (inbox_id,)).fetchone()
    if row is None or not (_sees_all(conn, member_id) or row["sender_member_id"] == member_id):
        raise MailError(404, "Message not found")
    if row["status"] != "pending":
        raise MailError(409, "This message was already dealt with")
    return dict(row)


def file_held(conn, member_id: str | None, inbox_id: str, matter_id: str) -> dict[str, Any]:
    """File a waiting message into a matter the person can add documents to. It is filed in their name."""
    if member_id is None:
        raise MailError(400, "Sign in to file email")
    row = _held(conn, member_id, inbox_id)
    try:
        message = parse_eml(bytes(row["raw"]))
    except Exception as exc:  # noqa: BLE001
        raise MailError(422, REASONS["unreadable"]) from exc
    if not conn.execute("SELECT 1 FROM matters WHERE matter_id = %s", (matter_id,)).fetchone() \
            or access.matter_level(conn, member_id, matter_id, frozen_ok=True) == "none":
        raise MailError(404, "Matter not found or access denied")
    document_id, reason = _file_into(conn, matter_id, member_id, message, bytes(row["raw"]), "address")
    if not document_id:
        raise MailError(409 if reason == "matter_not_open" else 403 if reason == "no_access" else 422, REASONS[reason])
    conn.execute("""UPDATE mail_inbox SET status = 'filed', matter_id = %s, filed_document_id = %s, decided_by = %s, decided_at = now(), raw = NULL
                    WHERE inbox_id = %s""", (matter_id, document_id, member_id, inbox_id))
    conn.commit()
    audit.record("email.filed", member_id=member_id, object_type="document", object_id=document_id, matter_id=matter_id,
                 detail={"via": "inbox", "inbox_id": inbox_id})
    return {"inbox_id": inbox_id, "status": "filed", "document_id": document_id, "matter_id": matter_id}


def discard_held(conn, member_id: str | None, inbox_id: str, reason: str = "") -> dict[str, Any]:
    """Throw a waiting message away (spam, sent by mistake). The content is deleted; who, when and why are kept."""
    row = _held(conn, member_id, inbox_id)
    conn.execute("UPDATE mail_inbox SET status = 'discarded', decided_by = %s, decided_at = now(), decision_note = %s, raw = NULL WHERE inbox_id = %s",
                 (member_id, (reason or "").strip()[:500], inbox_id))
    conn.commit()
    audit.record("email.discarded", member_id=member_id, object_type="matter" if row["matter_id"] else None, object_id=row["matter_id"],
                 matter_id=row["matter_id"], detail={"inbox_id": inbox_id, "sender": row["sender_address"], "reason": (reason or "").strip()[:500]})
    return {"inbox_id": inbox_id, "status": "discarded"}
