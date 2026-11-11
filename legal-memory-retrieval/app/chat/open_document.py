"""The document open in Word, as the Word pane sends it with each question (plan 38, phase 6.2).

The pane sends the live text (paragraphs with their heading level), unsaved changes included. For this turn it is one
more document the Assistant can read: it enters the turn's document store under its own handle, so reading, the
outline, finding words and checking quotes all work on what is on the lawyer's screen, not on the last saved version.
It has no DMS id: a citation of it is a passage of the open file, which the pane selects in Word.

Long documents are not put in front of the model whole: it gets the outline and reads the parts it needs.
"""
from __future__ import annotations

from typing import Any

from app.agents.origin import INSTRUCTION_NOTICE, instruction_like
from app.chat.spotlight import spotlight
from app.chat.tools.document_tools import DocEntry

INLINE_CHARS = 24_000


def as_text(doc: dict[str, Any]) -> str:
    lines = []
    for p in doc.get("paragraphs") or []:
        text = str(p.get("text") or "").strip()
        if not text:
            continue
        level = p.get("heading")
        if isinstance(level, int) and 0 <= level <= 6:
            lines.append(f"{'#' * max(1, level)} {text}")
        elif p.get("list"):
            lines.append(f"- {text}")
        else:
            lines.append(text)
    return "\n\n".join(lines)


def outline(doc: dict[str, Any]) -> list[str]:
    return [f"{'  ' * max(0, (p.get('heading') or 1) - 1)}{str(p.get('text') or '').strip()}"
            for p in doc.get("paragraphs") or [] if isinstance(p.get("heading"), int) and str(p.get("text") or "").strip()]


def add_to_turn(doc: dict[str, Any], doc_index: dict[str, DocEntry], doc_store: dict[str, str], nonce: str) -> tuple[str, str, dict]:
    """Put the open document into the turn: its handle, the note for the model, and the event saved with the answer."""
    text = as_text(doc)
    slug = f"doc-{1 + max((int(k.split('-')[1]) for k in doc_index if k.split('-')[-1].isdigit()), default=-1)}"
    title = (str(doc.get("title") or "").strip() or "The open document")[:200]
    entry = DocEntry(slug, "", f"{title} (open in Word)")
    entry.attached = True
    doc_index[slug] = entry
    doc_store[slug] = text
    heads = outline(doc)
    note = (f"\n\nTHE DOCUMENT OPEN IN WORD: [{slug}] “{title}”. This is the lawyer's live draft, unsaved changes "
            "included; when they say \"this document\", \"this clause\" or \"the agreement\" they mean it. Quote it "
            f"verbatim and cite it as [{slug}].")
    if doc.get("selection"):
        note += "\nThe lawyer has selected this passage in Word:\n" + spotlight(str(doc["selection"])[:4000], nonce)
    if len(text) <= INLINE_CHARS:
        note += "\nIts full text:\n" + spotlight(text, nonce)
    else:
        note += (f"\nIt is long ({len(text):,} characters). Its headings:\n" + "\n".join(heads[:200])
                 + f"\nRead the parts you need with read_document, get_outline or find_in_document on {slug}.")
    if instruction_like(text) or (doc.get("selection") and instruction_like(str(doc["selection"]))):
        note += f"\n[{slug}]: {INSTRUCTION_NOTICE}"
    event = {"type": "open_document", "doc_id": slug, "title": title, "chars": len(text),
             "inline": len(text) <= INLINE_CHARS, "document_id": doc.get("document_id") or None}
    return slug, note, event
