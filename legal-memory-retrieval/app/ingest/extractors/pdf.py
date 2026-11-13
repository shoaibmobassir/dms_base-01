"""PDF text extractor using pypdf (BSD licensed) — page-aware.

Scanned pages have no text layer. They are rendered with PDFium (``app.ingest.page_image``) and read with Tesseract,
in the firm's OCR languages, when Tesseract is installed. Digital pages keep the embedded text.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

from pypdf import PdfReader

from app.ingest.extractors.types import ExtractedDocument, join_pages

log = logging.getLogger(__name__)

# A page with fewer letters than this is treated as a scan.
_MIN_LETTERS = 40


def _letter_count(text: str) -> int:
    return sum(ch.isalnum() for ch in text)


def _ocr_page(pdf_path: str, page_number: int, workdir: Path, languages: str = "eng") -> str:
    """Render one PDF page and read it with Tesseract. Empty string if that fails."""
    from app.ingest.page_image import PageImageError, render_png

    image = workdir / f"page-{page_number}.png"
    try:
        render_png(pdf_path, page_number, image)
    except PageImageError:
        log.warning("page render failed for %s page %s", pdf_path, page_number)
        return ""
    ocr = subprocess.run(
        ["tesseract", str(image), "stdout", "-l", languages],
        check=False,
        capture_output=True,
        timeout=120,
        text=True,
    )
    if ocr.returncode != 0:
        log.warning("ocr failed for %s page %s", pdf_path, page_number)
        return ""
    return (ocr.stdout or "").strip()


def _fill_scanned_pages(path: str, page_texts: list[str], languages: str | None = None) -> list[str]:
    from app.ingest import page_image
    from app.ingest.extractors.office import ocr_languages

    sparse = [i for i, text in enumerate(page_texts, start=1) if _letter_count(text) < _MIN_LETTERS]
    if not sparse:
        return page_texts
    if shutil.which("tesseract") is None or not page_image.available():
        # Not quiet: a scanned filing that cannot be searched is something an operator must hear about.
        log.warning("%d scanned pdf page(s) left without text: tesseract or pypdfium2 is not installed", len(sparse))
        return page_texts
    langs = ocr_languages(languages)
    filled = list(page_texts)
    with tempfile.TemporaryDirectory(prefix="pdf-ocr-") as tmp:
        workdir = Path(tmp)
        for number in sparse:
            text = _ocr_page(path, number, workdir, langs)
            if _letter_count(text) >= _MIN_LETTERS:
                filled[number - 1] = text
    return filled


class PdfExtractor:
    """Extract text from a PDF file with real page boundaries."""

    def extract(self, path: str) -> tuple[str, int]:
        """Legacy API: (full_text, page_count)."""
        doc = self.extract_structured(path)
        return doc.text, doc.page_count

    def __init__(self, ocr_languages: str | None = None):
        self.ocr_languages = ocr_languages

    def extract_structured(self, path: str) -> ExtractedDocument:
        reader = PdfReader(path)
        page_texts: list[str] = []
        for page in reader.pages:
            text = (page.extract_text() or "").strip()
            page_texts.append(text)
        if not page_texts:
            page_texts = [""]
        from app.config import settings

        if _firm_parser() == "nvidia":
            from app.ingest.extractors.nvidia_parse import parse_pdf_pages

            page_texts = parse_pdf_pages(path, page_texts, max_pages=settings.nvidia_parse_max_pages)
        # Pages still without text (scans the model did not read, or PDF_PARSER=text) go to OCR.
        page_texts = _fill_scanned_pages(path, page_texts, self.ocr_languages)
        doc = join_pages(page_texts)
        doc.mime_type = "application/pdf"
        doc.source_format = "pdf"
        return doc

    def extract_bytes(self, data: bytes) -> ExtractedDocument:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
            tmp.write(data)
            tmp.flush()
            return self.extract_structured(tmp.name)


def _firm_parser() -> str:
    """How the firm being served reads PDFs and scans (firms.pdf_parser, else PDF_PARSER)."""
    from app.embeddings.profiles import current_pdf_parser

    return current_pdf_parser()
