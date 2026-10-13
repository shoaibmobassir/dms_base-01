"""Unified document extraction: every accepted file type → ExtractedDocument.

A file that cannot be read (no converter, a damaged file, a type with no text) is still returned as one
placeholder page, so it is stored, versioned and findable by name and profile.
"""
from __future__ import annotations

from pathlib import Path

from app.ingest.extractors.docx import DocxExtractor
from app.ingest.extractors.pdf import PdfExtractor
from app.ingest.extractors.types import ExtractedDocument, join_pages

PDF_EXT = {".pdf"}
DOCX_EXT = {".docx"}
TEXT_EXT = {".txt", ".md", ".csv", ".json", ".html", ".xml"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}
LEGACY_EXT = {".doc", ".xls", ".ppt", ".odt"}


def _other(filename: str, ext: str, data: bytes, ocr_languages: str | None) -> ExtractedDocument | None:
    """Spreadsheets, slides, RTF, email files, legacy Office files and pictures. None = stored without text."""
    import logging

    from app.ingest.extractors import office

    try:
        if ext == ".xlsx":
            return office.extract_xlsx(data)
        if ext == ".pptx":
            return office.extract_pptx(data)
        if ext == ".rtf":
            return office.extract_rtf(data)
        if ext == ".eml":
            return office.extract_eml(data)
        if ext == ".msg":
            return office.extract_msg(data)
        if ext in LEGACY_EXT:
            return office.extract_via_pdf(filename, data)
        if ext in IMAGE_EXT:
            return office.extract_image(filename, data, ocr_languages)
    except Exception:  # noqa: BLE001 - a damaged file must not fail the upload; it is stored without text
        logging.getLogger(__name__).warning("could not read %s; stored without text", filename, exc_info=True)
    return None


def extract_from_bytes(filename: str, data: bytes, ocr_languages: str | None = None) -> ExtractedDocument:
    ext = Path(filename).suffix.lower()
    if ext in PDF_EXT:
        return PdfExtractor().extract_bytes(data)
    if ext in DOCX_EXT:
        return DocxExtractor().extract_bytes(data)
    other = _other(filename, ext, data, ocr_languages)
    if other is not None:
        return other
    if ext in TEXT_EXT or ext == "":
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1", errors="replace")
        # Pseudo-pages for plain text
        page_texts: list[str] = []
        chunk = 3000
        for i in range(0, max(1, len(text)), chunk):
            page_texts.append(text[i : i + chunk])
        doc = join_pages(page_texts if text else [""])
        doc.mime_type = "text/plain"
        doc.source_format = "text"
        return doc
    # Unsupported binary placeholder (still one page)
    placeholder = f"[Binary artifact stored: {filename}; text extraction not available]"
    doc = join_pages([placeholder])
    doc.mime_type = "application/octet-stream"
    doc.source_format = "binary"
    return doc


def extract_from_path(path: str) -> ExtractedDocument:
    p = Path(path)
    return extract_from_bytes(p.name, p.read_bytes())
