"""
PDF rendering for the in-app document viewer.

PDFs pass through unchanged. Word and other office files are converted by the
Gotenberg service (``GOTENBERG_URL``, a separate container running LibreOffice) or,
failing that, a LibreOffice binary run as a separate process if one is installed.
Nothing is bundled or linked. Results are cached by content hash so a document is
converted once.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.config import settings

PDF_MIME = "application/pdf"
CONVERTIBLE_SUFFIXES = {".docx", ".doc", ".odt", ".rtf", ".txt", ".xlsx", ".pptx"}
CONVERT_TIMEOUT_SECONDS = 90
_MAC_APP_BINARY = "/Applications/LibreOffice.app/Contents/MacOS/soffice"


class RenderUnavailable(Exception):
    """The file cannot be shown as PDF on this server."""


def converter_path() -> str | None:
    configured = os.environ.get("OFFICE_CONVERTER_PATH")
    if configured and Path(configured).is_file():
        return configured
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    return _MAC_APP_BINARY if Path(_MAC_APP_BINARY).is_file() else None


def _cache_key(digest: str) -> str:
    # In the object store, so a preview made by an ingest worker is found by every API host (on the local store this
    # is the same render_cache folder as before).
    return f"render_cache/{digest}.pdf"


def _cached(digest: str) -> bytes | None:
    from app.storage.object_store import get_object_store

    store = get_object_store()
    try:
        return store.get(_cache_key(digest)) if store.exists(_cache_key(digest)) else None
    except Exception:  # noqa: BLE001 — a cache miss, not an error
        return None


def forget(digest: str) -> None:
    """Drop the cached preview of a file that has been purged: its pages must not outlive it."""
    from app.storage.object_store import get_object_store

    try:
        get_object_store().delete(_cache_key(digest))
    except FileNotFoundError:
        pass


def _remember(digest: str, pdf: bytes) -> None:
    from app.storage.object_store import get_object_store

    try:
        get_object_store().put(_cache_key(digest), pdf, content_type=PDF_MIME)
    except Exception:  # noqa: BLE001 — the preview is still returned; the next view converts again
        pass


def _is_pdf(data: bytes, mime: str | None, filename: str) -> bool:
    return data[:5] == b"%PDF-" or mime == PDF_MIME or filename.lower().endswith(".pdf")


def _gotenberg(data: bytes, suffix: str) -> bytes | None:
    """Convert through Gotenberg; None when the service is unreachable (fall back to local)."""
    import httpx

    url = settings.gotenberg_url.rstrip("/") + "/forms/libreoffice/convert"
    try:
        resp = httpx.post(url, files={"files": (f"document{suffix}", data)}, timeout=CONVERT_TIMEOUT_SECONDS)
    except httpx.HTTPError:
        return None
    if resp.status_code != 200 or resp.content[:5] != b"%PDF-":
        raise RenderUnavailable("The document could not be converted for viewing.")
    return resp.content


def to_pdf(data: bytes, mime: str | None, filename: str) -> bytes:
    """Return PDF bytes for the viewer, converting office files when possible."""
    if _is_pdf(data, mime, filename):
        return data

    suffix = Path(filename).suffix.lower()
    if suffix not in CONVERTIBLE_SUFFIXES:
        raise RenderUnavailable(f"{suffix or 'This file type'} cannot be shown as pages.")

    digest = hashlib.sha256(data).hexdigest()
    cached = _cached(digest)
    if cached is not None:
        return cached

    if settings.gotenberg_url:
        pdf = _gotenberg(data, suffix)
        if pdf is not None:
            _remember(digest, pdf)
            return pdf

    binary = converter_path()
    if binary is None:
        raise RenderUnavailable("No document converter is available on the server.")

    with tempfile.TemporaryDirectory(prefix="render-") as work:
        source = Path(work) / f"source{suffix}"
        source.write_bytes(data)
        try:
            subprocess.run(
                [
                    binary,
                    "--headless",
                    "--norestore",
                    f"-env:UserInstallation=file://{work}/profile",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    work,
                    str(source),
                ],
                check=True,
                capture_output=True,
                timeout=CONVERT_TIMEOUT_SECONDS,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            raise RenderUnavailable("The document could not be converted for viewing.") from exc
        produced = Path(work) / "source.pdf"
        if not produced.is_file():
            raise RenderUnavailable("The document could not be converted for viewing.")
        pdf = produced.read_bytes()

    _remember(digest, pdf)
    return pdf
