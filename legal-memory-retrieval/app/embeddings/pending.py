"""Embed chunks that have no vector yet, for specific documents.

Upload ingest writes chunks (keyword-searchable) but not vectors; without this,
uploaded documents were invisible to vector retrieval until someone ran
``scripts/embed.py`` by hand. Each chunk is embedded with its firm's embedding profile
(``app.embeddings.profiles``) and stored in that profile's column.
"""
from __future__ import annotations

import logging

from pgvector import Vector
from pgvector.psycopg import register_vector

from app.db.connection import connect

log = logging.getLogger(__name__)

_BATCH = 128


def _get_embedder():
    """The embedder of the firm the code acts for (kept for callers that embed a question)."""
    from app.embeddings.profiles import current_embedder

    return current_embedder()


def _firms_of(document_ids: list[str]) -> list[str]:
    from app.db.firm_context import get_firm

    firm = get_firm()
    if firm:
        return [firm]
    # Acting for no firm (a script): each document's own firm decides its model.
    with connect("system") as conn:
        rows = conn.execute("SELECT DISTINCT firm_id FROM chunks WHERE document_id = ANY(%s)", (document_ids,)).fetchall()
    return [r["firm_id"] for r in rows]


def embed_pending_chunks(document_ids: list[str], *, profile_key: str | None = None) -> int:
    """Embed every un-embedded chunk of ``document_ids``. Returns chunks embedded.

    ``profile_key`` fills another profile's column instead of the firm's current one (used while a firm is moved
    to a new model, before it is switched over)."""
    if not document_ids:
        return 0
    from app.db.firm_context import use_firm
    from app.embeddings.profiles import column, embedder_for, get_profile, profile_for_firm

    total = 0
    for firm_id in _firms_of(document_ids):
        profile = get_profile(profile_key) if profile_key else profile_for_firm(firm_id)
        embedder = embedder_for(profile)
        col = column(profile=profile)
        with use_firm(firm_id), connect() as conn:
            register_vector(conn)
            while True:
                rows = conn.execute(
                    f"""
                    SELECT chunk_id, text FROM chunks
                    WHERE {col} IS NULL AND document_id = ANY(%s) AND firm_id = %s
                    ORDER BY chunk_id LIMIT %s
                    """,
                    (document_ids, firm_id, _BATCH),
                ).fetchall()
                if not rows:
                    break
                vectors = embedder.encode([r["text"] for r in rows])
                with conn.cursor() as cur:
                    cur.executemany(
                        f"UPDATE chunks SET {col} = %s WHERE chunk_id = %s",
                        [(Vector(vec), row["chunk_id"]) for row, vec in zip(rows, vectors)],
                    )
                conn.commit()
                total += len(rows)
    log.info("embedded %d chunks for %d documents", total, len(document_ids))
    return total


def embed_firm(firm_id: str, *, profile_key: str | None = None, batch_docs: int = 200, progress=None) -> int:
    """Embed every chunk of one firm that has no vector in the profile's column. Returns chunks embedded.

    Safe to stop and run again: it only fills what is still empty."""
    from app.db.firm_context import use_firm
    from app.embeddings.profiles import column, get_profile, profile_for_firm

    profile = get_profile(profile_key) if profile_key else profile_for_firm(firm_id)
    col = column(profile=profile)
    total = 0
    with use_firm(firm_id):
        while True:
            with connect() as conn:
                docs = [r["document_id"] for r in conn.execute(
                    f"SELECT DISTINCT document_id FROM chunks WHERE firm_id = %s AND {col} IS NULL LIMIT %s",
                    (firm_id, batch_docs),
                ).fetchall()]
            if not docs:
                return total
            done = embed_pending_chunks(docs, profile_key=profile.key)
            if done == 0:  # nothing could be written (should not happen); stop rather than loop
                return total
            total += done
            if progress:
                progress(total)


def missing_vectors(firm_id: str, profile_key: str) -> tuple[int, int]:
    """(chunks without a vector in the profile's column, all chunks) for one firm."""
    from app.db.firm_context import use_firm
    from app.embeddings.profiles import column, get_profile

    col = column(profile=get_profile(profile_key))
    with use_firm(firm_id), connect() as conn:
        row = conn.execute(
            f"SELECT count(*) FILTER (WHERE {col} IS NULL) AS missing, count(*) AS total FROM chunks WHERE firm_id = %s",
            (firm_id,),
        ).fetchone()
    return row["missing"], row["total"]
