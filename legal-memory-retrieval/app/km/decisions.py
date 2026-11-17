"""Indexed lookup of candidate passages for questions about a holding or outcome."""
from __future__ import annotations

from app.db.firm_context import firm_scope
from app.km.intent import decision_topic
from app.km.passages import _FROM, _SELECT, _public
from app.km.scope import ACL_SQL, DOC_SQL, _fetch

# There is no requirement for an imported judgment to have a document type.
# Keep a separate signal for a deciding body's language in the passage itself.
_FINDINGS = "hold | held | find | found | conclude | rule | decide | determine | dismiss | grant | uphold | order"
_ACTOR = "(court | tribunal | arbitrator | bench)"
_DECIDER = f"{_ACTOR} <2> ({_FINDINGS}) | {_ACTOR} <-> ({_FINDINGS})"
_DECISION_TYPE = r"(^|[ -])(judg(e)?ment|award|order|decision|ruling)$"
_SECONDARY_TYPE = (
    r"\m(draft|proposed|summary|notes?|memo|memorandum|claim|defen[cs]e|pleadings?|"
    r"submissions?|petitions?|affidavits?|arguments?|reply|letters?|email|transcript)\M"
)
_DECISION_LIMIT = 4


def decision_passages(
    conn, question: str, member_id: str | None, *, matter_ids: list[str] | None = None,
) -> list[dict]:
    """Find topic-and-outcome matches using the existing passage GIN index."""
    topic = decision_topic(question)
    if topic is None or matter_ids == []:
        return []
    scoped = "AND c.matter_id = ANY(%(matters)s)" if matter_ids is not None else ""
    # Materialize matching chunk IDs so the planner can use the passage GIN
    # index before joining document metadata. Apply ACLs before limiting.
    # Keep one passage per document so a long judgment cannot fill the list.
    rows = _fetch(
        conn,
        f"""
        WITH q AS (
            SELECT plainto_tsquery('english', %(topic)s) AS topic,
                   to_tsquery('english', %(findings)s) AS findings,
                   to_tsquery('english', %(decider)s) AS decider
        ), matched AS MATERIALIZED (
            SELECT c.chunk_id, c.document_id, c.matter_id, c.page_number, c.is_parent,
                   ts_rank_cd(c.tsv, q.topic, 32) AS score,
                   c.tsv @@ q.decider AS has_decider
            FROM chunks c CROSS JOIN q
            WHERE {firm_scope("c")} AND numnode(q.topic) > 0
              AND c.tsv @@ (q.topic && q.findings) {scoped}
        ), shortlisted AS (
            SELECT DISTINCT ON (m.document_id) m.chunk_id, m.document_id, m.score
            FROM matched m
            JOIN documents d ON d.document_id = m.document_id
            JOIN permissions p ON p.matter_id = m.matter_id
            WHERE {ACL_SQL} AND {DOC_SQL} AND d.archived_at IS NULL
              AND lower(coalesce(d.status, '')) <> 'draft'
              AND lower(d.document_type) !~ %(secondary_type)s
              AND (lower(d.document_type) ~ %(decision_type)s OR m.has_decider)
            ORDER BY m.document_id, m.score DESC, (m.page_number IS NULL), m.is_parent, m.chunk_id
        ), best AS (
            SELECT chunk_id, score FROM shortlisted
            ORDER BY score DESC, chunk_id LIMIT %(limit)s
        )
        SELECT {_SELECT}, best.score
        {_FROM} JOIN best ON best.chunk_id = c.chunk_id
        ORDER BY best.score DESC, c.chunk_id
        """,
        {
            "member_id": member_id, "matters": matter_ids, "topic": topic, "findings": _FINDINGS,
            "decider": _DECIDER, "secondary_type": _SECONDARY_TYPE, "decision_type": _DECISION_TYPE,
            "limit": _DECISION_LIMIT,
        },
    )
    return [_public(row) for row in rows]


def merge_decision_passages(
    decisions: list[dict], ranked: list[dict], *, limit: int, per_doc: int,
) -> list[dict]:
    """Give decisions room in the answer while retaining hybrid retrieval."""
    if not decisions:
        return ranked
    hits: list[dict] = []
    seen: set[str] = set()
    per_document: dict[str, int] = {}
    for hit in (*decisions, *ranked):
        document = hit["document_id"]
        chunk = hit["chunk_id"]
        if chunk in seen or per_document.get(document, 0) >= per_doc:
            continue
        hits.append(hit)
        if len(hits) == limit:
            break
        seen.add(chunk)
        per_document[document] = per_document.get(document, 0) + 1
    return hits
