"""Read an Outlook .msg file (plan 23, pile 1).

A .msg is a "compound file" (a small file system in one file: storages and streams) in which Outlook keeps
each property of a message in its own stream, named for the property. Both layers are publicly documented by
Microsoft ([MS-CFB] and [MS-OXMSG]); this reads them directly, so no third-party library is needed.

Only what filing needs is read: who, to whom, when, the subject, the text, where the message sits in its
conversation, and its attachments. A file that is damaged, truncated or built to loop is refused with
``MsgError`` rather than read forever.
"""
from __future__ import annotations

import struct
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import Parser

from app.ingest.extractors.office import html_to_text
from app.mail.parse import Attachment, ParsedEmail, _ids, _people, _SUBJECT_PREFIX, base_subject

MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
END, FREE = 0xFFFFFFFE, 0xFFFFFFFF
MAX_SECTORS = 4_000_000          # a 16 GB file at 4 KB sectors: far past anything we accept
MAX_ENTRIES = 50_000
MAX_STREAM = 200 * 1024 * 1024


class MsgError(ValueError):
    """Not a readable .msg file."""


# ── the compound file ────────────────────────────────────────────────────────

class _Entry:
    __slots__ = ("name", "kind", "left", "right", "child", "start", "size")

    def __init__(self, raw: bytes):
        length = struct.unpack_from("<H", raw, 0x40)[0]
        self.name = raw[: max(0, min(length, 64) - 2)].decode("utf-16-le", errors="replace")
        self.kind = raw[0x42]                      # 1 storage, 2 stream, 5 root
        self.left, self.right, self.child = struct.unpack_from("<III", raw, 0x44)
        self.start = struct.unpack_from("<I", raw, 0x74)[0]
        self.size = struct.unpack_from("<Q", raw, 0x78)[0]


class CompoundFile:
    """The storages and streams of a compound file. ``streams`` maps a path ("storage/stream") to its entry."""

    def __init__(self, data: bytes):
        if len(data) < 512 or data[:8] != MAGIC:
            raise MsgError("not an Outlook message file")
        self.data = data
        shift, mini_shift = struct.unpack_from("<HH", data, 0x1E)
        if shift not in (9, 12) or mini_shift != 6:
            raise MsgError("unsupported compound file layout")
        self.sector, self.mini_sector = 1 << shift, 1 << mini_shift
        (fat_count, dir_start, _tx, self.cutoff, mini_fat_start, mini_fat_count, difat_start, difat_count) = struct.unpack_from("<IIIIIIII", data, 0x2C)
        # The table of where the allocation table itself lives: 109 entries in the header, the rest chained.
        difat = list(struct.unpack_from("<109I", data, 0x4C))
        at, seen = difat_start, 0
        per = self.sector // 4
        while at not in (END, FREE) and seen < difat_count + 1:
            block = struct.unpack_from(f"<{per}I", self._sector(at))
            difat += block[:-1]
            at, seen = block[-1], seen + 1
        fat: list[int] = []
        for s in difat[: max(fat_count, 0) if fat_count < len(difat) else len(difat)]:
            if s in (END, FREE):
                continue
            fat += struct.unpack_from(f"<{per}I", self._sector(s))
        if len(fat) > MAX_SECTORS:
            raise MsgError("file too large")
        self.fat = fat
        self.entries = [_Entry(raw) for raw in self._chunks(self._chain_bytes(dir_start), 128)][:MAX_ENTRIES]
        if not self.entries or self.entries[0].kind != 5:
            raise MsgError("no root storage")
        root = self.entries[0]
        self.mini_stream = self._chain_bytes(root.start, root.size) if root.size else b""
        mini_fat_raw = self._chain_bytes(mini_fat_start) if mini_fat_count and mini_fat_start not in (END, FREE) else b""
        self.mini_fat = list(struct.unpack_from(f"<{len(mini_fat_raw) // 4}I", mini_fat_raw)) if mini_fat_raw else []
        self.streams: dict[str, _Entry] = {}
        self.storages: dict[str, _Entry] = {}
        self._walk(root.child, "", 0, set())

    def _sector(self, n: int) -> bytes:
        start = (n + 1) * self.sector
        if n >= MAX_SECTORS or start + self.sector > len(self.data) + self.sector:
            raise MsgError("sector outside the file")
        return self.data[start:start + self.sector].ljust(self.sector, b"\0")

    @staticmethod
    def _chunks(raw: bytes, size: int):
        return (raw[i:i + size] for i in range(0, len(raw) - size + 1, size))

    def _chain_bytes(self, start: int, size: int | None = None) -> bytes:
        out, at, seen = bytearray(), start, set()
        while at not in (END, FREE):
            if at in seen or at >= len(self.fat):
                raise MsgError("broken sector chain")
            seen.add(at)
            out += self._sector(at)
            if size is not None and len(out) >= size:
                break
            if len(out) > MAX_STREAM:
                raise MsgError("stream too large")
            at = self.fat[at]
        return bytes(out if size is None else out[:size])

    def _mini_bytes(self, start: int, size: int) -> bytes:
        out, at, seen = bytearray(), start, set()
        while at not in (END, FREE) and len(out) < size:
            if at in seen or at >= len(self.mini_fat):
                raise MsgError("broken mini-sector chain")
            seen.add(at)
            out += self.mini_stream[at * self.mini_sector:(at + 1) * self.mini_sector]
            at = self.mini_fat[at]
        return bytes(out[:size])

    def _walk(self, index: int, prefix: str, depth: int, seen: set[int]) -> None:
        """Entries of one storage hang off each other as a search tree (left, right) below the storage's child."""
        stack = [index]
        while stack:
            i = stack.pop()
            if i in (FREE, END) or i >= len(self.entries) or i in seen:
                continue
            seen.add(i)
            e = self.entries[i]
            path = prefix + e.name
            if e.kind == 2:
                self.streams[path] = e
            elif e.kind == 1 and depth < 6:
                self.storages[path] = e
                self._walk(e.child, path + "/", depth + 1, seen)
            stack += [e.left, e.right]

    def read(self, path: str) -> bytes | None:
        e = self.streams.get(path)
        if e is None:
            return None
        if e.size > MAX_STREAM:
            raise MsgError("stream too large")
        if e.size < self.cutoff:
            return self._mini_bytes(e.start, e.size)
        return self._chain_bytes(e.start, e.size)


# ── the message inside it ────────────────────────────────────────────────────

def _text(cf: CompoundFile, prefix: str, prop: str) -> str:
    """A text property: stored as UTF-16 (type 001F) or in the sender's code page (001E)."""
    raw = cf.read(f"{prefix}__substg1.0_{prop}001F")
    if raw is not None:
        return raw.decode("utf-16-le", errors="replace").rstrip("\0")
    raw = cf.read(f"{prefix}__substg1.0_{prop}001E")
    if raw is None:
        return ""
    for enc in ("utf-8", "cp1252"):
        try:
            return raw.decode(enc).rstrip("\0")
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1").rstrip("\0")


def _fixed(cf: CompoundFile, prefix: str, header: int) -> dict[tuple[int, int], bytes]:
    """The fixed-size properties of a message, recipient or attachment: {(id, type): 8 bytes of value}."""
    raw = cf.read(f"{prefix}__properties_version1.0") or b""
    out = {}
    for at in range(header, len(raw) - 15, 16):
        kind, ident = struct.unpack_from("<HH", raw, at)
        out[(ident, kind)] = raw[at + 8:at + 16]
    return out


def _filetime(value: bytes | None) -> datetime | None:
    if not value or len(value) < 8:
        return None
    ticks = struct.unpack("<Q", value)[0]
    if ticks <= 0:
        return None
    try:
        return datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=ticks // 10)
    except OverflowError:
        return None


def read_msg(data: bytes) -> ParsedEmail:
    """An Outlook .msg as the same record an .eml gives (see ``app.mail.parse``)."""
    import hashlib

    try:
        cf = CompoundFile(data)
    except (struct.error, IndexError) as exc:
        raise MsgError("damaged message file") from exc
    if not any(name.startswith("__substg1.0_") or name == "__properties_version1.0" for name in cf.streams):
        raise MsgError("not an Outlook message file")
    props = _fixed(cf, "", 32)
    subject = " ".join(_text(cf, "", "0037").split())
    # The headers the message travelled with, when Outlook kept them: the most reliable source for ids and addresses.
    headers = Parser(policy=policy.default).parsestr(_text(cf, "", "007D"), headersonly=True) if _text(cf, "", "007D") else None

    sender_address = (_text(cf, "", "5D01") or _text(cf, "", "0C1F") or _text(cf, "", "0065")).strip().lower()
    sender_name = _text(cf, "", "0C1A").strip() or _text(cf, "", "0042").strip()
    if headers is not None and headers.get("from"):
        parsed = _people(headers, "from")
        if parsed and ("@" not in sender_address):
            sender_address, sender_name = parsed[0]["address"], parsed[0]["name"] or sender_name
    if "@" not in sender_address:
        sender_address = ""        # an Exchange-internal address is not an email address anyone can use

    to, cc, bcc = [], [], []
    for path in sorted(p for p in cf.storages if p.startswith("__recip_version1.0_#")):
        prefix = path + "/"
        address = (_text(cf, prefix, "39FE") or _text(cf, prefix, "3003")).strip().lower()
        name = _text(cf, prefix, "3001").strip()
        if "@" not in address:
            if "@" in name:
                address, name = name.lower(), ""
            else:
                address = ""
        kind = struct.unpack("<I", _fixed(cf, prefix, 8).get((0x0C15, 0x0003), b"\x01\0\0\0\0\0\0\0")[:4])[0]
        if not address and not name:
            continue
        (cc if kind == 2 else bcc if kind == 3 else to).append({"name": name if name.lower() != address else "", "address": address})
    if headers is not None and not (to or cc):
        to, cc = _people(headers, "to"), _people(headers, "cc")
    to, cc, bcc = ([p for p in group if p["address"]] for group in (to, cc, bcc))

    body = _text(cf, "", "1000").replace("\r\n", "\n").strip()
    if not body:
        html = cf.read("__substg1.0_10130102") or (_text(cf, "", "1013").encode() if _text(cf, "", "1013") else None)
        if html:
            body = html_to_text(html.decode("utf-8", errors="replace"))

    message_ids = _ids(_text(cf, "", "1035")) or (_ids(str(headers.get("message-id", ""))) if headers is not None else [])
    reply_to = (_ids(_text(cf, "", "1042")) or [None])[0]
    references = _ids(_text(cf, "", "1039"))
    if reply_to and reply_to not in references:
        references.append(reply_to)
    sent = _filetime(props.get((0x0039, 0x0040))) or _filetime(props.get((0x0E06, 0x0040)))

    attachments: list[Attachment] = []
    for path in sorted(p for p in cf.storages if p.startswith("__attach_version1.0_#") and "/" not in p):
        prefix = path + "/"
        content = cf.read(f"{prefix}__substg1.0_37010102")
        if not content:
            continue      # an attached message or an OLE object: kept inside the .msg file, not unpacked
        name = (_text(cf, prefix, "3707") or _text(cf, prefix, "3704") or _text(cf, prefix, "3001") or f"attachment-{len(attachments) + 1}").strip()
        name = " ".join(name.replace("/", "-").replace("\\", "-").split())[:200]
        mime = _text(cf, prefix, "370E").strip() or "application/octet-stream"
        inline = bool(_text(cf, prefix, "3712").strip()) and mime.startswith("image/")
        attachments.append(Attachment(filename=name, content_type=mime, data=content, inline=inline))

    made_up = not message_ids
    message_id = message_ids[0] if message_ids else "no-id-" + hashlib.sha256(
        "|".join([sender_address, subject, sent.isoformat() if sent else "", hashlib.sha256(data).hexdigest()]).encode()).hexdigest()[:40]
    root = references[0] if references else (message_id if not _SUBJECT_PREFIX.match(subject or "") else None)
    thread_key = "id:" + root if root else "subject:" + hashlib.sha256(base_subject(subject).lower().encode()).hexdigest()[:32]
    return ParsedEmail(message_id=message_id, subject=subject, from_name=sender_name if sender_name.lower() != sender_address else "",
                       from_address=sender_address, to=to, cc=cc, bcc=bcc, sent_at=sent, body=body, in_reply_to=reply_to, references=references,
                       thread_key=thread_key, attachments=attachments, made_up_id=made_up)
