"""Draft a new document from a firm template or precedent (plan 38, phase 3): the ``draft_from_template`` tool.

1. The template is never changed. A copy is filed in the target matter as a new document, with where it came from
   recorded (``copied_from_*``, phase 1), sharing the template's stored file until the copy is edited.
2. What is filled in shows as edit cards on the copy (accept / reject, in bulk), which the export writes into the
   Word file as tracked changes, so the lawyer sees exactly what changed from the firm's form.
3. A template with blanks (``[Client Name]``, ``{{date}}``, ``<<party>>``, ``[●]``, ``____``) is filled from the
   facts given, word for word. A blank without a fact is never guessed: nothing is copied, and the tool tells the
   model which facts to ask the lawyer for (its question form continues the same answer, ``/inputs``).
4. A precedent without blanks (a filled agreement from an earlier deal) is copied and adapted with the
   document-wide edit planner (``edit_document``), told to change only what the facts and instructions require.
"""
from __future__ import annotations

import re
from typing import Any

from app.chat.tools.document_tools import DocEntry, DocIndex, is_pdf

DRAFT_FROM_TEMPLATE = {
    "type": "function",
    "function": {
        "name": "draft_from_template",
        "description": (
            "Start a new document in a matter from a firm template or an earlier precedent. The template is never "
            "changed: a copy is filed in the matter and every filled-in value is shown as an edit the lawyer "
            "accepts or rejects. Give every fact you have in facts, keyed by the blank's name as it appears in "
            "the template (e.g. {\"Client Name\": \"Acme Technologies Private Limited\"}). If the tool answers "
            "needs_facts, ask the user for exactly those with ask_inputs (question id = the key) and call it again; "
            "never invent a value. Prefer this over writing a new document from scratch whenever the user names "
            "a template or precedent."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "template": {"type": "string", "description": "doc-N label, document id (DOC-…), or the "
                             "template's title in the firm's template library."},
                "matter": {"type": "string", "description": "The matter to file the draft in (code, number or id). "
                           "Leave out to use the conversation's matter."},
                "title": {"type": "string", "description": "Title of the new document."},
                "facts": {"type": "object", "description": "Values for the template's blanks, by blank name; "
                          "unnamed blanks by the key the tool gave (blank-1, blank-2 …)."},
                "instructions": {"type": "string", "description": "What to change in the copy. Required for a "
                                 "precedent without blanks: every party, date, amount and place to replace, from the "
                                 "user's request."},
            },
            "required": ["template", "title"],
        },
    },
}

# Named blanks: [Client Name], {{ date }}, << party >>. Unnamed: [●], [•], [ ], four or more underscores.
_BLANK = re.compile(r"\[([^\[\]\n]{1,60})\]|\{\{\s*([^{}\n]{1,60}?)\s*\}\}|<<\s*([^<>\n]{1,60}?)\s*>>|(_{4,})")
_UNNAMED = re.compile(r"^[\s●•.…\-]*$")
_NOT_A_BLANK = re.compile(r"^\d+(\.\d+)*$|^page \d+$|^[ivxlc]+$", re.I)


def _key(label: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", label.lower()))


def find_blanks(paragraphs: list[str]) -> list[dict[str, Any]]:
    """Blanks in order: {key, label, pid, context}. Repeated named blanks share one key (one fact fills all)."""
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    unnamed = 0
    for pid, text in enumerate(paragraphs):
        for m in _BLANK.finditer(text):
            label = next((g for g in m.groups()[:3] if g is not None), None)
            if label is not None and _NOT_A_BLANK.match(label.strip()):
                continue
            if label is None or _UNNAMED.match(label):
                unnamed += 1
                key, label = f"blank-{unnamed}", ""
            else:
                key = _key(label)
            if key in seen:
                continue
            seen.add(key)
            context = text[max(0, m.start() - 60): m.end() + 30].strip()
            found.append({"key": key, "label": label.strip(), "pid": pid, "context": context})
    return found


def fill_paragraph(text: str, values: dict[str, str], counter: list[int]) -> str:
    """The paragraph with every blank that has a value filled in (unnamed ones counted across the document)."""
    def sub(m: re.Match) -> str:
        label = next((g for g in m.groups()[:3] if g is not None), None)
        if label is not None and _NOT_A_BLANK.match(label.strip()):
            return m.group(0)
        if label is None or _UNNAMED.match(label):
            counter[0] += 1
            return values.get(f"blank-{counter[0]}", m.group(0))
        return values.get(_key(label), m.group(0))
    return _BLANK.sub(sub, text)


def _facts(raw: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in (raw or {}).items() if isinstance(raw, dict) else []:
        value = " ".join(str(v if v is not None else "").split())
        if value:
            key = k if re.fullmatch(r"blank-\d+", str(k)) else _key(str(k))
            out[key] = value[:500]
    return out


def _find_template(conn, ref: str, doc_index: DocIndex, member_id: str | None) -> tuple[dict | None, list[dict]]:
    """(template, candidates): the one meant, or the library's close matches to ask about."""
    from app.api.acl import doc_read

    ref = (ref or "").strip()
    entry = doc_index.get(ref)
    doc_id = entry.document_id if entry else (ref.upper() if re.fullmatch(r"DOC-[A-Z0-9-]+", ref, re.I) else None)
    if doc_id:
        row = conn.execute(f"""SELECT d.document_id, d.title FROM documents d
                               LEFT JOIN permissions p ON p.matter_id = d.matter_id
                               WHERE d.document_id = %(id)s AND {doc_read('d')}""",
                           {"id": doc_id, "member_id": member_id}).fetchone()
        return (dict(row) if row else None), []
    rows = conn.execute(
        f"""SELECT d.document_id, d.title,
                   CASE WHEN lower(d.title) = lower(%(t)s) THEN 1.0 ELSE similarity(lower(d.title), lower(%(t)s)) END AS score
            FROM documents d LEFT JOIN permissions p ON p.matter_id = d.matter_id
            WHERE d.home_kind = 'firm' AND d.home_id = 'templates' AND d.archived_at IS NULL AND {doc_read('d')}
              AND (d.title ILIKE '%%' || %(t)s || '%%' OR similarity(lower(d.title), lower(%(t)s)) >= 0.3)
            ORDER BY score DESC, d.title LIMIT 5""",
        {"t": ref, "member_id": member_id}).fetchall()
    rows = [dict(r) for r in rows]
    if rows and (len(rows) == 1 or float(rows[0]["score"]) >= 0.99 or float(rows[0]["score"]) - float(rows[1]["score"]) >= 0.2):
        return rows[0], []
    return None, rows


def _find_matter(conn, ref: str | None, context: dict | None, member_id: str | None) -> dict | None:
    from app.km.scope import matters_by_ids_or_codes, matters_by_title

    if ref:
        found = matters_by_ids_or_codes(conn, [ref], member_id) or [m for m in matters_by_title(conn, ref, member_id, 1)
                                                                    if m.score >= 0.9]
        return {"matter_id": found[0].matter_id, "title": found[0].title} if found else None
    if context and context.get("matter_id"):
        return {"matter_id": context["matter_id"], "title": context.get("title") or context["matter_id"]}
    return None


def draft_from_template(arguments: dict[str, Any], doc_index: DocIndex, conn, member_id: str | None,
                        matter: dict | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from app.chat.tools.edit_tools import edit_document_tool
    from app.editing.document import load_editable
    from app.firm import FirmError
    from app.workspaces.documents import copy_document

    template, candidates = _find_template(conn, str(arguments.get("template") or ""), doc_index, member_id)
    if template is None:
        if candidates:
            return {"status": "choose_template", "candidates": [{"document_id": c["document_id"], "title": c["title"]}
                                                                for c in candidates],
                    "note": "Several templates match. Ask the user which one, then call again with its id."}, []
        return {"error": "No template you can open matches that. List the firm's templates or ask the user."}, []
    target = _find_matter(conn, arguments.get("matter"), matter, member_id)
    if target is None:
        return {"error": "Say which matter the draft belongs in (ask the user if it is not clear)."}, []
    title = " ".join(str(arguments.get("title") or "").split())[:300] or template["title"]

    source = load_editable(conn, template["document_id"], member_id)
    if source is None or not source.paragraphs:
        return {"error": "The template could not be opened for editing (it may be a scanned PDF)."}, []
    blanks = find_blanks(source.paragraphs)
    facts = _facts(arguments.get("facts"))
    instructions = str(arguments.get("instructions") or "").strip()
    missing = [b for b in blanks if b["key"] not in facts]
    if missing:
        return {"status": "needs_facts", "template": template["title"],
                "missing": [{"key": b["key"], "label": b["label"] or "(unnamed blank)", "context": b["context"]}
                            for b in missing],
                "note": ("Nothing was copied yet. Ask the user for these with ask_inputs (question id = key, the "
                         "context shows where each blank sits), then call draft_from_template again with every fact. "
                         "Do not guess a value.")}, []
    if not blanks and not (facts or instructions):
        preview = "\n".join(source.paragraphs)[:1500]
        return {"status": "needs_instructions", "template": template["title"], "template_text": preview,
                "note": ("Nothing was copied yet. This is a precedent without blanks: call draft_from_template again "
                         "with instructions naming every party, date, amount and place in it that must change for "
                         "the new document, taken from the user's request (ask the user for any that are missing). "
                         "Do not draft it another way: the copy keeps the firm's wording and records where it came "
                         "from.")}, []

    try:
        copy = copy_document(conn, member_id, template["document_id"], "matter", target["matter_id"], title=title)
    except FirmError as exc:
        return {"error": exc.detail}, []
    slug = f"doc-{1 + max((int(k.split('-')[1]) for k in doc_index if k.split('-')[-1].isdigit()), default=-1)}"
    entry = DocEntry(slug, copy["document_id"], title, version_id=copy["version_id"], version_number=1, attached=True)
    doc_index[slug] = entry
    created = {"type": "doc_created", "document_id": copy["document_id"], "filename": title,
               "matter_id": target["matter_id"], "copied_from": template["document_id"]}
    base = {"doc_id": slug, "document_id": copy["document_id"], "title": title, "matter": target["title"],
            "template": template["title"]}

    if not blanks:  # a precedent: adapt it with the document-wide edit planner
        if is_pdf(entry):
            return {**base, "note": "The copy is a PDF, which cannot be edited; draft a Word version instead."}, [created]
        told = "; ".join(f"{k}: {v}" for k, v in facts.items())
        instruction = ("This document is a precedent from another matter. Change it for the new matter, changing only "
                       "what these facts and instructions require and nothing else. "
                       + (f"Facts: {told}. " if told else "") + instructions)
        result, events = edit_document_tool({"doc_id": slug, "instruction": instruction}, doc_index, conn, member_id)
        return {**base, **{k: v for k, v in result.items() if k not in ("doc_id", "filename")}}, [created, *events]

    counter = [0]
    edits = []
    for pid, text in enumerate(source.paragraphs):
        filled = fill_paragraph(text, facts, counter)
        if filled != text:
            edits.append({"id": f"fill-{pid}", "op": "replace", "pid": pid, "original": text, "proposed": filled,
                          "reason": "Filled from the facts given", "page": None, "located": True, "status": "pending"})
    from app.documents.text_origin import source_info

    info = source_info(conn, copy["document_id"])
    event = {"type": "edit_proposals", "document_id": copy["document_id"], "version_id": copy["version_id"],
             "filename": title, "anchoring": "paragraph", "source": source.source,
             "source_format": info["format"], "read_only": info["format"] == "pdf",
             "instruction": f"Fill the blanks of {template['title']}", "edits": edits}
    return {**base, "filled": len(facts), "proposed": len(edits),
            "note": ("The copy is filed; each filled blank is an edit card the lawyer accepts (or all at once). "
                     + (f"Next, apply these instructions to {slug} with edit_document: {instructions}" if instructions
                        else "Summarise what was filled."))}, [created, event]
