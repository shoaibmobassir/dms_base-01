"""Accepting the Assistant's suggested edits writes them into the document.

Accepting is a decision to change the document, so it changes it: the accepted edits become one new version whose file
is clean (the new text, no struck-through old text). What each edit changed stays readable in History. An edit is placed
by the paragraph it names (``pid``) when that paragraph still reads as it did, otherwise by finding its original
passage in exactly one paragraph; anything else is reported as not applied, never guessed.
"""
from __future__ import annotations

import re
from typing import Any

from app.chat.verify_citations import locate_quote
from app.documents import editing
from app.documents.editing import EditError


def _norm(text: str) -> str:
    return " ".join((text or "").split())


def _place(paragraphs: list[str], edit: dict[str, Any]) -> tuple[int, str | None] | None:
    """(pid, new text) for one edit against the paragraphs as they are now, or None when it cannot be placed."""
    original = str(edit.get("original") or "")
    proposed = str(edit.get("proposed") or "")
    op = edit.get("op", "replace")
    pid = edit.get("pid")

    if op == "insert_after":
        anchor = _norm(str(edit.get("anchor") or ""))
        if not anchor or not proposed:
            return None
        if type(pid) is int and 0 <= pid < len(paragraphs) and _norm(paragraphs[pid]) == anchor:
            return pid, proposed
        hits = [i for i, text in enumerate(paragraphs) if _norm(text) == anchor]
        return (hits[0], proposed) if len(hits) == 1 else None
    if original and type(pid) is int and 0 <= pid < len(paragraphs) and _norm(paragraphs[pid]) == _norm(original):
        return pid, (None if op == "delete" or (not proposed and original) else proposed)
    if op == "delete":
        hits = [i for i, text in enumerate(paragraphs) if original and _norm(text) == _norm(original)]
        return (hits[0], None) if len(hits) == 1 else None

    # Placed by the passage itself: it must sit in exactly one paragraph.
    if not original:
        return None
    placed = _place_passage(paragraphs, original, proposed)
    if placed is None:
        # Text indexed before 2026-10-04 carried a "SECTION " label on Word headings that is not in the file, and cards
        # made from it quote the label ("SECTION 5. Remuneration" → "SECTION 3. Remuneration"). Without the label the
        # passage is the heading itself; the label is dropped from the new text too, so it is never written in.
        label = _STALE_LABEL.match(original)
        if label:
            new_label = _STALE_LABEL.match(proposed)
            placed = _place_passage(paragraphs, original[label.end():],
                                    proposed[new_label.end():] if new_label else proposed)
    return placed


# The heading label the old DOCX extraction wrote into the text (never present in the Word file).
_STALE_LABEL = re.compile(r"^SECTION\s+")


def _place_passage(paragraphs: list[str], original: str, proposed: str) -> tuple[int, str | None] | None:
    hits = [(i, p) for i, p in enumerate(paragraphs) if locate_quote(p, original) is not None]
    if len(hits) != 1:
        return None
    i, para = hits[0]
    loc = locate_quote(para, original, unique=True)
    if loc is None:
        return None
    new = para[:loc.start] + proposed + para[loc.end:]
    if _norm(para) == _norm(original) and not proposed:
        return i, None  # the whole paragraph goes
    return i, new


def _headline(instruction: str, limit: int = 100) -> str:
    """The instruction's first sentence (or clause), short enough for a line in History."""
    text = " ".join((instruction or "").split())
    first = re.split(r"(?<=[.;:])\s|,\s(?:so that|so|and then|then)\s", text, maxsplit=1)[0].rstrip(".;:, ")
    return first if len(first) <= limit else first[: limit - 1].rsplit(" ", 1)[0] + "…"


def apply_accepted(conn, document_id: str, member_id: str | None, edits: list[dict[str, Any]], instruction: str = "",
                   turn_id: str | None = None, proposed_version_id: str | None = None) -> dict:
    """Write ``edits`` into the document as one clean version. Edits accepted later from the same Assistant turn
    (``turn_id``) make further versions in the turn's group; no version is ever rewritten (plan 38).

    Returns ``{version_id, version_number, applied: [edit ids], failed: {edit id: reason}}``. Raises
    ``EditError`` when the document cannot be written (read-only PDF, locked by someone else, no permission).
    """
    model = editing.edit_model(conn, document_id, member_id)
    if model["mode"] == "pdf":
        raise EditError(422, "This document is a PDF, which is read-only; apply the suggestions in the Word original")
    if not model["editable"]:
        raise EditError(403, "You do not have permission to edit this document")
    base = model["base_version_id"]
    moved = bool(proposed_version_id and proposed_version_id != base)
    if moved:
        # Only edits accepted from this same turn can advance its original base.
        # Walk the actual parent chain so a restore or unrelated save stops the rebase.
        ancestor = base
        visited = set()
        while ancestor and ancestor != proposed_version_id and ancestor not in visited and turn_id:
            visited.add(ancestor)
            row = conn.execute(
                "SELECT parent_version_id FROM document_versions WHERE document_id = %s AND version_id = %s "
                "AND revision_group = %s AND deleted_at IS NULL",
                (document_id, ancestor, turn_id),
            ).fetchone()
            ancestor = row["parent_version_id"] if row else None
        if ancestor != proposed_version_id:
            raise EditError(409, "These suggestions were made for an earlier version. Review the latest version and regenerate them.")
    texts = [p["text"] for p in model["paragraphs"]]
    locked = {p["pid"] for p in model["paragraphs"] if p.get("locked")}

    working = list(texts)
    ops: dict[int, dict] = {}
    inserts: list[dict] = []
    applied: list[str] = []
    failed: dict[str, str] = {}
    for edit in edits:
        # A positional ID is safe only against the version it originally named.
        placed = _place(working, {**edit, "pid": None} if moved or not proposed_version_id else edit)
        if placed is None:
            failed[edit["id"]] = "its passage was not found in exactly one paragraph of the current document"
            continue
        pid, new = placed
        if pid in locked:
            failed[edit["id"]] = "that paragraph has someone else's pending changes; resolve them first"
            continue
        if edit.get("op") == "insert_after":
            inserts.append({"op": "insert_after", "pid": pid, "text": new})
        elif new is None:
            if any(op["pid"] == pid for op in inserts):
                failed[edit["id"]] = "another accepted suggestion inserts after this paragraph"
                continue
            ops[pid] = {"op": "delete", "pid": pid}
            working[pid] = ""
        elif new == working[pid]:
            failed[edit["id"]] = "the suggestion leaves that paragraph unchanged"
            continue
        else:
            ops[pid] = {"op": "replace", "pid": pid, "text": new}
            working[pid] = new
        applied.append(edit["id"])
    if not ops and not inserts:
        return {"version_id": None, "version_number": None, "applied": [], "failed": failed, "from_version_id": None}

    note = "Assistant: " + (_headline(instruction) or f"{len(applied)} suggested edit{'s' if len(applied) != 1 else ''} accepted")
    out = editing.save_edits(conn, document_id, member_id, base, [*ops.values(), *inserts],
                             note=note, mode="clean", origin="assistant", turn_id=turn_id)
    return {"version_id": out["version_id"], "version_number": out["version_number"], "applied": applied, "failed": failed,
            "from_version_id": model["base_version_id"]}
