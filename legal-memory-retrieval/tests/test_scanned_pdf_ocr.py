"""A scanned PDF (pages that are only pictures) is read with OCR at upload and its words can be located for
highlights. Rendering is PDFium in-process (no pdftoppm): the production image had neither, so scanned filings there
were stored without any text and could not be found."""
from __future__ import annotations

import io
import shutil

import pytest

from app.ingest import page_image
from app.ingest.extractors.dispatch import extract_from_bytes

pytestmark = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract is not installed")


def _scanned_pdf(lines: list[str]) -> bytes:
    """A two-page PDF whose pages are only images (no text layer), like a scanner makes."""
    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 56)
    except OSError:
        pytest.skip("no font to draw the test page with")
    pages = []
    for text in lines:
        page = Image.new("RGB", (1700, 2200), "white")
        for i, line in enumerate(text.split("\n")):
            ImageDraw.Draw(page).text((120, 300 + i * 110), line, fill="black", font=font)
        pages.append(page)
    out = io.BytesIO()
    pages[0].save(out, format="PDF", save_all=True, append_images=pages[1:], resolution=200)
    return out.getvalue()


def test_a_scanned_pdf_is_read_page_by_page():
    pdf = _scanned_pdf(["IN THE HIGH COURT OF DELHI\nWRIT PETITION NO 4471 OF 2026\nBETWEEN THE PETITIONER AND RESPONDENTS",
                        "AFFIDAVIT OF SERVICE ON RESPONDENT\nSERVED BY REGISTERED POST ON 3 MARCH\nDEPONENT VERIFIED AT NEW DELHI"])
    from pypdf import PdfReader

    assert not (PdfReader(io.BytesIO(pdf)).pages[0].extract_text() or "").strip()  # truly no text layer
    doc = extract_from_bytes("filing.pdf", pdf, ocr_languages="eng")
    assert doc.page_count == 2
    assert "4471" in doc.pages[0].text and "PETITION" in doc.pages[0].text.upper()
    assert "AFFIDAVIT" in doc.pages[1].text.upper()


def test_words_on_a_scanned_page_have_boxes_for_highlights(tmp_path, monkeypatch):
    from app.config import settings
    from app.documents import page_words

    monkeypatch.setattr(settings, "object_store_root", str(tmp_path))
    pdf = _scanned_pdf(["ORDER DATED 12 MARCH 2026"])
    words = page_words.page_words(pdf, 1)["words"]
    hit = next(w for w in words if w["text"].upper().startswith("MARCH"))
    assert 0 < hit["x0"] < hit["x1"] < 1 and 0 < hit["y0"] < hit["y1"] < 1
    with pytest.raises(page_words.WordsUnavailable):
        page_words.page_words(pdf, 5)  # no such page


def test_rendering_refuses_what_is_not_a_pdf(tmp_path):
    with pytest.raises(page_image.PageImageError):
        page_image.render_png(b"not a pdf", 1, tmp_path / "x.png")
