"""Build an Outlook .msg file for tests: a compound file (512-byte sectors) holding a message's property streams.

Written from the published format so the reader in ``app.mail.msg`` is tested against a file it did not make
the layout of: small streams live in the mini stream, large ones in sectors of their own.
"""
from __future__ import annotations

import struct
from datetime import datetime, timezone

END, FREE, FATSECT = 0xFFFFFFFE, 0xFFFFFFFF, 0xFFFFFFFD
SECTOR, MINI, CUTOFF = 512, 64, 4096


def _pad(raw: bytes, size: int) -> bytes:
    return raw + b"\0" * (-len(raw) % size)


def compound_file(tree: dict) -> bytes:
    """``tree`` maps a name to bytes (a stream) or to a dict (a storage)."""
    entries: list[dict] = [{"name": "Root Entry", "kind": 5, "child": FREE, "right": FREE, "data": b""}]

    def add(children: dict) -> int:
        first, previous = FREE, None
        for name, value in children.items():
            index = len(entries)
            entry = {"name": name, "kind": 1 if isinstance(value, dict) else 2, "child": FREE, "right": FREE, "data": b"" if isinstance(value, dict) else value}
            entries.append(entry)
            if previous is None:
                first = index
            else:
                previous["right"] = index
            previous = entry
            if isinstance(value, dict):
                entry["child"] = add(value)
        return first

    entries[0]["child"] = add(tree)

    mini, mini_fat, big = bytearray(), [], []
    for e in entries[1:]:
        if e["kind"] != 2 or not e["data"]:
            e["start"] = END
            continue
        if len(e["data"]) < CUTOFF:
            e["start"] = len(mini) // MINI
            count = -(-len(e["data"]) // MINI)
            mini_fat += [e["start"] + i + 1 for i in range(count - 1)] + [END]
            mini += _pad(e["data"], MINI)
        else:
            big.append(e)

    directory_sectors = -(-len(entries) * 128 // SECTOR)
    mini_fat_sectors = -(-len(mini_fat) * 4 // SECTOR)
    mini_sectors = -(-len(mini) // SECTOR)
    big_sectors = sum(-(-len(e["data"]) // SECTOR) for e in big)
    rest = directory_sectors + mini_fat_sectors + mini_sectors + big_sectors
    fat_sectors = 1
    while fat_sectors * (SECTOR // 4) < rest + fat_sectors:
        fat_sectors += 1
    assert fat_sectors <= 109

    fat = [FATSECT] * fat_sectors
    body = bytearray()

    def place(raw: bytes) -> int:
        """Append a chain of sectors holding ``raw``; return the first sector."""
        if not raw:
            return END
        start, count = len(fat), -(-len(raw) // SECTOR)
        fat.extend([start + i + 1 for i in range(count - 1)] + [END])
        body.extend(_pad(raw, SECTOR))
        return start

    directory_at = len(fat)
    fat.extend([directory_at + i + 1 for i in range(directory_sectors - 1)] + [END])
    directory_offset = len(body)
    body.extend(b"\0" * directory_sectors * SECTOR)
    mini_fat_at = place(struct.pack(f"<{len(mini_fat)}I", *mini_fat) + b"\xff" * (-len(mini_fat) * 4 % SECTOR)) if mini_fat else END
    entries[0]["start"], entries[0]["data"] = place(bytes(mini)), bytes(mini)
    for e in big:
        e["start"] = place(e["data"])

    raw_directory = bytearray()
    for e in entries:
        name = e["name"].encode("utf-16-le") + b"\0\0"
        raw = bytearray(128)
        raw[:len(name)] = name
        struct.pack_into("<HBB", raw, 0x40, len(name), e["kind"], 1)
        struct.pack_into("<III", raw, 0x44, FREE, e["right"], e["child"])
        struct.pack_into("<IQ", raw, 0x74, e["start"] if e["kind"] != 1 else 0, len(e["data"]))
        raw_directory += raw
    while len(raw_directory) < directory_sectors * SECTOR:
        blank = bytearray(128)
        struct.pack_into("<III", blank, 0x44, FREE, FREE, FREE)
        raw_directory += blank
    body[directory_offset:directory_offset + len(raw_directory)] = raw_directory

    fat += [FREE] * (fat_sectors * (SECTOR // 4) - len(fat))
    header = bytearray(SECTOR)
    header[:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<HHHHH", header, 0x18, 0x3E, 3, 0xFFFE, 9, 6)
    struct.pack_into("<IIIIIIII", header, 0x2C, fat_sectors, directory_at, 0, CUTOFF, mini_fat_at, mini_fat_sectors, END, 0)
    struct.pack_into("<109I", header, 0x4C, *(list(range(fat_sectors)) + [FREE] * (109 - fat_sectors)))
    return bytes(header) + struct.pack(f"<{len(fat)}I", *fat) + bytes(body)


def _u(text: str) -> bytes:
    return text.encode("utf-16-le")


def _properties(header: int, values: dict[tuple[int, int], bytes]) -> bytes:
    out = bytearray(header)
    for (ident, kind), value in values.items():
        out += struct.pack("<HHI", kind, ident, 6) + value.ljust(8, b"\0")
    return bytes(out)


def _filetime(when: datetime) -> bytes:
    return struct.pack("<Q", int((when - datetime(1601, 1, 1, tzinfo=timezone.utc)).total_seconds() * 10_000_000))


def outlook_message(*, subject="Draft lease", sender=("Priya Rao", "priya@acme.example"), to=(("", "counsel@firm.example"),), cc=(),
                    body="Please see the draft.", html=None, message_id="<m1@acme.example>", reply_to=None, references=None,
                    sent=datetime(2026, 3, 2, 4, 45, tzinfo=timezone.utc), attachments=(), headers=None, exchange_sender=False) -> bytes:
    """A .msg as Outlook saves one. ``attachments`` are (file name, bytes, mime type, content id or None)."""
    tree: dict = {"__substg1.0_0037001F": _u(subject), "__substg1.0_0C1A001F": _u(sender[0])}
    if exchange_sender:
        tree["__substg1.0_0C1F001F"] = _u("/o=ExchangeLabs/ou=Exchange Administrative Group/cn=Recipients/cn=priya")
        tree["__substg1.0_5D01001F"] = _u(sender[1])
    else:
        tree["__substg1.0_0C1F001F"] = _u(sender[1])
    if body is not None:
        tree["__substg1.0_1000001F"] = _u(body)
    if html is not None:
        tree["__substg1.0_10130102"] = html.encode()
    for prop, value in (("1035", message_id), ("1042", reply_to), ("1039", references), ("007D", headers)):
        if value:
            tree[f"__substg1.0_{prop}001F"] = _u(value)
    tree["__properties_version1.0"] = _properties(32, {(0x0039, 0x0040): _filetime(sent)} if sent else {})
    people = [(1, n, a) for n, a in to] + [(2, n, a) for n, a in cc]
    for i, (kind, name, address) in enumerate(people):
        tree[f"__recip_version1.0_#{i:08X}"] = {
            "__substg1.0_3001001F": _u(name or address), "__substg1.0_39FE001F": _u(address),
            "__properties_version1.0": _properties(8, {(0x0C15, 0x0003): struct.pack("<I", kind)})}
    for i, (name, data, mime, content_id) in enumerate(attachments):
        storage = {"__substg1.0_37010102": data, "__substg1.0_3707001F": _u(name), "__substg1.0_370E001F": _u(mime),
                   "__properties_version1.0": _properties(8, {(0x3705, 0x0003): struct.pack("<I", 1)})}
        if content_id:
            storage["__substg1.0_3712001F"] = _u(content_id)
        tree[f"__attach_version1.0_#{i:08X}"] = storage
    return compound_file(tree)
