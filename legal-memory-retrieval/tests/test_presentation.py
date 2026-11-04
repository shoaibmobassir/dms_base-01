"""Slide decks from the Assistant (plan 38, phase 3): create_presentation."""
from __future__ import annotations

import io
import time

from pptx import Presentation

from app.chat.tools.document_tools import DocEntry
from app.chat.tools.presentation_tools import create_presentation, expand_outline, render_presentation

OUTLINE = [
    {"kind": "section", "heading": "Background"},
    {"kind": "bullets", "heading": "What happened", "bullets": ["Collision", "- Two ships"], "notes": "Say it briefly.",
     "sources": ["doc-0"]},
    {"kind": "table", "heading": "Timeline", "table": {"headers": ["Date", "Event"],
                                                      "rows": [[f"d{i}", f"e{i}"] for i in range(12)]}},
    {"kind": "chart", "heading": "Votes", "chart": {"type": "column", "categories": ["For", "Against"],
                                                   "series": [{"name": "Judges", "values": [6, 6]}]}},
    {"kind": "chart", "heading": "Bad", "chart": {"categories": ["a"], "series": [{"name": "x", "values": ["n/a"]}]}},
    {"kind": "bullets", "heading": "Long", "bullets": [f"Point {i}" for i in range(15)]},
]


def _deck(data: bytes) -> Presentation:
    return Presentation(io.BytesIO(data))


def test_long_slides_continue_and_bad_charts_are_dropped_with_a_warning():
    slides, warnings = expand_outline(OUTLINE)
    headings = [s["heading"] + (" +" if s.get("continued") else "") for s in slides]
    assert headings == ["Background", "What happened", "Timeline", "Timeline +", "Votes", "Long", "Long +", "Long +"]
    assert [len(s["bullets"]) for s in slides if s["heading"] == "Long"] == [5, 5, 5]  # even, no orphan slide
    assert any("Bad" in w for w in warnings)
    assert slides[1]["bullets"] == [("Collision", 0), ("Two ships", 1)]


def test_the_deck_has_notes_numbers_charts_tables_and_a_sources_slide():
    slides, _ = expand_outline(OUTLINE)
    deck = _deck(render_presentation("Lotus", "Briefing", slides, {"doc-0": "Judgment — Lotus"}, agenda=True))
    texts = [" ".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame) for s in deck.slides]
    assert len(deck.slides) == 1 + 1 + len(slides) + 1  # title, agenda, slides, sources
    assert "Agenda" in texts[1] and "Sources" in texts[-1] and "Judgment — Lotus" in texts[-1]
    assert any("Source: Judgment — Lotus" in t for t in texts)
    assert f"3 / {len(deck.slides)}" in texts[2]
    assert any(sh.has_chart for s in deck.slides for sh in s.shapes)
    assert sum(1 for s in deck.slides for sh in s.shapes if sh.has_table) == 2
    noted = [s for s in deck.slides if s.has_notes_slide and s.notes_slide.notes_text_frame.text]
    assert [s.notes_slide.notes_text_frame.text for s in noted] == ["Say it briefly."]


def test_the_notes_master_is_listed_so_keynote_and_quick_look_open_the_file():
    slides, _ = expand_outline(OUTLINE[:2])
    xml = _deck(render_presentation("T", "", slides, {})).part._element.xml
    assert "notesMasterIdLst" in xml


def test_ten_slides_render_in_under_three_seconds():
    outline = [{"kind": "bullets", "heading": f"Slide {i}", "bullets": ["a", "b", "c"], "notes": "n"} for i in range(10)]
    t = time.perf_counter()
    render_presentation("Speed", "", expand_outline(outline)[0], {})
    assert time.perf_counter() - t < 3


def test_a_firm_template_sets_the_page(monkeypatch, tmp_path):
    from app.config import settings

    tpl = Presentation()  # 4:3, unlike the 16:9 standard layout
    path = tmp_path / "firm.pptx"
    tpl.save(path)
    monkeypatch.setattr(settings, "presentation_template_path", str(path))
    monkeypatch.setattr(settings, "object_store_root", str(tmp_path))
    index = {"doc-0": DocEntry("doc-0", "DOC-1", "Memo.docx")}
    made = create_presentation({"title": "Pitch", "slides": OUTLINE[:2] + [{"kind": "bullets", "heading": "x",
                                                                          "sources": ["doc-9"]}]},
                               index, None, "MEM-00001")
    assert made["filename"] == "Pitch.pptx" and made["event"]["type"] == "doc_created"
    assert any("doc-9" in w for w in made["warnings"])
    from app.chat.tools.generation_tools import generated_dir

    stored = generated_dir() / made["document_id"] / made["filename"]
    deck = _deck(stored.read_bytes())
    assert deck.slide_width == tpl.slide_width


def test_the_planner_hands_slide_requests_to_the_deck_tool():
    from app.chat.turn_plan import classify_wording

    assert classify_wording("Make me a deck for the client meeting")[1].value == "presentation"
    assert classify_wording("Prepare five slides on the Lotus case")[1].value == "presentation"


def test_a_divider_on_the_same_topic_is_folded_and_short_overflow_stays_on_one_slide():
    outline = [{"kind": "section", "heading": "1. Background", "notes": "Intro."},
               {"kind": "bullets", "heading": "Background", "bullets": [f"b{i}" for i in range(8)]},
               {"kind": "section", "heading": "2. Outcome"},
               {"kind": "bullets", "heading": "What the Court decided", "bullets": ["x"]}]
    slides, _ = expand_outline(outline)
    assert [(s["kind"], s["heading"]) for s in slides] == [("bullets", "Background"), ("section", "2. Outcome"),
                                                           ("bullets", "What the Court decided")]
    assert slides[0]["notes"] == "Intro." and len(slides[0]["bullets"]) == 8
    deck = _deck(render_presentation("T", "", slides, {}, agenda=True))
    agenda = " ".join(sh.text_frame.text for sh in deck.slides[1].shapes if sh.has_text_frame)
    assert "1. Background" in agenda and "2. Outcome" in agenda
