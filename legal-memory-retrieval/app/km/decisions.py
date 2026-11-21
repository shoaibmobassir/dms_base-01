"""Indexed lookup of candidate passages for questions about a holding or outcome."""
from __future__ import annotations

import re

from app.db.firm_context import firm_scope
from app.km.intent import asks_about_reasoning, decision_topic
from app.km.passages import MIN_PASSAGE_CHARS, _FROM, _SELECT, _public
from app.km.scope import ACL_SQL, DOC_SQL, _fetch
from app.retrieval.matter_resolver import chunk_or_tsquery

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
_END_CHUNKS = 6
_TOPIC_CHUNKS = 10
_DECIDING_DOCS = 2
_DECIDING_PASSAGES = 6

_OTHER_VOICE = re.compile(
    r"\b(?:syllabus|dissent(?:ing)?|concurr(?:ence|ing)|submissions? (?:of|for|on behalf)|"
    r"(?:appellant|respondent|petitioner).?s (?:submissions?|arguments?))\b",
    re.I,
)
_SEPARATE_HEADER = re.compile(r"^\s*(?:syllabus\s*$|[A-Z .’'-]+,\s*(?:C\.\s*)?J\.,\s*(?:dissenting|concurring)\b)", re.M)
_OPERATIVE = re.compile(
    r"\b(?:it is so ordered|no order as to costs?|hereby (?:ordered|dismissed|set aside|allowed|directed)|"
    r"(?:appeal|petition|judgment|order)\b[^.!?]{0,65}\b(?:is|are)\s+(?:partly\s+)?"
    r"(?:allowed|affirmed|reversed|vacated|remanded|dismissed|set aside)|"
    r"is (?:hereby )?(?:affirmed|set aside|found to be legally tenable)|"
    r"we (?:therefore |accordingly )?(?:reverse|vacate|affirm|remand|dismiss)|"
    r"we (?:do not reach|have no occasion to address)|"
    r"the (?:appellant|respondent) is directed to approach)\b",
    re.I,
)
_FINDING = re.compile(
    r"\b(?:we (?:therefore |accordingly |thus )?(?:hold|find|conclude|agree)|"
    r"this court (?:holds|finds|concludes)|the tribunal (?:finds|holds|concludes)|"
    r"(?:we|the tribunal) (?:are|is) of the (?:considered )?view)\b",
    re.I,
)
_ATTRIBUTED_ARGUMENT = re.compile(
    r"\b(?:counsel|applicant|appellant|respondent|petitioner)\b[^.!?]{0,75}"
    r"\b(?:submits?|submitted|contends?|contended|argues?|argued|urges?|urged)\b",
    re.I,
)
_EARLIER_DECISION = re.compile(
    r"\b(?:lower court|court below|court of appeals|commission|trial court)\b[^.!?]{0,70}"
    r"\b(?:held|found|stated|concluded|ruled)\b",
    re.I,
)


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


def passage_role(text: str, section: str = "") -> str | None:
    """Identify explicit deciding language conservatively in an attributed passage."""
    if _OTHER_VOICE.search(section) or _SEPARATE_HEADER.search("\n".join(text.splitlines()[:10])):
        return None
    flat = " ".join(text.split())
    for role, pattern in (("Operative order", _OPERATIVE), ("Deciding finding", _FINDING)):
        for match in pattern.finditer(flat):
            prior = flat[max(0, match.start() - 120):match.start()]
            if not (_ATTRIBUTED_ARGUMENT.search(prior) or _EARLIER_DECISION.search(prior)):
                return role
    return None


def deciding_passages(conn, question: str, member_id: str | None, shortlisted: list[dict]) -> list[dict]:
    """Read topic matches and closing passages from at most two shortlisted judgments."""
    docs = list(dict.fromkeys(
        hit["document_id"] for hit in shortlisted
        if re.search(_DECISION_TYPE, str(hit.get("document_type") or "").casefold())
    ))[:_DECIDING_DOCS]
    tsq = chunk_or_tsquery(decision_topic(question) or question)
    if not docs or not tsq:
        return []
    rows = _fetch(conn, f"""
        SELECT picked.*
        FROM unnest(%(docs)s::text[]) WITH ORDINALITY AS selected(doc_id, pos)
        CROSS JOIN LATERAL (
            WITH tail AS (
                SELECT c.chunk_id
                {_FROM}
                WHERE {firm_scope("c")} AND {ACL_SQL} AND {DOC_SQL} AND c.document_id = selected.doc_id
                  AND d.archived_at IS NULL AND lower(coalesce(d.status, '')) <> 'draft'
                  AND (c.version_id IS NULL OR c.version_id = d.current_version_id)
                  AND NOT coalesce(c.is_parent, false) AND length(c.text) >= %(min_chars)s
                ORDER BY c.chunk_index DESC
                LIMIT %(tail)s
            )
            SELECT {_SELECT}, (c.chunk_id IN (SELECT chunk_id FROM tail)) AS near_end,
                   ts_rank_cd(c.tsv, to_tsquery('english', %(tsq)s), 32) AS score
            {_FROM}
            WHERE {firm_scope("c")} AND {ACL_SQL} AND {DOC_SQL} AND c.document_id = selected.doc_id
              AND d.archived_at IS NULL AND lower(coalesce(d.status, '')) <> 'draft'
              AND (c.version_id IS NULL OR c.version_id = d.current_version_id)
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
