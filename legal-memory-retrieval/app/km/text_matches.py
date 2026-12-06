"""Documents that contain the words the person typed.

Ask the Firm answers questions. Two kinds of input are better served by the documents themselves:

* a **text lookup**: a pasted forum heading, a quoted clause, a line from a filing. It is not a question, and no
  single matter is "about" it, so the useful reply is the list of documents carrying those words;
* a question Ask could not answer: the documents that contain its words are still worth showing, labelled as
  matches and not as support for any statement.

Nothing here calls a model. Every row passes the same matter, document and firm access rules as the rest of Ask.
"""
from __future__ import annotations

import re
from typing import Any

from app.api.acl import ACL_CLAUSE, doc_acl
from app.km.scope import _fetch

MARK_START, MARK_END = "<<", ">>"
SHOWN = 12
LONG_ENOUGH_WORDS = 8    # a shorter input must look like a heading or be quoted to count as pasted text
MAX_CHARS = 1000

# Openings and words that make an input a request for an answer rather than a piece of text to find.
_ASKS = re.compile(
    r"^\W*(?:please\s+)?(?:who|whom|whose|what|when|where|which|why|how|whether|is|are|am|was|were|do|does|did|can|"
    r"could|will|would|shall|should|has|have|had|may|might|summari[sz]e|explain|list|show|find|give|tell|"
    r"compare|draft|check|review|describe|brief|identify|provide|get|search|open|any|overview|status)\b",
    re.I,
)
# "my" is left out: pleadings say "true to my knowledge".
_FIRM_VOICE = re.compile(r"\b(?:we|our|us)\b", re.I)
_QUOTED = re.compile(r"^\s*([\"“])(.{12,})([\"”])\s*$", re.S)
_HEADING_OPENING = re.compile(r"^\W*(?:before\s+the|in\s+the\s+(?:court|high\s+court|supreme\s+court|matter\s+of)|in\s+re)\b", re.I)
# Words that only phrase a request; they are dropped before looking for documents behind an unanswered question.
_REQUEST_WORDS = re.compile(
    r"\b(?:who|whom|whose|what|when|where|which|why|how|whether|please|summari[sz]e|explain|list|show|find|give|"
    r"tell|describe|brief|identify|provide|search|our|we|us|my|me|firm|matter|matters|document|documents|file|files|"
    r"say|says|said|about|regarding|details?)\b",
    re.I,
)


def unquoted(text: str) -> str:
    m = _QUOTED.match(text or "")
    return m.group(2).strip() if m else (text or "").strip()


def _heading_like(text: str) -> bool:
    if _HEADING_OPENING.match(text):
        return True
    letters = [c for c in text if c.isalpha() and c.isascii()]
    return len(letters) >= 20 and sum(c.isupper() for c in letters) / len(letters) >= 0.7


def is_marked_text(text: str) -> bool:
    """A heading, which needs no exact wording to count as a lookup."""
    return _heading_like(text)


def pasted_text(question: str) -> str | None:
    """The text to look up when the input reads as a piece of a document rather than a question, else None.

    This only says the input *may* be a lookup. It counts as one when the words are then found in documents
    (see ``find``), so an unusual question that appears in no file still gets an ordinary answer.
    """
    raw = (question or "").strip()
    if not raw or len(raw) > MAX_CHARS:
        return None
    quoted = bool(_QUOTED.match(raw))
    text = unquoted(raw)
    if "?" in text or "؟" in text:
        return None
    words = len(re.findall(r"\w+", text))
    if words < 4:
        return None
    if quoted:
        return text
    if _heading_like(text):
        return text
    if _ASKS.match(text) or _FIRM_VOICE.search(text):
        return None
    return text if words >= LONG_ENOUGH_WORDS else None


def content_words(question: str) -> str:
    return " ".join(_REQUEST_WORDS.sub(" ", question or "").split())[:MAX_CHARS]


_SQL = f"""
WITH q AS (
    SELECT phraseto_tsquery('english', %(phrase)s) AS phrase, plainto_tsquery('english', %(words)s) AS words
),
-- Materialised: under row-level security the planner misjudges the match count and joins chunk by chunk.
hits AS MATERIALIZED (
    SELECT c.document_id, c.chunk_id, c.page_number, c.text,
           (numnode(q.phrase) > 0 AND c.tsv_full @@ q.phrase) AS as_written,
           ts_rank_cd(c.tsv_full, q.words) AS rank
    FROM chunks c, q
    WHERE c.tsv_full @@ q.words AND NOT coalesce(c.is_parent, false)
      AND c.firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), c.firm_id)
      AND (%(member_id)s::text IS NULL OR c.visible_to IS NULL OR %(member_id)s::text = ANY (c.visible_to))
),
best AS MATERIALIZED (
    SELECT DISTINCT ON (document_id) * FROM hits ORDER BY document_id, as_written DESC, rank DESC, chunk_id
),
seen AS (
    SELECT d.document_id, d.doc_number, d.title, d.document_type, d.doc_date, d.matter_id, d.matter_code,
           coalesce(m.matter_number, d.matter_code) AS matter_label, m.title AS matter_title,
           b.chunk_id, b.page_number, b.text, b.as_written, b.rank
    FROM best b
    JOIN documents d ON d.document_id = b.document_id
    JOIN matters m ON m.matter_id = d.matter_id
    JOIN permissions p ON p.matter_id = d.matter_id
    WHERE d.home_kind = 'matter' AND d.archived_at IS NULL AND {ACL_CLAUSE} AND {doc_acl('d')}
      {{scope}}
),
top AS (
    SELECT *, count(*) OVER () AS total, count(*) FILTER (WHERE as_written) OVER () AS written_total
    FROM seen ORDER BY as_written DESC, rank DESC, doc_date DESC NULLS LAST, document_id LIMIT %(limit)s
)
SELECT document_id, doc_number, title, document_type, doc_date, matter_id, matter_code, matter_label, matter_title,
       chunk_id, page_number, as_written, total, written_total,
       ts_headline('english', text, (SELECT words FROM q),
                   'StartSel={MARK_START}, StopSel={MARK_END}, MaxWords=30, MinWords=12, MaxFragments=1') AS snippet
FROM top ORDER BY as_written DESC, rank DESC, doc_date DESC NULLS LAST, document_id
"""


def find(
    conn, text: str, member_id: str | None, *, matter_ids: list[str] | None = None,
    words: str | None = None, limit: int = SHOWN,
) -> dict[str, Any] | None:
    """Documents holding every word of ``text``, those with the words as written first. None when there are none."""
    words = (words if words is not None else text).strip()
    # One word matches half the library: that is a search box's job, not evidence worth listing under an answer.
    if matter_ids == [] or len(re.findall(r"\w{2,}", words)) < 2:
        return None
    sql = _SQL.replace("{scope}", "AND d.matter_id = ANY(%(matter_ids)s)" if matter_ids is not None else "")
    rows = _fetch(conn, sql, {
        "phrase": text[:MAX_CHARS], "words": words[:MAX_CHARS], "member_id": member_id,
        "matter_ids": matter_ids, "limit": limit,
    })
    if not rows:
        return None
    total, written = int(rows[0]["total"]), int(rows[0]["written_total"])
    documents = [
        {**{k: r[k] for k in ("document_id", "doc_number", "title", "document_type", "matter_id", "matter_code",
                              "matter_label", "matter_title", "chunk_id", "page_number", "snippet")},
         "doc_date": str(r["doc_date"]) if r["doc_date"] else None, "as_written": bool(r["as_written"])}
        for r in rows
    ]
    return {"documents": documents, "total": total, "as_written": written}
