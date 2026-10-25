from __future__ import annotations

from pgvector import Vector
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

from app.embeddings.factory import get_embedder

_embedder = None


def _model():
    global _embedder
    if _embedder is None:
        _embedder = get_embedder()
    return _embedder


def semantic_search(conn, query: str, member_id: str | None, limit: int = 50) -> list[dict]:
    register_vector(conn)
    qvec = _model().encode([query])[0]
    sql = """
        SELECT d.document_id, d.matter_id, d.matter_code, d.title, d.document_type,
               d.author_name, d.doc_date,
               m.client_name, m.court, m.practice_area,
               c.chunk_id, c.chunk_index, c.text,
               1.0 - (c.embedding <=> %(qvec)s) AS score,
               'vector' AS channel
        FROM chunks c
        JOIN documents d ON d.document_id = c.document_id
        JOIN matters m ON m.matter_id = d.matter_id
        JOIN permissions p ON p.matter_id = c.matter_id
        WHERE c.embedding IS NOT NULL
        AND c.firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), c.firm_id)  -- this firm only, whatever the login (plan 29 W1)
        AND (
            (%(member_id)s::text IS NULL)
            OR ((p.restricted = FALSE OR %(member_id)s::text = ANY (p.allowed_members))
                AND NOT (%(member_id)s::text = ANY (p.denied_members)))
        )
        AND (%(member_id)s::text IS NULL OR c.visible_to IS NULL OR %(member_id)s::text = ANY (c.visible_to))
        ORDER BY c.embedding <=> %(qvec)s
        LIMIT %(limit)s
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, {"qvec": Vector(qvec), "member_id": member_id, "limit": limit})
        return list(cur.fetchall())
