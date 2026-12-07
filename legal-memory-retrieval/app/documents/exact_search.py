"""Shared exact document identity lookup for Ask and the search palette."""
from __future__ import annotations

import re

from psycopg.rows import dict_row

from app.api.acl import ACL_CLAUSE, doc_acl
from app.documents.numbers import parse

_LOOKUP_PREFIX = re.compile(r"^(?:find|show|open)\s+(?:me\s+)?(?:the\s+)?(?:document|file)\s+(?:(?:named|called|titled)\s+)?", re.I)
_QUOTE_PAIRS = {('"', '"'), ("“", "”")}
# A question that starts with a filename, then asks something about it.
_FILE_EXT = re.compile(r"\.(?:docx?|xlsx?|pptx?|pdf|txt|csv|rtf)\b", re.I)
_LOOKUP_ONLY = re.compile(
    r"^(?:please\s+)?(?:can you\s+|could you\s+|would you\s+)?"
    r"(?:find|locate|open|show|get)(?:\s+(?:me|this|it|the file|the document))?[\s?.!]*$",
    re.I,
)


def split_named_file(query: str) -> tuple[str | None, str]:
    """Split a question that starts with a filename into (title, the rest).

    ``Investor commitments register — side letter programme.xlsx``
    followed by ``explain the details of this sheet`` is that file, then the
    question. A title mentioned later in a sentence is left alone.
    """
    text = (query or "").strip()
    if not text:
        return None, ""
    first, sep, rest = text.partition("\n")
    first = first.strip()
    # "Find the document called Foo.docx" is a lookup phrase, not a filename the user pasted.
    if _LOOKUP_PREFIX.match(first):
        return None, text
    match = _FILE_EXT.search(first)
    if not match:
        return None, text
    title = first[: match.end()].strip()
    tail = first[match.end() :].strip()
    if sep:
        tail = (tail + "\n" + rest).strip()
    if len(title) < 8:
        return None, text
    return title, tail


def lookup_only(text: str) -> bool:
    """True when nothing was asked beyond finding or opening the file."""
    return not (text or "").strip() or bool(_LOOKUP_ONLY.match(text.strip()))


def file_passages(conn, document_id: str, member_id: str | None, *, max_chars: int = 12000) -> list[dict]:
    """Extracted text of one document the member may read, in file order."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""
            SELECT c.chunk_id, c.chunk_index, c.text, c.page_number,
                   d.document_id, d.title, d.document_type, d.matter_id, d.matter_code
            FROM chunks c
            JOIN documents d ON d.firm_id = c.firm_id AND d.document_id = c.document_id
            JOIN permissions p ON p.firm_id = d.firm_id AND p.matter_id = d.matter_id
            WHERE d.document_id = %(document_id)s
              AND d.firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), d.firm_id)
              AND d.archived_at IS NULL
              AND {ACL_CLAUSE} AND {doc_acl('d')}
            ORDER BY c.chunk_index
            """,
            {"document_id": document_id, "member_id": member_id},
        )
        rows = [dict(r) for r in cur.fetchall()]
    kept: list[dict] = []
    seen: set[str] = set()
    used = 0
    for row in rows:
        text = str(row.get("text") or "")
        # Ingest sometimes stores the same sheet twice. Reading it twice would
        # show every investor twice.
        if not text or text in seen or used >= max_chars:
            if not text or used >= max_chars:
                break
            continue
        seen.add(text)
        row["text"] = text[: max_chars - used]
        used += len(row["text"])
        kept.append(row)
    return kept


def describe_named_file(doc: dict, passages: list[dict]) -> str:
    """A readable account of one named file, without calling a model."""
    title = str(doc.get("title") or "This file")
    matter = str(doc.get("matter_title") or doc.get("matter_label") or doc.get("matter_code") or "its matter")
    ident = str(doc.get("document_id") or "")
    text = "\n".join(str(p.get("text") or "") for p in passages).strip()
    if not text:
        return f"“{title}” is filed on {matter} ({ident}), but there is no extracted text to read."
    body = _as_table(text) or text[:4000]
    return f"**{title}**\n\nFiled on {matter} ({ident}).\n\n{body}"


def _as_table(text: str) -> str | None:
    """Tab-separated sheet text as a markdown table. None when it is not a sheet."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    tabular = [ln.split("\t") for ln in lines if "\t" in ln]
    if len(tabular) < 2:
        return None
    width = max(len(row) for row in tabular)
    header, *body = tabular
    header = header + [""] * (width - len(header))
    header_key = tuple(str(value or "").strip() for value in header)
    # A repeated extract of the same sheet comes back as the same rows again,
    # sometimes with the header row copied into the body.
    fresh: list[list[str]] = []
    seen_rows: set[tuple[str, ...]] = set()
    for row in body:
        padded = tuple(str(value or "").strip() for value in row + [""] * (width - len(row)))
        if padded == header_key or padded in seen_rows:
            continue
        seen_rows.add(padded)
        fresh.append(row)
    body = fresh

    def cell(value: str) -> str:
        return value.replace("|", "/").strip() or " "

    def line(row: list[str]) -> str:
        padded = row + [""] * (width - len(row))
        return "| " + " | ".join(cell(c) for c in padded[:width]) + " |"

    shown = body[:30]
    rows = [line(header), "| " + " | ".join("---" for _ in range(width)) + " |", *(line(r) for r in shown)]
    if len(body) > len(shown):
        rows.append(f"\n{len(body) - len(shown)} further rows are in the file.")
    return "\n".join(rows)


def find_exact_documents(
    conn, query: str, member_id: str | None, *, matter_ids: list[str] | None = None,
    limit: int = 8, allow_lookup_phrase: bool = False,
) -> list[dict]:
    """Return authorized, active matter files that match the whole title or number.

    Version references stay on the version-aware path. Matching titles remain a
    list because an identical name can refer to several distinct files.
    """
    title = query.strip()
    if not title or len(title) > 512 or matter_ids == [] or limit < 1:
        return []
    variants = [title]
    if allow_lookup_phrase and (candidate := _LOOKUP_PREFIX.sub("", title)) != title:
        variants.append(candidate.strip())
    for candidate in dict.fromkeys(variants):
        if len(candidate) > 1 and (candidate[0], candidate[-1]) in _QUOTE_PAIRS:
            candidate = candidate[1:-1].strip()
        number = parse(candidate)
        if number and number[1] is not None:
            continue
        predicate = "d.doc_number = %(value)s" if number else "d.title COLLATE public.precentis_exact_title = %(value)s"
        within_scope = "AND d.matter_id = ANY(%(matter_ids)s)" if matter_ids is not None else ""
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"""
                SELECT d.document_id, d.doc_number, d.title, d.document_type,
                       d.matter_id, d.matter_code, coalesce(m.matter_number, d.matter_code) AS matter_label,
                       m.title AS matter_title,
                       d.status, d.doc_date, d.author_name,
                       %(match_kind)s::text AS match_kind
                FROM documents d
                JOIN matters m ON m.firm_id = d.firm_id AND m.matter_id = d.matter_id
                JOIN permissions p ON p.firm_id = d.firm_id AND p.matter_id = d.matter_id
                WHERE d.firm_id = nullif(current_setting('app.firm_id', true), '')
                  AND d.home_kind = 'matter' AND d.archived_at IS NULL
                  AND {predicate} AND {ACL_CLAUSE} AND {doc_acl('d')}
                  {within_scope}
                ORDER BY d.doc_date DESC NULLS LAST, d.document_id
                LIMIT %(limit)s
                """,
                {"value": number[0] if number else candidate, "match_kind": "number" if number else "title",
                 "limit": limit, "member_id": member_id, "matter_ids": matter_ids},
            )
            if rows := cur.fetchall():
                return rows
    return []
