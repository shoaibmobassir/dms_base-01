"""Read an email file into what a document system needs to know about it (plan 21, S13).

One shape for every source (an .eml dragged in, a message sent to a matter's filing address, a synced
mailbox folder): who, to whom, when, the subject, the text, where it sits in its conversation, and its
attachments as separate files. Nothing here touches the database.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime

from app.ingest.extractors.office import html_to_text

MAX_ATTACHMENTS = 200
_SUBJECT_PREFIX = re.compile(r"^\s*((re|fw|fwd|aw|wg|sv|vs|tr|rv|antw)\s*(\[\d+\])?\s*[:：]\s*)+", re.I)
_ID = re.compile(r"<([^<>\s]+)>")
# Pictures a mail program puts in a signature are not documents.
_INLINE_NOISE = re.compile(r"^(image\d{3}|outlook-|att\d{5})", re.I)


@dataclass
class Attachment:
    filename: str
    content_type: str
    data: bytes
    inline: bool = False

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


@dataclass
class ParsedEmail:
    message_id: str                 # the sender's id for this message, or one made from its content
    subject: str
    from_name: str
    from_address: str
    to: list[dict]
    cc: list[dict]
    bcc: list[dict]
    sent_at: datetime | None
    body: str                       # readable text (HTML reduced to text)
    in_reply_to: str | None
    references: list[str]
    thread_key: str                 # the same for every message of one conversation
    attachments: list[Attachment] = field(default_factory=list)
    made_up_id: bool = False        # the file had no Message-ID

    @property
    def clean_subject(self) -> str:
        return base_subject(self.subject)

    def people(self) -> list[str]:
        """Every address on the message, lower-cased (for "emails with this person")."""
        return sorted({p["address"] for p in [{"address": self.from_address}, *self.to, *self.cc, *self.bcc] if p["address"]})

    def text(self) -> str:
        """The message as one readable page: the header a person expects, then the body."""
        def line(label: str, people: list[dict]) -> str | None:
            shown = ", ".join(f"{p['name']} <{p['address']}>" if p["name"] else p["address"] for p in people)
            return f"{label}: {shown}" if shown else None
        sender = f"{self.from_name} <{self.from_address}>" if self.from_name else self.from_address
        head = [f"From: {sender}" if sender else None, line("To", self.to), line("Cc", self.cc),
                f"Date: {self.sent_at.strftime('%d %B %Y %H:%M %Z').strip()}" if self.sent_at else None,
                f"Subject: {self.subject}" if self.subject else None,
                "Attachments: " + ", ".join(a.filename for a in self.attachments if not a.inline) if any(not a.inline for a in self.attachments) else None]
        return "\n".join(h for h in head if h) + ("\n\n" + self.body if self.body else "")


def base_subject(subject: str | None) -> str:
    """The subject without Re:/Fw: prefixes (in several languages), for grouping a conversation."""
    return " ".join(_SUBJECT_PREFIX.sub("", subject or "").split())


def _people(msg: EmailMessage, header: str) -> list[dict]:
    values = [str(v) for v in msg.get_all(header, [])]
    out, seen = [], set()
    for name, address in getaddresses(values):
        address = address.strip().lower()
        if not address or "@" not in address or address in seen:
            continue
        seen.add(address)
        out.append({"name": " ".join(name.split()), "address": address})
    return out


def _ids(value: str | None) -> list[str]:
    return [m.lower() for m in _ID.findall(value or "")]


def _when(msg: EmailMessage) -> datetime | None:
    raw = msg.get("date")
    if not raw:
        return None
    try:
        when = parsedate_to_datetime(str(raw))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _body(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        content = part.get_content()
    except (LookupError, UnicodeDecodeError):
        content = (part.get_payload(decode=True) or b"").decode("utf-8", errors="replace")
    text = html_to_text(content) if part.get_content_type() == "text/html" else str(content)
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).strip()


def _attachments(msg: EmailMessage) -> list[Attachment]:
    out: list[Attachment] = []
    for part in msg.iter_attachments():
        if len(out) >= MAX_ATTACHMENTS:
            break
        name = part.get_filename()
        kind = part.get_content_type()
        try:
            if kind == "message/rfc822":   # a forwarded message attached whole
                inner = part.get_payload(0) if part.is_multipart() else None
                data = inner.as_bytes(policy=policy.SMTP) if inner is not None else (part.get_payload(decode=True) or b"")
                name = name or (base_subject(str(inner.get("subject", ""))) or "forwarded message")[:120] + ".eml"
            else:
                data = part.get_payload(decode=True) or b""
        except Exception:  # noqa: BLE001 - a damaged attachment must not lose the message
            continue
        if not data:
            continue
        name = " ".join((name or f"attachment-{len(out) + 1}").replace("/", "-").replace("\\", "-").split())[:200]
        inline = (part.get_content_disposition() == "inline" or bool(part.get("content-id"))) and kind.startswith("image/")
        out.append(Attachment(filename=name, content_type=kind, data=data, inline=inline or bool(_INLINE_NOISE.match(name) and kind.startswith("image/"))))
    return out


def parse_eml(data: bytes) -> ParsedEmail:
    """Parse a message in the standard format (.eml, or what a mail server hands over)."""
    msg: EmailMessage = BytesParser(policy=policy.default).parsebytes(data)  # type: ignore[assignment]
    sender = _people(msg, "from")
    subject = " ".join(str(msg.get("subject", "") or "").split())
    ids = _ids(str(msg.get("message-id", "") or ""))
    references = _ids(str(msg.get("references", "") or ""))
    reply_to = (_ids(str(msg.get("in-reply-to", "") or "")) or [None])[0]
    if reply_to and reply_to not in references:
        references.append(reply_to)
    sent = _when(msg)
    made_up = not ids
    # No Message-ID (a draft, a scanner): one from what does not change if the same file is added twice.
    message_id = ids[0] if ids else "no-id-" + hashlib.sha256(
        "|".join([sender[0]["address"] if sender else "", subject, sent.isoformat() if sent else "", hashlib.sha256(data).hexdigest()]).encode()).hexdigest()[:40]
    # A conversation is named by its first message. Without references, by its subject (how people recognise one).
    root = references[0] if references else (message_id if not _SUBJECT_PREFIX.match(subject or "") else None)
    thread_key = "id:" + root if root else "subject:" + hashlib.sha256(base_subject(subject).lower().encode()).hexdigest()[:32]
    return ParsedEmail(
        message_id=message_id, subject=subject, from_name=sender[0]["name"] if sender else "", from_address=sender[0]["address"] if sender else "",
        to=_people(msg, "to"), cc=_people(msg, "cc"), bcc=_people(msg, "bcc"), sent_at=sent, body=_body(msg),
        in_reply_to=reply_to, references=references, thread_key=thread_key, attachments=_attachments(msg), made_up_id=made_up,
    )
