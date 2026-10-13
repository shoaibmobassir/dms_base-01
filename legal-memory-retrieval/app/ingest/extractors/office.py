"""Text from the other files a law firm keeps (plan 21 S8): spreadsheets, slides, RTF, email
files, legacy Office formats, and pictures of documents.

No new libraries: openpyxl (already a dependency) for .xlsx, the standard library's zip
and email packages plus lxml for .pptx and .eml, a small RTF reader, the existing PDF
renderer (Gotenberg / LibreOffice, run as a separate service) for legacy formats, and the
Tesseract program for pictures. Every extractor degrades to "stored, no text" rather than
failing the upload: a file that cannot be read is still filed, versioned and findable by
its name and profile.
"""
from __future__ import annotations

import io
import logging
import re
import shutil
import subprocess
import tempfile
import zipfile
from email import policy
from email.parser import BytesParser
from pathlib import Path

from app.ingest.extractors.types import ExtractedDocument, join_pages

log = logging.getLogger(__name__)

MAX_CELLS = 200_000        # per workbook: a data dump is indexed up to here, then cut
MAX_TEXT = 2_000_000       # per document
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".tif": "image/tiff", ".tiff": "image/tiff"}
LEGACY_MIME = {".doc": "application/msword", ".xls": "application/vnd.ms-excel", ".ppt": "application/vnd.ms-powerpoint",
               ".odt": "application/vnd.oasis.opendocument.text"}


def _doc(pages: list[str], mime: str, source_format: str) -> ExtractedDocument:
    pages = [p[:MAX_TEXT] for p in pages] or [""]
    doc = join_pages(pages)
    doc.mime_type = mime
    doc.source_format = source_format
    return doc


# ── spreadsheets ─────────────────────────────────────────────────────────────

def extract_xlsx(data: bytes) -> ExtractedDocument:
    """One page per sheet: the sheet's name, then its rows with cells separated by tabs."""
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    pages: list[str] = []
    cells = 0
    try:
        for sheet in book.worksheets:
            lines = [sheet.title]
            for row in sheet.iter_rows(values_only=True):
                values = ["" if v is None else str(v).strip() for v in row]
                while values and not values[-1]:
                    values.pop()
                if not values:
                    continue
                cells += len(values)
                lines.append("\t".join(values))
                if cells > MAX_CELLS:
                    lines.append("[The rest of this workbook is not indexed.]")
                    break
            pages.append("\n".join(lines))
            if cells > MAX_CELLS:
                break
    finally:
        book.close()
    return _doc(pages, XLSX_MIME, "xlsx")


# ── slides ───────────────────────────────────────────────────────────────────

_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _slide_text(xml: bytes) -> str:
    from lxml import etree

    root = etree.fromstring(xml)
    paragraphs = []
    for p in root.iter(f"{_A}p"):
        text = "".join(t.text or "" for t in p.iter(f"{_A}t")).strip()
        if text:
            paragraphs.append(text)
    return "\n".join(paragraphs)


def extract_pptx(data: bytes) -> ExtractedDocument:
    """One page per slide, in presentation order, with the speaker's notes after the slide's text."""
    pages: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()

        def number(name: str) -> int:
            m = re.search(r"(\d+)\.xml$", name)
            return int(m.group(1)) if m else 0

        slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=number)
        for name in slides:
            text = _slide_text(z.read(name))
            notes = f"ppt/notesSlides/notesSlide{number(name)}.xml"
            if notes in names:
                note_text = _slide_text(z.read(notes))
                if note_text:
                    text = f"{text}\n\nNotes:\n{note_text}" if text else f"Notes:\n{note_text}"
            pages.append(text)
    return _doc(pages, PPTX_MIME, "pptx")


# ── RTF ──────────────────────────────────────────────────────────────────────

_RTF_SKIP = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "header", "footer", "generator", "themedata", "datastore",
             "object", "listtable", "listoverridetable", "rsidtbl", "latentstyles", "xmlnstbl", "fldinst"}
_RTF_BREAKS = {"par": "\n", "line": "\n", "sect": "\n\n", "page": "\f", "tab": "\t", "cell": "\t", "row": "\n",
               "emdash": "—", "endash": "–", "lquote": "‘", "rquote": "’", "ldblquote": "“", "rdblquote": "”", "bullet": "•"}
_RTF_TOKEN = re.compile(r"\\([a-z]{1,32})(-?\d{1,10})?[ ]?|\\'([0-9a-fA-F]{2})|\\([^a-z])|([{}])|[\r\n]+|(.)", re.I | re.S)


def rtf_to_text(data: bytes) -> str:
    """Plain text of an RTF file: its words and paragraph breaks, without fonts, pictures or field codes."""
    raw = data.decode("latin-1")
    out: list[str] = []
    stack: list[bool] = []      # is the enclosing group skipped?
    skipping = False
    uc_skip = 0                 # characters to drop after a \uN (its ANSI fallback)
    for m in _RTF_TOKEN.finditer(raw):
        word, arg, hexcode, symbol, brace, char = m.groups()
        if brace == "{":
            stack.append(skipping)
        elif brace == "}":
            skipping = stack.pop() if stack else False
        elif symbol is not None:
            if symbol == "*":          # {\*\destination …}: not document text
                skipping = True
            elif not skipping and symbol in "{}\\":
                out.append(symbol)
            elif not skipping and symbol == "~":
                out.append("\u00a0")
        elif word is not None:
            key = word.lower()
            if key in _RTF_SKIP:
                skipping = True
            elif skipping:
                continue
            elif key in _RTF_BREAKS:
                out.append(_RTF_BREAKS[key])
            elif key == "u" and arg is not None:
                code = int(arg)
                out.append(chr(code + 65536 if code < 0 else code))
                uc_skip = 1
        elif hexcode is not None:
            if uc_skip:
                uc_skip -= 1
            elif not skipping:
                out.append(bytes([int(hexcode, 16)]).decode("cp1252", errors="replace"))
        elif char is not None:
            if uc_skip:
                uc_skip -= 1
            elif not skipping:
                out.append(char)
    text = "".join(out)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", text)).strip()


def extract_rtf(data: bytes) -> ExtractedDocument:
    return _doc(rtf_to_text(data).split("\f"), "application/rtf", "rtf")


# ── email files ──────────────────────────────────────────────────────────────

def html_to_text(html: str) -> str:
    """Readable text from an HTML email body: block tags become line breaks, scripts and styles go."""
    from lxml import html as lxml_html

    try:
        root = lxml_html.fromstring(html)
    except Exception:  # noqa: BLE001 - malformed mail is common; fall back to stripping tags
        return re.sub(r"<[^>]+>", " ", html)
    for bad in root.xpath("//script|//style|//head"):
        bad.getparent().remove(bad)
    for br in root.xpath("//br"):
        br.tail = "\n" + (br.tail or "")
    for block in root.xpath("//p|//div|//tr|//li|//h1|//h2|//h3|//h4|//blockquote"):
        block.tail = "\n" + (block.tail or "")
    text = root.text_content()
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t\u00a0]+", " ", text)).strip()


def extract_eml(data: bytes) -> ExtractedDocument:
    """An .eml file as one readable page: who, when, subject, the body, and the names of its attachments."""
    msg = BytesParser(policy=policy.default).parsebytes(data)
    body = msg.get_body(preferencelist=("plain", "html"))
    text = ""
    if body is not None:
        try:
            content = body.get_content()
        except (LookupError, UnicodeDecodeError):
            content = (body.get_payload(decode=True) or b"").decode("utf-8", errors="replace")
        text = html_to_text(content) if body.get_content_type() == "text/html" else str(content).strip()
    attachments = [part.get_filename() for part in msg.iter_attachments() if part.get_filename()]
    head = [f"{label}: {msg[name]}" for label, name in (("From", "from"), ("To", "to"), ("Cc", "cc"), ("Date", "date"), ("Subject", "subject"))
            if msg[name]]
    if attachments:
        head.append("Attachments: " + ", ".join(attachments))
    return _doc(["\n".join(head) + ("\n\n" + text if text else "")], "message/rfc822", "email")


def extract_msg(data: bytes) -> ExtractedDocument:
    """An Outlook .msg file as one readable page, laid out like an .eml."""
    from app.mail.msg import read_msg

    m = read_msg(data)

    def people(group: list[dict]) -> str:
        return ", ".join(f"{p['name']} <{p['address']}>" if p["name"] else p["address"] for p in group)

    sender = f"{m.from_name} <{m.from_address}>" if m.from_name and m.from_address else (m.from_name or m.from_address)
    head = [f"{label}: {value}" for label, value in (("From", sender), ("To", people(m.to)), ("Cc", people(m.cc)),
                                                     ("Date", m.sent_at.strftime("%a, %d %b %Y %H:%M:%S %z") if m.sent_at else ""),
                                                     ("Subject", m.subject)) if value]
    names = [a.filename for a in m.attachments if not a.inline]
    if names:
        head.append("Attachments: " + ", ".join(names))
    return _doc(["\n".join(head) + ("\n\n" + m.body if m.body else "")], "application/vnd.ms-outlook", "email")


# ── legacy Office formats ────────────────────────────────────────────────────

def extract_via_pdf(filename: str, data: bytes) -> ExtractedDocument | None:
    """.doc, .xls, .ppt, .odt: converted to PDF by the renderer the viewer already uses, then read as a PDF
    (so they also get real pages). None when no converter is reachable: the file is still stored."""
    from app.documents.pdf_render import CONVERTIBLE_SUFFIXES, RenderUnavailable, _gotenberg, converter_path
    from app.config import settings
    from app.ingest.extractors.pdf import PdfExtractor

    suffix = Path(filename).suffix.lower()
    pdf: bytes | None = None
    try:
        if settings.gotenberg_url:
            pdf = _gotenberg(data, suffix)
        if pdf is None and suffix in CONVERTIBLE_SUFFIXES:
            from app.documents.pdf_render import to_pdf

            pdf = to_pdf(data, None, filename) if converter_path() else None
    except RenderUnavailable:
        pdf = None
    if not pdf:
        return None
    doc = PdfExtractor().extract_bytes(pdf)
    doc.mime_type = LEGACY_MIME.get(suffix, "application/octet-stream")
    doc.source_format = suffix.lstrip(".")
    return doc


# ── pictures of documents ────────────────────────────────────────────────────

def ocr_languages(wanted: str | None = None) -> str:
    """The languages to read, limited to what this server's Tesseract has (always at least English)."""
    wanted = wanted or "eng"
    try:
        listed = subprocess.run(["tesseract", "--list-langs"], check=False, capture_output=True, text=True, timeout=20)
        have = {line.strip() for line in listed.stdout.splitlines()[1:] if line.strip()}
    except (OSError, subprocess.SubprocessError):
        have = set()
    langs = [lang for lang in re.split(r"[+,\s]+", wanted) if lang and (not have or lang in have)]
    return "+".join(langs) or "eng"


def extract_image(filename: str, data: bytes, languages: str | None = None) -> ExtractedDocument | None:
    """A scan or phone photo read with Tesseract. None when Tesseract is not installed or finds nothing."""
    if shutil.which("tesseract") is None:
        log.info("picture %s stored without text: tesseract is not installed", filename)
        return None
    suffix = Path(filename).suffix.lower()
    with tempfile.TemporaryDirectory(prefix="img-ocr-") as tmp:
        source = Path(tmp) / f"image{suffix}"
        source.write_bytes(data)
        try:
            run = subprocess.run(["tesseract", str(source), "stdout", "-l", ocr_languages(languages)],
                                 check=False, capture_output=True, text=True, timeout=180)
        except (OSError, subprocess.SubprocessError):
            return None
    if run.returncode != 0:
        log.warning("ocr failed for picture %s: %s", filename, (run.stderr or "")[:200])
        return None
    text = (run.stdout or "").strip()
    if not text:
        return None
    return _doc([page for page in text.split("\f") if page.strip()] or [text], IMAGE_MIME.get(suffix, "image/*"), "image")
