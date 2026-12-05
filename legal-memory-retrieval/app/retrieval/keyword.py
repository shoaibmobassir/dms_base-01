from __future__ import annotations

from psycopg.rows import dict_row

from app.retrieval.matter_resolver import chunk_or_tsquery


def keyword_search(conn, query: str, member_id: str | None, limit: int = 50) -> list[dict]:
    tsquery = chunk_or_tsquery(query)
    if not tsquery:
        return []
    # chunks.tsv_full = chunk text + document title/code at weight A, stored and
    # GIN-indexed (migration 20260926b); the per-row concatenation it replaces forced a seq scan.
    match_vec = "c.tsv_full"
    def sql(expression: str, exclude: str = "") -> str:
        return f"""
        SELECT d.document_id, d.matter_id, d.matter_code, d.title, d.document_type,
               d.author_name, d.doc_date,
               m.client_name, m.court, m.practice_area,
               c.chunk_id, c.chunk_index, c.text, c.page_number, c.section_title,
               ts_rank_cd({match_vec}, {expression}) AS score,
               'keyword' AS channel
        FROM chunks c
        JOIN documents d ON d.document_id = c.document_id
        JOIN matters m ON m.matter_id = d.matter_id
        JOIN permissions p ON p.matter_id = c.matter_id
        WHERE c.firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), c.firm_id)  -- this firm only, whatever the login (plan 29 W1)
        AND d.archived_at IS NULL
        AND (
            (%(member_id)s::text IS NULL)
            OR ((p.restricted = FALSE OR %(member_id)s::text = ANY (p.allowed_members))
                AND NOT (%(member_id)s::text = ANY (p.denied_members)))
        )
        AND (%(member_id)s::text IS NULL OR c.visible_to IS NULL OR %(member_id)s::text = ANY (c.visible_to))
        AND ({match_vec}) @@ {expression}
        {exclude}
        ORDER BY score DESC, c.chunk_id
        LIMIT %(limit)s
    """
    with conn.cursor(row_factory=dict_row) as cur:
        params = {"tsquery": tsquery, "member_id": member_id, "limit": limit}
        exact = []
        if len(query.split(maxsplit=1)) > 1:
            # Let GIN find a contiguous phrase before the broader OR query. Sorting every
            # OR match by an exact-phrase predicate made common queries expensive.
            cur.execute(sql("phraseto_tsquery('english', %(phrase)s)"), {**params, "phrase": query[:2000]})
            exact = list(cur.fetchall())
            params["limit"] -= len(exact)
        if params["limit"] == 0:
            return exact
        params["seen"] = [r["chunk_id"] for r in exact]
        cur.execute(sql("to_tsquery('english', %(tsquery)s)", "AND NOT (c.chunk_id = ANY(%(seen)s))"), params)
        return [*exact, *cur.fetchall()]
