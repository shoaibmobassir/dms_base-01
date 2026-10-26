"""An agent's draft text, as a Word document (plan 34, G26).

A small, predictable subset of Markdown, because a lawyer will open the result in Word and edit it there:
``#``/``##``/``###`` headings, ``-``/``*`` bullets, ``1.`` numbered items, blank-line paragraphs and ``**bold**``.
Anything else is kept as plain text — never dropped, never interpreted.
"""
from __future__ import annotations

import io
import re

from docx import Document

_HEADING = re.compile(r"^(#{1,3})\s+(.*)$")
_BULLET = re.compile(r"^\s*[-*]\s+(.*)$")
_NUMBERED = re.compile(r"^\s*\d{1,3}[.)]\s+(.*)$")
_BOLD = re.compile(r"\*\*(.+?)\*\*")


def _runs(paragraph, text: str) -> None:
    at = 0
    for m in _BOLD.finditer(text):
        if m.start() > at:
            paragraph.add_run(text[at:m.start()])
        paragraph.add_run(m.group(1)).bold = True
        at = m.end()
    if at < len(text):
        paragraph.add_run(text[at:])


def blocks(text: str) -> list[tuple[str, str]]:
    """(style, text) for each block: heading1-3, bullet, number, paragraph. Lines of one paragraph are joined."""
    out: list[tuple[str, str]] = []
    para: list[str] = []

    def flush() -> None:
        if para:
            out.append(("paragraph", " ".join(s.strip() for s in para)))
            para.clear()

    for line in text.replace("\r\n", "\n").split("\n"):
        if not line.strip():
            flush()
            continue
        if m := _HEADING.match(line):
            flush()
            out.append((f"heading{len(m.group(1))}", m.group(2).strip()))
        elif m := _BULLET.match(line):
            flush()
            out.append(("bullet", m.group(1).strip()))
        elif m := _NUMBERED.match(line):
            flush()
            out.append(("number", m.group(1).strip()))
        else:
            para.append(line)
    flush()
    return out


_STYLE = {"heading1": "Heading 1", "heading2": "Heading 2", "heading3": "Heading 3", "bullet": "List Bullet", "number": "List Number"}


def render(title: str, text: str) -> bytes:
    doc = Document()
    doc.add_heading(title, level=0)
    for style, body in blocks(text):
        if style.startswith("heading"):
            doc.add_heading(body, level=int(style[-1]))
            continue
        p = doc.add_paragraph(style=_STYLE.get(style)) if style in _STYLE else doc.add_paragraph()
        _runs(p, body)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
