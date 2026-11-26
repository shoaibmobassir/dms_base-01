"""Exact, scoped field lookup in executed term tables."""
from __future__ import annotations

import re

from app.db.firm_context import firm_scope
from app.km.intent import asks_for_holding
from app.km.passages import _FROM, _SELECT
from app.km.scope import ACL_SQL, DOC_SQL, _fetch

_QUESTION = re.compile(
    r"(?:^|,\s*)what\s+(?:"
    r"(?:the\s+)?(?P<executed>[\w -]{3,75}?)\s+(?:appears|is\s+(?:stated|recorded))\s+in\s+the\s+"
    r"(?:execution\s+(?:set|copy|version)|(?:executed|signed)\s+(?:copy|version))"
    r"(?:\s*\(not\s+the\s+(?:(?:early|superseded)\s+)?draft\))?"
    r"|is\s+the\s+(?P<direct>[\w -]{3,75}))\s*\?\s*$",
    re.I,
)
_HEADER = re.compile(r"^\s*(?:key term|term|field|item)\s*\|\s*(?:agreed position|agreed value|value)\s*$", re.I)
_SCOPE_SUFFIX = re.compile(r"\s+(?:in|on|for)\s+['\x22“](?P<matter>[^?\n]+)['\x22”]\s*\?\s*$", re.I)


def _table_rows(text, label):
    in_table = False
    offset = 0
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if _HEADER.fullmatch(stripped):
            in_table = True
        elif in_table:
            cells = [cell.strip() for cell in stripped.split("|")]
            if len(cells) != 2:
                in_table = False
            elif " ".join(cells[0].casefold().split()) == label and 1 <= len(cells[1]) <= 200:
                start = offset + len(line) - len(line.lstrip())
                yield cells[1], stripped, start
        offset += len(line)


def lookup(conn, question, member_id, matter_id, *, matter_title=None):
    """Return one unambiguous current executed-file value and its exact row."""
    if matter_title and (suffix := _SCOPE_SUFFIX.search(question)):
        if suffix["matter"].casefold() != matter_title.strip().casefold():
            return None
        question = question[:suffix.start()] + "?"
    match = _QUESTION.search(question)
    if not match or asks_for_holding(question):
        return None
    label = " ".join((match["executed"] or match["direct"]).casefold().split())
    chunks = _fetch(conn, f"""
        SELECT {_SELECT}
        {_FROM}
        WHERE {firm_scope("c")} AND {ACL_SQL} AND {DOC_SQL}
          AND c.matter_id = %(matter)s AND d.archived_at IS NULL
          AND lower(d.status) IN ('executed', 'signed')
          AND c.version_id IS NOT DISTINCT FROM d.current_version_id
          AND NOT coalesce(c.is_parent, false)
          AND c.tsv @@ plainto_tsquery('english', %(label)s)
          AND position(%(label)s in lower(c.text)) > 0
        ORDER BY c.chunk_index, c.chunk_id
        LIMIT 41
        """, {"member_id": member_id, "matter": matter_id, "label": label})
    if len(chunks) > 40:
        return None
    matches = [(chunk, value, row, start) for chunk in chunks
               for value, row, start in _table_rows(chunk["text"], label)]
    if len({(chunk["document_id"], value) for chunk, value, _, _ in matches}) != 1:
        return None
    hit, value, quote, start = matches[0]
    page, document = hit["page_number"], hit["document_id"]
    citation = {
        "ref": 1, "doc_id": document, "document_id": document, "title": hit["title"],
        "chunk_id": hit["chunk_id"], "page": page, "version_id": hit["version_id"],
        "verified": True, "support": "supported", "quote": quote,
        "quotes": [{"page": page, "quote": quote, "verification": {
            "verified": True, "start_char": start, "end_char": start + len(quote),
        }}],
    }
    return value, citation, hit
