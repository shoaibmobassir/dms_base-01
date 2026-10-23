"""What may be uploaded, checked from the file's own bytes (not its name or the
client-declared content type)."""
from __future__ import annotations

import hashlib
import socket
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from app.config import settings

CHUNK = 1024 * 1024

_ZIP = b"PK\x03\x04"
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # legacy Office (doc/xls/ppt)

# extension -> accepted leading bytes (None = must look like text)
ALLOWED: dict[str, tuple[bytes, ...] | None] = {
    ".pdf": (b"%PDF-",),
    ".docx": (_ZIP,),
    ".xlsx": (_ZIP,),
    ".pptx": (_ZIP,),
    ".odt": (_ZIP,),
    ".doc": (_OLE,),
    ".xls": (_OLE,),
    ".ppt": (_OLE,),
    # scans and phone photos of documents (read with OCR)
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".tif": (b"II*\x00", b"MM\x00*"),
    ".tiff": (b"II*\x00", b"MM\x00*"),
    ".rtf": (b"{\\rtf",),
    ".txt": None,
    ".md": None,
    ".csv": None,
}


class UploadRejected(ValueError):
    """The upload violates the policy; the message is safe to show the user."""


@dataclass
class ScannedFile:
    sha256: str
    size: int


def check_type(name: str, head: bytes) -> None:
    ext = Path(name).suffix.lower()
    if ext in (".eml", ".msg"):
        raise UploadRejected(f"{name}: email files cannot be filed yet")
    if ext not in ALLOWED:
        raise UploadRejected(f"{name}: file type {ext or '(none)'} is not accepted")
    signatures = ALLOWED[ext]
    if signatures is None:
        if b"\x00" in head:
            raise UploadRejected(f"{name}: expected a text file but found binary content")
        return
    if not any(head.startswith(sig) for sig in signatures):
        raise UploadRejected(f"{name}: content does not match its {ext} extension")


def hash_and_measure(name: str, fileobj: BinaryIO, max_bytes: int) -> ScannedFile:
    """Stream the file once: type check on the first bytes, SHA-256, size cap."""
    fileobj.seek(0)
    digest = hashlib.sha256()
    size = 0
    first = True
    while chunk := fileobj.read(CHUNK):
        if first:
            check_type(name, chunk[:8192])
            first = False
        size += len(chunk)
        if size > max_bytes:
            raise UploadRejected(f"{name}: larger than the {max_bytes // (1024 * 1024)} MB limit")
        digest.update(chunk)
    if first:
        raise UploadRejected(f"{name}: file is empty")
    fileobj.seek(0)
    return ScannedFile(sha256=digest.hexdigest(), size=size)


def scan_for_malware(data: bytes) -> str | None:
    """Return a signature name if the scanner flags ``data``; None if clean or scanning is off.

    Talks to a ClamAV daemon with its INSTREAM protocol (no client library needed).
    Scanner errors raise, so an unavailable scanner never silently passes a file.
    """
    if settings.malware_scanner == "off":
        return None
    if settings.malware_scanner != "clamd":
        raise RuntimeError(f"unknown MALWARE_SCANNER {settings.malware_scanner!r}")
    with socket.create_connection((settings.clamd_host, settings.clamd_port), timeout=60) as sock:
        sock.sendall(b"zINSTREAM\0")
        for i in range(0, len(data), CHUNK):
            part = data[i : i + CHUNK]
            sock.sendall(struct.pack("!L", len(part)) + part)
        sock.sendall(struct.pack("!L", 0))
        reply = b""
        while not reply.endswith(b"\0"):
            got = sock.recv(4096)
            if not got:
                break
            reply += got
    text = reply.rstrip(b"\0").decode(errors="replace")
    if text.endswith("OK"):
        return None
    if "FOUND" in text:
        return text.split(":", 1)[-1].replace("FOUND", "").strip() or "malware"
    raise RuntimeError(f"malware scanner error: {text}")


# ── zip uploads ──────────────────────────────────────────────────────────────

ZIP_MAX_ENTRIES = 5000
_ZIP_SKIP_NAMES = {".ds_store", "thumbs.db", "desktop.ini"}


def is_zip_upload(name: str) -> bool:
    return Path(name).suffix.lower() == ".zip"


def expand_zip(name: str, fileobj: BinaryIO, *, max_file_bytes: int, max_total_bytes: int) -> tuple[list[tuple[str, BinaryIO]], list[dict]]:
    """The files inside an uploaded zip, each under the folder path it has in the zip (below a folder named
    after the zip), plus what was left out and why.

    Guards: only the accepted file types (checked from each entry's own bytes), no absolute or ``..`` paths,
    no zip inside a zip, entry count and total uncompressed size capped (a "zip bomb" is refused before it
    is unpacked: sizes come from the zip's directory, and reading stops at the cap regardless of what the
    directory claims), encrypted entries skipped.
    """
    import io
    import zipfile

    fileobj.seek(0)
    try:
        archive = zipfile.ZipFile(fileobj)
    except zipfile.BadZipFile as exc:
        raise UploadRejected(f"{name}: not a readable zip file") from exc
    root = Path(name).stem.strip() or "archive"
    infos = [i for i in archive.infolist() if not i.is_dir()]
    if len(infos) > ZIP_MAX_ENTRIES:
        raise UploadRejected(f"{name}: holds {len(infos)} files; at most {ZIP_MAX_ENTRIES} per zip")
    if sum(i.file_size for i in infos) > max_total_bytes:
        raise UploadRejected(f"{name}: unpacks to more than the {max_total_bytes // (1024 * 1024)} MB limit for one upload")
    files: list[tuple[str, BinaryIO]] = []
    skipped: list[dict] = []
    total = 0
    for info in infos:
        parts = [p for p in info.filename.replace("\\", "/").split("/") if p]
        entry = "/".join(parts)
        base = parts[-1] if parts else ""
        if not parts or any(p in (".", "..") for p in parts) or info.filename.startswith(("/", "\\")):
            skipped.append({"path": info.filename, "reason": "unsafe path"})
            continue
        if parts[0] == "__MACOSX" or base.lower() in _ZIP_SKIP_NAMES or base.startswith("._"):
            continue  # operating-system clutter, not documents
        if info.flag_bits & 0x1:
            skipped.append({"path": entry, "reason": "password-protected"})
            continue
        if Path(base).suffix.lower() == ".zip":
            skipped.append({"path": entry, "reason": "a zip inside a zip is not unpacked"})
            continue
        if info.file_size > max_file_bytes:
            skipped.append({"path": entry, "reason": f"larger than {max_file_bytes // (1024 * 1024)} MB"})
            continue
        with archive.open(info) as src:
            data = src.read(max_file_bytes + 1)
        if len(data) > max_file_bytes:
            skipped.append({"path": entry, "reason": f"larger than {max_file_bytes // (1024 * 1024)} MB"})
            continue
        total += len(data)
        if total > max_total_bytes:
            raise UploadRejected(f"{name}: unpacks to more than the {max_total_bytes // (1024 * 1024)} MB limit for one upload")
        if not data:
            skipped.append({"path": entry, "reason": "empty file"})
            continue
        try:
            check_type(base, data[:8192])
        except UploadRejected as exc:
            skipped.append({"path": entry, "reason": str(exc).split(": ", 1)[-1]})
            continue
        files.append((f"{root}/{entry}", io.BytesIO(data)))
    return files, skipped

