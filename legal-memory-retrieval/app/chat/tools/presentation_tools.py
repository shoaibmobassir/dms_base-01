"""Slide decks from the Assistant (plan 38, phase 3): the ``create_presentation`` tool.

The model writes an outline (slides of a few kinds, each with speaker notes and the documents it relies on); this
module lays it out with python-pptx (MIT; see docs/legal/IP_ORIGIN_RECORD.md) into a 16:9 deck a lawyer can present
and keep editing: real PowerPoint text, tables and charts (charts stay editable, with their data in the file), slide
numbers, a source line on slides that rely on firm documents, and a closing Sources slide. Long lists and tables
continue onto further slides instead of shrinking off the page. When the firm has a presentation template (the
setting ``PRESENTATION_TEMPLATE_PATH``, or a ``.pptx`` in the firm's template library with "template" in its title),
the deck uses its theme, fonts and master.
"""
from __future__ import annotations

import io
import logging
import re
from datetime import date
from typing import Any

from app.chat.tools.document_tools import DocIndex

log = logging.getLogger(__name__)

PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
MAX_SLIDES = 40          # slides the model may ask for
MAX_RENDERED = 60        # after long lists and tables continue onto further slides
BULLETS_PER_SLIDE = 7
TABLE_ROWS_PER_SLIDE = 9
MAX_COLUMNS = 8
MAX_TEXT = 400           # characters per bullet, cell or quote

INK = (0x1F, 0x1A, 0x17)
ACCENT = (0x7A, 0x1F, 0x3D)
MUTED = (0x6B, 0x63, 0x5E)
BAND = (0xF4, 0xEF, 0xEB)
FONT = "Arial"  # without a firm template: a face every machine has (the default theme's Calibri is not on macOS)

CREATE_PRESENTATION = {
    "type": "function",
    "function": {
        "name": "create_presentation",
        "description": (
            "Build a PowerPoint slide deck (.pptx) from an outline, for a client meeting, a partner briefing, a "
            "hearing or a pitch. Use when the user asks for slides, a deck or a presentation. Keep each slide to one "
            "point: a short heading and at most about 6 bullets of a few words; put what the presenter will say in "
            "notes. Name the documents a slide relies on in its sources (doc-N labels), so the deck carries a "
            "source line and a Sources slide. Use a chart only for real numbers from the documents. Make the "
            "number of slides asked for; section slides are dividers for decks of ten slides or more, never a "
            "second slide on the same topic."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Deck title (also the file name)."},
                "subtitle": {"type": "string", "description": "Line under the title: audience, matter or date."},
                "agenda": {"type": "boolean", "description": "Add an agenda slide listing the section slides."},
                "slides": {
                    "type": "array",
                    "description": "The slides, in order (after the title slide, which is made from title/subtitle).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "kind": {"type": "string",
                                     "enum": ["section", "bullets", "two_columns", "table", "chart", "quote"]},
                            "heading": {"type": "string"},
                            "bullets": {"type": "array", "description": "For bullets: one short line each; start "
                                        "a sub-point with \"- \".", "items": {"type": "string"}},
                            "left": {"type": "object", "description": "For two_columns: {heading, bullets}."},
                            "right": {"type": "object", "description": "For two_columns: {heading, bullets}."},
                            "table": {"type": "object", "description": "For table: {headers: [..], rows: [[..]]}."},
                            "chart": {"type": "object", "description": "For chart: {type: column|bar|line|pie, "
                                      "categories: [..], series: [{name, values: [numbers]}], unit}."},
                            "quote": {"type": "object", "description": "For quote: {text, source}."},
                            "notes": {"type": "string", "description": "Speaker notes: what to say on this slide."},
                            "sources": {"type": "array", "items": {"type": "string"},
                                        "description": "doc-N labels of the documents this slide relies on."},
                        },
                        "required": ["kind", "heading"],
                    },
                },
            },
            "required": ["title", "slides"],
        },
    },
}


# ---------------------------------------------------------------------------
# Outline -> slides (pure: no database, testable)
# ---------------------------------------------------------------------------

def _text(value: Any, limit: int = MAX_TEXT) -> str:
    s = " ".join(str(value or "").split())
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def _bullets(raw: Any) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for b in raw or []:
        if isinstance(b, dict):
            text, level = _text(b.get("text")), int(b.get("level") or 0)
        else:
            raw = str(b or "")
            level = 1 if raw.lstrip().startswith(("- ", "– ", "* ")) or raw.startswith("  ") else 0
            text = _text(raw.lstrip().lstrip("-–* ") if level else raw)
        if text:
            out.append((text, max(0, min(level, 2))))
    return out


def _chunks(items: list, size: int) -> list[list]:
    """Split evenly (8 bullets at 7 a slide make 4 + 4, not 7 + 1); one over the limit still fits."""
    if len(items) <= size + 1:
        return [items]
    parts = -(-len(items) // size)
    step = -(-len(items) // parts)
    return [items[i:i + step] for i in range(0, len(items), step)]


def _topic(heading: str) -> str:
    return re.sub(r"^\s*(\d+[.)]|[ivx]+[.)])\s*", "", heading or "", flags=re.I).strip().lower()


def expand_outline(slides: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Normalise the model's slides and split long ones. Returns (slides, warnings)."""
    warnings: list[str] = []
    out: list[dict[str, Any]] = []
    if len(slides) > MAX_SLIDES:
        warnings.append(f"Only the first {MAX_SLIDES} slides were made.")
    for raw in slides[:MAX_SLIDES]:
        if not isinstance(raw, dict):
            continue
        kind = raw.get("kind") if raw.get("kind") in ("section", "bullets", "two_columns", "table", "chart", "quote") \
            else "bullets"
        base = {"kind": kind, "heading": _text(raw.get("heading"), 120), "notes": str(raw.get("notes") or "")[:4000],
                "sources": [str(s) for s in raw.get("sources") or []][:10]}
        if kind == "bullets":
            parts = _chunks(_bullets(raw.get("bullets")), BULLETS_PER_SLIDE)
            for i, part in enumerate(parts):
                out.append({**base, "bullets": part, "continued": i > 0, "notes": base["notes"] if i == 0 else ""})
        elif kind == "table":
            table = raw.get("table") or {}
            headers = [_text(h, 60) for h in (table.get("headers") or [])][:MAX_COLUMNS]
            rows = [[_text(c, 160) for c in (r if isinstance(r, list) else [r])][: len(headers) or MAX_COLUMNS]
                    for r in table.get("rows") or []]
            if len(table.get("headers") or []) > MAX_COLUMNS:
                warnings.append(f"“{base['heading']}”: only the first {MAX_COLUMNS} columns fit on a slide.")
            for i, part in enumerate(_chunks(rows, TABLE_ROWS_PER_SLIDE)):
                out.append({**base, "headers": headers, "rows": part, "continued": i > 0,
                            "notes": base["notes"] if i == 0 else ""})
        elif kind == "chart":
            chart = raw.get("chart") or {}
            categories = [_text(c, 40) for c in chart.get("categories") or []][:24]
            series = []
            for s in chart.get("series") or []:
                try:
                    values = [float(v) for v in (s.get("values") or [])][: len(categories)]
                except (TypeError, ValueError):
                    warnings.append(f"“{base['heading']}”: a series had values that are not numbers; it was left out.")
                    continue
                if values:
                    series.append({"name": _text(s.get("name"), 40) or "Series", "values": values})
            ctype = chart.get("type") if chart.get("type") in ("column", "bar", "line", "pie") else "column"
            if ctype == "pie" and len(series) > 1:
                series = series[:1]
            if not categories or not series:
                warnings.append(f"“{base['heading']}”: the chart had no usable data, so its slide was left out.")
                continue
            out.append({**base, "chart_type": ctype, "categories": categories, "series": series,
                        "unit": _text(chart.get("unit"), 20)})
        elif kind == "two_columns":
            cols = []
            for side in ("left", "right"):
                col = raw.get(side) or {}
                cols.append({"heading": _text(col.get("heading"), 80), "bullets": _bullets(col.get("bullets"))[:9]})
            out.append({**base, "columns": cols})
        elif kind == "quote":
            q = raw.get("quote") or {}
            out.append({**base, "text": _text(q.get("text"), 600), "source": _text(q.get("source"), 160)})
        else:
            out.append(base)
    # A divider straight before a slide on the same topic adds nothing: fold it in (the agenda still lists it).
    folded: list[dict[str, Any]] = []
    for i, spec in enumerate(out):
        nxt = out[i + 1] if i + 1 < len(out) else None
        if spec["kind"] == "section" and nxt and nxt["kind"] != "section" and _topic(spec["heading"]) == _topic(nxt["heading"]):
            nxt["agenda_item"] = spec["heading"]
            if not nxt.get("notes"):
                nxt["notes"] = spec.get("notes", "")
            continue
        folded.append(spec)
    out = folded
    if len(out) > MAX_RENDERED:
        warnings.append(f"The deck was cut at {MAX_RENDERED} slides.")
        out = out[:MAX_RENDERED]
    return out, warnings


def render_presentation(title: str, subtitle: str, slides: list[dict[str, Any]], source_names: dict[str, str], *,
                        agenda: bool = False, template: bytes | None = None, firm_name: str = "") -> bytes:
    """Lay out normalised slides (``expand_outline``) as a .pptx. ``source_names`` maps doc-N to a document name."""
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Emu, Inches, Pt

    prs = Presentation(io.BytesIO(template)) if template else Presentation()
    if not template:
        prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    W, H = prs.slide_width, prs.slide_height
    margin = Emu(int(W * 0.06))
    body_top = Emu(int(H * 0.22))
    body_h = Emu(int(H * 0.64))
    rgb = lambda c: RGBColor(*c)  # noqa: E731

    def blank_layout():
        for layout in prs.slide_layouts:
            if layout.name.lower() in ("blank", "leer", "vide"):
                return layout
        return prs.slide_layouts[len(prs.slide_layouts) - 1 if template else 6]

    def text_box(slide, left, top, width, height, text, size, *, bold=False, color=INK, italic=False,
                 align=None, anchor=None):
        box = slide.shapes.add_textbox(left, top, width, height)
        tf = box.text_frame
        tf.word_wrap = True
        if anchor is not None:
            tf.vertical_anchor = anchor
        p = tf.paragraphs[0]
        p.text = text
        if align is not None:
            p.alignment = align
        f = p.runs[0].font if p.runs else p.font
        f.size, f.bold, f.italic = Pt(size), bold, italic
        if not template:
            f.color.rgb = rgb(color)
            f.name = FONT
        return box

    numbered: list[Any] = []

    def content_slide(heading: str, continued: bool = False):
        slide = prs.slides.add_slide(blank_layout())
        text_box(slide, margin, Emu(int(H * 0.06)), W - 2 * margin, Emu(int(H * 0.11)),
                 heading + (" (continued)" if continued else ""), 28, bold=True, anchor=MSO_ANCHOR.BOTTOM)
        rule = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, margin, Emu(int(H * 0.18)), Emu(int(W * 0.08)), Pt(3))
        rule.fill.solid()
        rule.fill.fore_color.rgb = rgb(ACCENT)
        rule.line.fill.background()
        numbered.append(slide)
        return slide

    def bullet_frame(slide, left, top, width, height, items: list[tuple[str, int]], size: int):
        box = slide.shapes.add_textbox(left, top, width, height)
        tf = box.text_frame
        tf.word_wrap = True
        for i, (text, level) in enumerate(items):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.text = ("• " if level == 0 else "– ") + text
            p.level = level
            p.space_after = Pt(10 if level == 0 else 4)
            f = p.runs[0].font
            f.size = Pt(size - 4 * level)
            if not template:
                f.color.rgb = rgb(INK if level == 0 else MUTED)
                f.name = FONT
        return box

    def finish(slide, spec: dict[str, Any]):
        names = [source_names[s] for s in spec.get("sources") or [] if s in source_names]
        if names:
            line = "Source: " + "; ".join(dict.fromkeys(names))
            text_box(slide, margin, H - Emu(int(H * 0.09)), W - 2 * margin - Inches(1), Emu(int(H * 0.05)),
                     _text(line, 180), 10, color=MUTED)
        if spec.get("notes"):
            slide.notes_slide.notes_text_frame.text = spec["notes"]

    # Title slide
    slide = prs.slides.add_slide(blank_layout())
    band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Emu(int(W * 0.035)), H)
    band.fill.solid()
    band.fill.fore_color.rgb = rgb(ACCENT)
    band.line.fill.background()
    text_box(slide, margin, Emu(int(H * 0.30)), W - 2 * margin, Emu(int(H * 0.22)), _text(title, 160), 40, bold=True,
             anchor=MSO_ANCHOR.BOTTOM)
    if subtitle:
        text_box(slide, margin, Emu(int(H * 0.54)), W - 2 * margin, Emu(int(H * 0.1)), _text(subtitle, 200), 20,
                 color=MUTED)
    text_box(slide, margin, H - Emu(int(H * 0.14)), W - 2 * margin, Emu(int(H * 0.06)),
             " · ".join(x for x in (firm_name, f"{date.today():%d %B %Y}") if x), 12, color=MUTED)

    sections = [s["heading"] if s["kind"] == "section" else s["agenda_item"] for s in slides
                if (s["kind"] == "section" and s["heading"]) or s.get("agenda_item")]
    if agenda and sections:
        a = content_slide("Agenda")
        bullet_frame(a, margin, body_top, W - 2 * margin, body_h, [(s, 0) for s in sections], 24)

    for spec in slides:
        kind = spec["kind"]
        if kind == "section":
            s = prs.slides.add_slide(blank_layout())
            bg = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, W, H)
            bg.fill.solid()
            bg.fill.fore_color.rgb = rgb(ACCENT)
            bg.line.fill.background()
            text_box(s, margin, Emu(int(H * 0.38)), W - 2 * margin, Emu(int(H * 0.2)), spec["heading"], 36, bold=True,
                     color=(0xFF, 0xFF, 0xFF), anchor=MSO_ANCHOR.MIDDLE)
            numbered.append(s)
            finish(s, spec)
            continue
        s = content_slide(spec["heading"], spec.get("continued", False))
        if kind == "bullets":
            n = len(spec["bullets"])
            bullet_frame(s, margin, body_top, W - 2 * margin, body_h, spec["bullets"], 24 if n <= 4 else 20 if n <= 6 else 18)
        elif kind == "two_columns":
            gap = Inches(0.4)
            col_w = Emu(int((W - 2 * margin - gap) / 2))
            for i, col in enumerate(spec["columns"]):
                left = margin + i * (col_w + gap)
                top = body_top
                if col["heading"]:
                    text_box(s, left, top, col_w, Inches(0.6), col["heading"], 20, bold=True, color=ACCENT)
                    top = top + Inches(0.7)
                bullet_frame(s, left, top, col_w, body_h - Inches(0.7), col["bullets"], 18)
        elif kind == "table":
            headers, rows = spec["headers"], spec["rows"]
            cols = max(len(headers), max((len(r) for r in rows), default=0), 1)
            height = Emu(min(int(body_h), int(Inches(0.45)) * (len(rows) + 1)))
            table = s.shapes.add_table(len(rows) + (1 if headers else 0), cols, margin, body_top,
                                       W - 2 * margin, height).table
            r0 = 0
            if headers:
                for c in range(cols):
                    cell = table.cell(0, c)
                    cell.text = headers[c] if c < len(headers) else ""
                    if not template:
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = rgb(ACCENT)
                    if cell.text:
                        cell.text_frame.paragraphs[0].runs[0].font.bold = True
                r0 = 1
            for r, row in enumerate(rows):
                for c in range(cols):
                    cell = table.cell(r0 + r, c)
                    cell.text = row[c] if c < len(row) else ""
                    if not template:
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = rgb(BAND if r % 2 == 0 else (0xFF, 0xFF, 0xFF))
            for row in table.rows:
                for cell in row.cells:
                    for p in cell.text_frame.paragraphs:
                        for run in p.runs:
                            run.font.size = Pt(12 if cols > 4 else 14)
                            if not template:
                                run.font.name = FONT
        elif kind == "chart":
            data = CategoryChartData()
            data.categories = spec["categories"]
            for series in spec["series"]:
                data.add_series(series["name"], series["values"])
            ctype = {"column": XL_CHART_TYPE.COLUMN_CLUSTERED, "bar": XL_CHART_TYPE.BAR_CLUSTERED,
                     "line": XL_CHART_TYPE.LINE_MARKERS, "pie": XL_CHART_TYPE.PIE}[spec["chart_type"]]
            chart = s.shapes.add_chart(ctype, margin, body_top, W - 2 * margin, body_h, data).chart
            if not template and spec["chart_type"] != "pie" and len(spec["series"]) == 1:
                fill = chart.plots[0].series[0].format.fill
                fill.solid()
                fill.fore_color.rgb = rgb(ACCENT)
            chart.has_legend = len(spec["series"]) > 1 or spec["chart_type"] == "pie"
            if chart.has_legend:
                chart.legend.position = XL_LEGEND_POSITION.BOTTOM
                chart.legend.include_in_layout = False
            if spec.get("unit") and spec["chart_type"] != "pie":
                chart.value_axis.has_title = True
                chart.value_axis.axis_title.text_frame.text = spec["unit"]
        elif kind == "quote":
            text_box(s, margin + Inches(0.5), body_top, W - 2 * margin - Inches(1), Emu(int(body_h * 0.7)),
                     f"“{spec['text']}”", 26, italic=True, anchor=MSO_ANCHOR.MIDDLE)
            if spec.get("source"):
                text_box(s, margin + Inches(0.5), body_top + Emu(int(body_h * 0.72)), W - 2 * margin - Inches(1),
                         Inches(0.6), "— " + spec["source"], 16, color=MUTED, align=PP_ALIGN.RIGHT)
        finish(s, spec)

    cited = list(dict.fromkeys(source_names[x] for spec in slides for x in spec.get("sources") or [] if x in source_names))
    if cited:
        s = content_slide("Sources")
        bullet_frame(s, margin, body_top, W - 2 * margin, body_h, [(n, 0) for n in cited[:14]], 16)

    total = len(prs.slides)
    for slide in numbered:
        number = prs.slides.index(slide) + 1
        text_box(slide, W - margin - Inches(1), H - Emu(int(H * 0.09)), Inches(1), Emu(int(H * 0.05)),
                 f"{number} / {total}", 10, color=MUTED, align=PP_ALIGN.RIGHT)

    _list_notes_master(prs)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _list_notes_master(prs) -> None:
    """python-pptx adds a notes master when the first speaker note is written but does not list it in the
    presentation part; PowerPoint copes, Keynote and Quick Look hang. List it, as PowerPoint itself does."""
    from lxml import etree
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.oxml.ns import qn

    root = prs.part._element
    rid = next((r for r, rel in prs.part.rels.items() if rel.reltype == RT.NOTES_MASTER), None)
    if rid and root.find(qn("p:notesMasterIdLst")) is None:
        listed = etree.Element(qn("p:notesMasterIdLst"))
        etree.SubElement(listed, qn("p:notesMasterId")).set(qn("r:id"), rid)
        root.find(qn("p:sldMasterIdLst")).addnext(listed)


# ---------------------------------------------------------------------------
# The tool
# ---------------------------------------------------------------------------

def firm_template(conn) -> bytes | None:
    """The firm's presentation template: the setting, else a .pptx in the template library titled "…template…"."""
    from pathlib import Path

    from app.config import settings

    if settings.presentation_template_path:
        try:
            return Path(settings.presentation_template_path).read_bytes()
        except OSError as exc:
            log.warning("presentation template not readable: %s", exc)
    if conn is None:
        return None
    try:
        row = conn.execute(
            """SELECT v.storage_uri FROM documents d JOIN document_versions v ON v.version_id = d.current_version_id
               WHERE d.home_kind = 'firm' AND d.home_id = 'templates' AND d.archived_at IS NULL
                 AND lower(d.title) LIKE '%%template%%' AND lower(coalesce(v.storage_uri, '')) LIKE '%%.pptx'
               ORDER BY v.created_at DESC LIMIT 1""").fetchone()
        if row and row["storage_uri"]:
            from app.storage.object_store import get_object_store

            return get_object_store().get(row["storage_uri"])
    except Exception as exc:  # a missing or broken template must not stop the deck
        log.warning("firm presentation template lookup failed: %s", exc)
    return None


def create_presentation(arguments: dict[str, Any], doc_index: DocIndex, conn, owner_member_id: str | None) -> dict:
    from app.chat.tools.generation_tools import _store

    title = _text(arguments.get("title"), 160) or "Presentation"
    slides, warnings = expand_outline(arguments.get("slides") or [])
    if not slides:
        return {"error": "The outline has no slides to make."}
    names = {slug: e.filename for slug, e in doc_index.items()}
    unknown = sorted({s for spec in slides for s in spec.get("sources") or [] if s not in names})
    if unknown:
        warnings.append(f"Sources not among the documents in this conversation were left out: {', '.join(unknown)}.")
    template = firm_template(conn)
    firm_name = ""
    if conn is not None:
        try:
            row = conn.execute("SELECT name FROM firm_profile LIMIT 1").fetchone()
            firm_name = (row or {}).get("name") or ""
        except Exception:
            firm_name = ""
    try:
        data = render_presentation(title, _text(arguments.get("subtitle"), 200), slides, names,
                                   agenda=bool(arguments.get("agenda")), template=template, firm_name=firm_name)
    except Exception as exc:
        if template is None:
            raise
        log.warning("firm template could not be used, deck made without it: %s", exc)
        warnings.append("The firm's presentation template could not be used, so the standard layout was used.")
        data = render_presentation(title, _text(arguments.get("subtitle"), 200), slides, names,
                                   agenda=bool(arguments.get("agenda")), firm_name=firm_name)

    def save(path: str) -> None:
        with open(path, "wb") as fh:
            fh.write(data)

    stored = _store(save, title, "pptx", PPTX_MIME, owner_member_id)
    from pptx import Presentation

    count = len(Presentation(io.BytesIO(data)).slides)
    stored["slide_count"] = count
    stored["event"]["slide_count"] = count
    if warnings:
        stored["warnings"] = warnings
    return stored
