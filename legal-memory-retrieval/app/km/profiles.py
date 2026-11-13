"""Build matter profile rows (text + the firm's embedding) for the resolver."""
from __future__ import annotations

from app.km.scope import _fetch


def profile_rows(conn, matter_ids: list[str] | None = None) -> list[dict]:
    # The firm acted for only, whatever the login (the owner login is not filtered by row-level security).
    where = "WHERE m.firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), m.firm_id)"
    if matter_ids:
        where += " AND m.matter_id = ANY(%(ids)s)"
    return _fetch(
        conn,
        f"""
        SELECT m.matter_id,
               concat_ws('. ',
                 m.title,
                 'Client: ' || cl.name,
                 nullif('Also known as: ' || array_to_string(cl.aliases, ', '), 'Also known as: '),
                 nullif('Counterparty: ' || coalesce(m.opposing_party, ''), 'Counterparty: '),
                 m.practice_area || ' ' || m.matter_type,
                 nullif(array_to_string(m.facts, ' '), ''),
                 nullif('Issues: ' || array_to_string(m.legal_issues, '; '), 'Issues: '),
                 -- Distinct titles of live documents, at most 12: duplicates and copies must not drown the matter's identity.
                 (SELECT 'Documents: ' || string_agg(t.title, '; ' ORDER BY t.first_date NULLS LAST, t.title)
                    FROM (SELECT d.title, min(d.doc_date) AS first_date FROM documents d
                          WHERE d.matter_id = m.matter_id AND d.visible_to IS NULL AND d.archived_at IS NULL
                          GROUP BY d.title ORDER BY min(d.doc_date) NULLS LAST, d.title LIMIT 12) t),
                 (SELECT 'Arguments: ' || string_agg(DISTINCT a.issue, '; ')
                    FROM arguments a WHERE a.matter_id = m.matter_id)
               ) AS profile_text
        FROM matters m JOIN clients cl ON cl.client_id = m.client_id
        {where}
        ORDER BY m.matter_id
        """,
        {"ids": matter_ids or []},
    )


def rebuild(conn, matter_ids: list[str] | None = None, batch: int = 64, profile_key: str | None = None) -> int:
    from app.embeddings.profiles import column, current_profile, embedder_for, get_profile

    rows = profile_rows(conn, matter_ids)
    profile = get_profile(profile_key) if profile_key else current_profile()
    embedder = embedder_for(profile)
    col = column(profile=profile, matter_profile=True)
    # MiniLM reads ~256 tokens; a long-context model (BGE-M3, 8k tokens) is given more of the profile.
    keep = 2000 if profile.dim <= 384 else 8000
    for start in range(0, len(rows), batch):
        chunk = rows[start:start + batch]
        # MiniLM reads ~256 tokens; lead with identity fields, which come first in the text.
        vectors = embedder.encode([r["profile_text"][:keep] for r in chunk])
        with conn.cursor() as cur:
            for r, vec in zip(chunk, vectors):
                cur.execute(
                    f"""
                    INSERT INTO matter_profiles (matter_id, profile_text, {col}, built_at)
                    VALUES (%s, %s, %s::vector, now())
                    ON CONFLICT (matter_id) DO UPDATE
                      SET profile_text = EXCLUDED.profile_text, {col} = EXCLUDED.{col}, built_at = now()
                    """,
                    (r["matter_id"], r["profile_text"], "[" + ",".join(f"{x:.6f}" for x in vec) + "]"),
                )
    conn.commit()
    from app.km.resolver import invalidate

    invalidate()
    return len(rows)
