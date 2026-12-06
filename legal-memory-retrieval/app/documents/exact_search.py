"""Shared exact document identity lookup for Ask and the search palette."""
from __future__ import annotations

import re

from psycopg.rows import dict_row

from app.api.acl import ACL_CLAUSE, doc_acl
from app.documents.numbers import parse

_LOOKUP_PREFIX = re.compile(r"^(?:find|show|open)\s+(?:me\s+)?(?:the\s+)?(?:document|file)\s+(?:(?:named|called|titled)\s+)?", re.I)
_QUOTE_PAIRS = {('"', '"'), ("“", "”")}

# A question that names its file: "<title>.xlsx explain this sheet", "<title>.docx\ncan you find this",
# "summarise DOC-DAC1A09BF7". The file is found by its whole title or id; the rest is what is asked of it.
_FILE_EXT = re.compile(r"\.(?:docx?|xlsx?|xlsm|pptx?|pdf|txt|csv|rtf|eml|msg|md)\b", re.I)
_DOCUMENT_ID = re.compile(r"\bDOC-[0-9A-F]{6,16}\b", re.I)
_LOOKUP_ONLY = re.compile(
    r"^(?:(?:hi|hey|hello|please|pls|kindly)[\s,]+)*(?:can|could|would|will)?\s*(?:you\s+)?(?:please\s+)?"
    r"(?:find|locate|open|show|get|fetch|pull\s+up|bring\s+up|search(?:\s+for)?|look\s+(?:for|up))"
    r"(?:\s+(?:me|it|this|that|thi\s*s|the\s+(?:file|document|doc|sheet)|this\s+(?:file|document|doc|sheet)))*"
    r"(?:\s+(?:for\s+me|please))?[\s?.!]*$",
    re.I,
)


def split_named_file(query: str) -> tuple[str | None, str]:
    """(file title or document id, what is asked of it). (None, query) when the question names no file.

    The title is what comes before the first file extension on the first line; a title mentioned in the
    middle of a sentence ("compare the lease with Foo.docx") is left to the search.
    """
    text = (query or "").strip()
    if not text:
        return None, ""
    if (ident := _DOCUMENT_ID.search(text)) is not None:
        rest = (text[: ident.start()] + " " + text[ident.end():]).strip(" \n\t:,-")
        return ident.group(0).upper(), " ".join(rest.split())
    first, _sep, rest = text.partition("\n")
    first = _LOOKUP_PREFIX.sub("", first.strip())
    match = _FILE_EXT.search(first)
    if not match or match.start() < 4:
        return None, text
    title = first[: match.end()].strip().strip("\"“”'")
    tail = " ".join((first[match.end():] + " " + rest).split()).strip(" :,-")
    return title, tail


# "can you open the side letter register excel", "pull up the engagement letter pdf for Quartz": an open/find
# request that describes a file by words of its title.
_OPEN_REQUEST = re.compile(
    r"^(?:(?:hi|hey|please|pls|kindly)[\s,]+)*(?:can|could|would|will)?\s*(?:you\s+)?(?:please\s+)?"
    r"(?:open|find|locate|show(?:\s+me)?|get(?:\s+me)?|fetch|pull\s+up|bring\s+up)\s+(?P<rest>.+?)[\s?.!]*$",
    re.I,
)
_FILE_KINDS = {
    "excel": ("xls",), "spreadsheet": ("xls",), "sheet": ("xls",), "workbook": ("xls",), "xlsx": ("xls",),
    "word": ("doc",), "docx": ("doc",), "pdf": ("pdf",), "deck": ("ppt",), "slides": ("ppt",), "powerpoint": ("ppt",),
    "file": (), "document": (), "doc": (), "copy": (),
}
_FILLER = frozenset("the a an me my our this that it for of on in to from with and please file document doc copy".split())


def described_documents(conn, query: str, member_id: str | None, *, limit: int = 6) -> list[dict]:
    """Files whose titles contain every content word of an open/find request (and match a named file kind)."""
    m = _OPEN_REQUEST.match((query or "").strip())
    if not m:
        return []
    words = re.findall(r"[\w'’]+", m.group("rest").lower())
    kinds = [k for w in words for k in _FILE_KINDS.get(w, ())]
    terms = [w for w in words if w not in _FILE_KINDS and w not in _FILLER and len(w) > 1]
    if not terms or len(terms) > 8 or not (kinds or any(w in _FILE_KINDS for w in words)):
        return []
    clauses = " AND ".join(f"d.title ILIKE %(t{i})s" for i in range(len(terms)))
    params: dict = {f"t{i}": f"%{t}%" for i, t in enumerate(terms)}
    if kinds:
        clauses += " AND lower(d.title) LIKE %(kind)s"
        params["kind"] = f"%.{kinds[0]}%"
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""
            SELECT d.document_id, d.doc_number, d.title, d.document_type,
                   d.matter_id, d.matter_code, coalesce(m.matter_number, d.matter_code) AS matter_label,
                   m.title AS matter_title, d.status, d.doc_date, d.author_name, 'described'::text AS match_kind
            FROM documents d
            JOIN matters m ON m.firm_id = d.firm_id AND m.matter_id = d.matter_id
            JOIN permissions p ON p.firm_id = d.firm_id AND p.matter_id = d.matter_id
            WHERE d.firm_id = nullif(current_setting('app.firm_id', true), '')
              AND d.home_kind = 'matter' AND d.archived_at IS NULL
              AND {clauses} AND {ACL_CLAUSE} AND {doc_acl('d')}
            ORDER BY d.doc_date DESC NULLS LAST, d.document_id
            LIMIT %(limit)s
            """,
            {**params, "member_id": member_id, "limit": limit},
        )
        return list(cur.fetchall())


def lookup_only(text: str) -> bool:
    """True when nothing is asked of the file beyond finding or opening it."""
    return not (text or "").strip() or bool(_LOOKUP_ONLY.match(text.strip()))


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
        by_id = bool(_DOCUMENT_ID.fullmatch(candidate))
        number = None if by_id else parse(candidate)
        if number and number[1] is not None:
            continue
        predicate = ("upper(d.document_id) = upper(%(value)s)" if by_id else
                     "d.doc_number = %(value)s" if number else "d.title COLLATE public.precentis_exact_title = %(value)s")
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
                {"value": number[0] if number else candidate, "match_kind": "id" if by_id else "number" if number else "title",
                 "limit": limit, "member_id": member_id, "matter_ids": matter_ids},
            )
            if rows := cur.fetchall():
                return rows
    return []
