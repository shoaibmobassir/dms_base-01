"""
Word positions for scanned PDF pages.

Scanned pages carry no text layer, so the viewer cannot find a cited quote on
them. This module renders one page, reads it with OCR in word-box mode, and
returns each word with its box as fractions of the page (0..1), so the viewer
can draw highlights at any zoom. Results are cached by file hash and page.

Renders with PDFium in-process (``app.ingest.page_image``) and reads with Tesseract, a separate process, as ingest OCR
does.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from app.config import settings

RENDER_DPI = 200
OCR_TIMEOUT_SECONDS = 60


class WordsUnavailable(Exception):
    """OCR tools are missing or the page could not be read."""


def ocr_available() -> bool:
    from app.ingest import page_image

    return shutil.which("tesseract") is not None and page_image.available()


def _cache_path(pdf: bytes, page_number: int) -> Path:
    folder = Path(settings.object_store_root) / "render_cache"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{hashlib.sha256(pdf).hexdigest()}-p{page_number}-words.json"


def parse_tesseract_tsv(tsv: str, image_width: int, image_height: int) -> list[dict[str, Any]]:
    """Turn Tesseract TSV rows into words with page-relative boxes and a line key."""
    words: list[dict[str, Any]] = []
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row.get("level") != "5":
            continue
        text = (row.get("text") or "").strip()
        if not text:
            continue
        left, top = int(row["left"]), int(row["top"])
        width, height = int(row["width"]), int(row["height"])
        words.append({
            "text": text,
            "line": f'{row["block_num"]}.{row["par_num"]}.{row["line_num"]}',
            "x0": round(left / image_width, 5),
            "y0": round(top / image_height, 5),
            "x1": round((left + width) / image_width, 5),
            "y1": round((top + height) / image_height, 5),
        })
    return words


def page_words(pdf: bytes, page_number: int) -> dict[str, Any]:
    """OCR word boxes for one page (1-based). Cached."""
    cached = _cache_path(pdf, page_number)
    if cached.is_file():
        return json.loads(cached.read_text())
    if not ocr_available():
        raise WordsUnavailable("OCR tools are not installed on the server.")

    from app.ingest.page_image import PageImageError, render_png

    with tempfile.TemporaryDirectory(prefix="page-words-") as work:
        image = Path(work) / "page.png"
        try:
            width, height = render_png(pdf, page_number, image, dpi=RENDER_DPI)
        except PageImageError as exc:
            raise WordsUnavailable(str(exc)) from exc
        try:
            ocr = subprocess.run(
                ["tesseract", str(image), "stdout", "-l", "eng", "tsv"],
                check=True, capture_output=True, text=True, timeout=OCR_TIMEOUT_SECONDS,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            raise WordsUnavailable("The page could not be read.") from exc

    result = {"page": page_number, "words": parse_tesseract_tsv(ocr.stdout, width, height)}
    cached.write_text(json.dumps(result))
    return result
