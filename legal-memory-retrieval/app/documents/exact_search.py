"""Shared exact document identity lookup for Ask and the search palette."""
from __future__ import annotations

import re

from psycopg.rows import dict_row

from app.api.acl import ACL_CLAUSE, doc_acl
from app.documents.numbers import parse

_LOOKUP_PREFIX = re.compile(r"^(?:find|show|open)\s+(?:me\s+)?(?:the\s+)?(?:document|file)\s+(?:(?:named|called|titled)\s+)?", re.I)
_QUOTE_PAIRS = {('"', '"'), ("“", "”")}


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
