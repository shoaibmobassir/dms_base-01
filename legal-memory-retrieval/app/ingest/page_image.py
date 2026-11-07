"""One PDF page as a PNG image, for OCR (ingest of scanned pages, word boxes for highlights on them).

Rendered in-process with PDFium through pypdfium2 (Apache-2.0 OR BSD-3-Clause; PDFium BSD-3-Clause). This replaced
Poppler's ``pdftoppm`` (GPL), which also was not installed in the production image, so scanned pages there got no text.
"""
from __future__ import annotations

from pathlib import Path

RENDER_DPI = 200


class PageImageError(Exception):
    """The page could not be rendered (no such page, or a damaged file)."""


def available() -> bool:
    try:
        import pypdfium2  # noqa: F401
    except ImportError:
        return False
    return True


def render_png(pdf: bytes | str | Path, page_number: int, out: Path, dpi: int = RENDER_DPI) -> tuple[int, int]:
    """Render page ``page_number`` (1-based) of ``pdf`` (bytes or a path) to ``out``; returns (width, height)."""
    import pypdfium2 as pdfium

    try:
        doc = pdfium.PdfDocument(pdf if isinstance(pdf, bytes) else str(pdf))
    except pdfium.PdfiumError as exc:
        raise PageImageError("The file could not be opened as a PDF.") from exc
    try:
        if not 1 <= page_number <= len(doc):
            raise PageImageError("That page does not exist.")
        page = doc[page_number - 1]
        try:
            image = page.render(scale=dpi / 72, grayscale=True).to_pil()
        finally:
            page.close()
        image.save(out, format="PNG")
        return image.width, image.height
    finally:
        doc.close()
