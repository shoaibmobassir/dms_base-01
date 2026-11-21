"""Indexed lookup of candidate passages for questions about a holding or outcome."""
from __future__ import annotations

import re

from app.db.firm_context import firm_scope
from app.documents.opinions import DECISION_TYPE, Opinion, passage_role
from app.km.intent import asks_about_reasoning, decision_topic
from app.km.passages import MIN_PASSAGE_CHARS, _FROM, _SELECT, _public, rank_passages
from app.km.scope import ACL_SQL, DOC_SQL, _fetch
from app.retrieval.matter_resolver import chunk_or_tsquery

# There is no requirement for an imported judgment to have a document type.
# Keep a separate signal for a deciding body's language in the passage itself.
_FINDINGS = "hold | held | find | found | conclude | rule | decide | determine | dismiss | grant | uphold | order"
_ACTOR = "(court | tribunal | arbitrator | bench)"
_DECIDER = f"{_ACTOR} <2> ({_FINDINGS}) | {_ACTOR} <-> ({_FINDINGS})"
_SECONDARY_TYPE = (
    r"\m(draft|proposed|summary|notes?|memo|memorandum|claim|defen[cs]e|pleadings?|"
    r"submissions?|petitions?|affidavits?|arguments?|reply|letters?|email|transcript)\M"
)
_DECISION_LIMIT = 4
_END_CHUNKS = 6
_TOPIC_CHUNKS = 10
_DECIDING_DOCS = 2
_DECIDING_PASSAGES = 6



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
            "decider": _DECIDER, "secondary_type": _SECONDARY_TYPE, "decision_type": DECISION_TYPE,
            "limit": _DECISION_LIMIT,
        },
    )
    return [_public(row) for row in rows]


_OPINION_QUERY = re.compile(r"\b(?:dissent\w*|concurr\w*|separate opinion|majority|opinion of the court|per curiam)\b", re.I)
_JUSTICE = re.compile(
    r"\b(?i:justice|judge|lord|lady)\s+([A-ZÀ-ÖØ-Þ][^\W\d_]*(?:[’'-][^\W\d_]+)*)"
    r"|\b(?i:justice|judge|lord|lady)\s+([^\W\d_]+)(?=[’']s\b)",
)
_CASE_QUESTION = re.compile(r"\b(?:court|tribunal|appeal|judg(?:e)?ment|majority|opinion|remand)\b", re.I)
_NAVIGATION = re.compile(r"^\s*(?:please\s+)?(?:find|open|locate|pull|show me)\b", re.I)


def requested_opinions(question: str) -> tuple[list[str], str | None]:
    lower = question.casefold()
    roles = [role for prefix, role in (("dissent", "dissent"), ("concurr", "concurrence"))
             if re.search(rf"\b{prefix}", lower)]
    if not roles and re.search(r"\bseparate opinion", lower):
        roles = ["dissent", "concurrence", "separate"]
    author = _JUSTICE.search(question) if roles else None
    if not roles or re.search(r"\b(?:majority|opinion of the court|per curiam)\b", lower):
        roles.insert(0, "court")
    name = (author[1] or author[2]) if author else None
    return roles, re.sub(r"[’']s$", "", name.casefold()) if name else None


def _judgments(shortlisted: list[dict]) -> list[str]:
    return list(dict.fromkeys(hit["document_id"] for hit in shortlisted
                             if re.search(DECISION_TYPE, str(hit.get("document_type") or "").casefold())))[:_DECIDING_DOCS]


def opinion_passages(conn, question: str, member_id: str | None, shortlisted: list[dict]) -> tuple[list[dict], bool]:
    """Read passages only inside the requested indexed opinions of shortlisted judgments."""
    docs = _judgments(shortlisted)
    explicit_voice = bool(_OPINION_QUERY.search(question))
    lead_is_judgment = bool(shortlisted and shortlisted[0]["document_id"] in docs)
    if not docs or not explicit_voice and (_NAVIGATION.search(question)
            or not (lead_is_judgment or _CASE_QUESTION.search(question))):
        return [], explicit_voice
    tsq = chunk_or_tsquery(decision_topic(question) or question)
    if not tsq:
        return [], explicit_voice
    roles, author = requested_opinions(question)
    rows = _fetch(conn, f"""
        WITH q AS (SELECT to_tsquery('english', %(tsq)s) AS terms),
        selected AS (
            SELECT ids.doc_id, ids.pos
            FROM unnest(%(docs)s::text[]) WITH ORDINALITY AS ids(doc_id, pos)
        )
        SELECT picked.*
        FROM selected CROSS JOIN LATERAL (
            SELECT indexed.*
            FROM unnest(%(roles)s::text[]) AS requested(role)
            CROSS JOIN LATERAL (
                SELECT candidates.*
                FROM (
                    SELECT {_SELECT}, c.opinion_role, c.opinion_author, c.decision_kind,
                           ts_rank_cd(c.tsv, q.terms, 32) AS _lex,
                           max(c.page_number) OVER (PARTITION BY c.opinion_author) AS last_page,
                           min(c.page_number) OVER (PARTITION BY c.opinion_author) AS first_page
                    {_FROM} CROSS JOIN q
                    WHERE {firm_scope("c")} AND {ACL_SQL} AND {DOC_SQL} AND c.document_id = selected.doc_id
                      AND c.opinion_role = requested.role
                      AND (requested.role = 'court' OR %(author)s::text IS NULL
                           OR %(author)s = ANY(string_to_array(c.opinion_author, ' ')))
                      AND c.version_id IS NOT DISTINCT FROM d.current_version_id
                      AND d.archived_at IS NULL AND lower(coalesce(d.status, '')) <> 'draft'
                      AND NOT coalesce(c.is_parent, false) AND c.page_number IS NOT NULL
                      AND length(c.text) >= %(min_chars)s
                ) candidates
                ORDER BY (page_number = last_page OR
                           requested.role <> 'court' AND page_number <= first_page + 1) DESC,
                         _lex DESC, chunk_index DESC
                LIMIT 12
            ) indexed
        ) picked
        ORDER BY selected.pos, picked.opinion_role, picked._lex DESC, picked.chunk_index DESC
        """, {"docs": docs, "roles": roles, "author": author, "tsq": tsq, "member_id": member_id,
               "min_chars": MIN_PASSAGE_CHARS})
    if not rows:
        return [], explicit_voice
    # Allocate context to each requested voice in comparisons.
    hits = []
    for role in roles:
        group = [row for row in rows if row["opinion_role"] == role]
        ranked = rank_passages(question, group, limit=10 // len(roles), per_doc=8, ce_chars=1100)
        by_chunk = {row["chunk_id"]: row for row in group}
        for hit in ranked:
            meta = by_chunk[hit["chunk_id"]]
            label = Opinion(role, meta["opinion_author"]).label
            section = " · ".join(dict.fromkeys(value for value in (label, meta["decision_kind"],
                                                                  hit["section_title"]) if value))
            hits.append({**hit, "deciding_role": label, "section_title": section})
    return hits, True


def deciding_passages(conn, question: str, member_id: str | None, shortlisted: list[dict]) -> list[dict]:
    """Read topic matches and closing passages from at most two shortlisted judgments."""
    docs = _judgments(shortlisted)
    tsq = chunk_or_tsquery(decision_topic(question) or question)
    if not docs or not tsq:
        return []
    rows = _fetch(conn, f"""
        WITH selected AS MATERIALIZED (
            SELECT picked.doc_id, picked.pos
            FROM unnest(%(docs)s::text[]) WITH ORDINALITY AS picked(doc_id, pos)
            JOIN documents d ON d.document_id = picked.doc_id
            WHERE {firm_scope("d")} AND {DOC_SQL} AND NOT EXISTS (
                SELECT 1 FROM chunks labeled
                WHERE labeled.document_id = d.document_id AND labeled.firm_id = d.firm_id
                  AND labeled.version_id IS NOT DISTINCT FROM d.current_version_id
                  AND labeled.opinion_role IS NOT NULL
            )
        )
        SELECT picked.*
        FROM selected
        CROSS JOIN LATERAL (
            WITH tail AS (
                SELECT c.chunk_id
                {_FROM}
                WHERE {firm_scope("c")} AND {ACL_SQL} AND {DOC_SQL} AND c.document_id = selected.doc_id
                  AND d.archived_at IS NULL AND lower(coalesce(d.status, '')) <> 'draft'
                  AND c.version_id IS NOT DISTINCT FROM d.current_version_id
                  AND NOT coalesce(c.is_parent, false) AND length(c.text) >= %(min_chars)s
                ORDER BY c.chunk_index DESC
                LIMIT %(tail)s
            )
            SELECT {_SELECT}, (c.chunk_id IN (SELECT chunk_id FROM tail)) AS near_end,
                   ts_rank_cd(c.tsv, to_tsquery('english', %(tsq)s), 32) AS score
            {_FROM}
            WHERE {firm_scope("c")} AND {ACL_SQL} AND {DOC_SQL} AND c.document_id = selected.doc_id
              AND d.archived_at IS NULL AND lower(coalesce(d.status, '')) <> 'draft'
              AND c.version_id IS NOT DISTINCT FROM d.current_version_id
              AND NOT coalesce(c.is_parent, false) AND length(c.text) >= %(min_chars)s
              AND (c.chunk_id IN (SELECT chunk_id FROM tail) OR c.tsv @@ to_tsquery('english', %(tsq)s))
            ORDER BY near_end DESC, score DESC, c.chunk_index DESC
            LIMIT %(window)s
        ) picked
        ORDER BY selected.pos, picked.near_end DESC, picked.score DESC
        """, {"docs": docs, "tsq": tsq, "member_id": member_id, "min_chars": MIN_PASSAGE_CHARS,
               "tail": _END_CHUNKS, "window": _END_CHUNKS + _TOPIC_CHUNKS})
    ranked = []
    for row in rows:
        role = passage_role(row["text"], row.get("section_title") or "")
        if role:
            ranked.append((row, role))
    # A topical finding outranks an unrelated final order. When both address
    # the question, make room for the order as well as the court's reasoning.
    preferred_role = "Deciding finding" if asks_about_reasoning(question) else "Operative order"
    ranked.sort(key=lambda pair: (not bool(pair[0]["score"]), pair[1] != preferred_role,
                                  -float(pair[0]["score"] or 0), docs.index(pair[0]["document_id"])))
    return [{**_public(row), "deciding_role": role, "section_title": role}
            for row, role in ranked[:_DECIDING_PASSAGES]]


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
