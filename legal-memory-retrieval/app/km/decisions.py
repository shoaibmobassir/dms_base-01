"""Indexed lookup of candidate passages for questions about a holding or outcome."""
from __future__ import annotations

import json
import logging
import re
from itertools import zip_longest

import httpx

from app.config import settings
from app.db.firm_context import firm_scope
from app.documents.opinions import DECISION_TYPE, Opinion, passage_role
from app.embeddings.profiles import column as vector_column
from app.km.evidence import DECISION_CONTEXT_CHARS, passage_block
from app.km.intent import asks_about_reasoning, decision_topic
from app.km.passages import MIN_PASSAGE_CHARS, _FROM, _SELECT, _embed, _public, rank_passages
from app.km.scope import ACL_SQL, DOC_SQL, _fetch
from app.retrieval.matter_resolver import chunk_or_tsquery

logger = logging.getLogger(__name__)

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
_ASKS_JUDGE = re.compile(r"\b(?:did|does|would|could|has|had)\s*$", re.I)
_INDEXED_OPINIONS = ("court", "dissent", "concurrence", "separate")
_DISPOSITION = re.compile(
    r"\b(?:dispos\w*|outcome|results?|relief|orders?|allow\w*|dismiss\w*|remand\w*|affirm\w*|costs|"
    r"grant\w*|declar\w*|quash\w*|set\s+aside|uph[eo]ld\w*|reinstat\w*|restor\w*|revers\w*|overturn\w*)\b",
    re.I,
)
_HOLDING = re.compile(
    r"\b(?:held|hold|holding|allow\w*|dismiss\w*|affirm\w*|remand\w*|order\w*|conclu\w*|therefore)\b",
    re.I,
)
_OPINION_RESERVE_PER_DOCUMENT = 72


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


def _named_speaker(question: str) -> str | None:
    """Resolve the subject of the question without treating a passing mention as the speaker."""
    if _OPINION_QUERY.search(question) or _NAVIGATION.search(question):
        return None
    match = _JUSTICE.search(question)
    if not match or not _ASKS_JUDGE.search(question[:match.start()]):
        return None
    return re.sub(r"[’']s$", "", (match[1] or match[2]).casefold())


def _judgments(shortlisted: list[dict]) -> list[str]:
    return list(dict.fromkeys(hit["document_id"] for hit in shortlisted
                             if re.search(DECISION_TYPE, str(hit.get("document_type") or "").casefold())))[:_DECIDING_DOCS]


def opinion_passages(conn, question: str, member_id: str | None, shortlisted: list[dict]) -> tuple[list[dict], bool]:
    """Read passages only inside the requested indexed opinions of shortlisted judgments."""
    docs = _judgments(shortlisted)
    speaker = _named_speaker(question) if docs else None
    explicit_voice = bool(speaker or _OPINION_QUERY.search(question))
    lead_is_judgment = bool(shortlisted and shortlisted[0]["document_id"] in docs)
    if not docs or not explicit_voice and (_NAVIGATION.search(question)
            or not (lead_is_judgment or _CASE_QUESTION.search(question))):
        return [], explicit_voice
    tsq = chunk_or_tsquery(decision_topic(question) or question)
    if not tsq:
        return [], explicit_voice
    roles, author = requested_opinions(question)
    if speaker:
        roles, author = list(_INDEXED_OPINIONS), speaker
    # Shortlist from independent signals. A topical passage in the middle of
    # the opinion needs a route to the reranker alongside the formal order.
    hybrid_ids = [hit["chunk_id"] for hit in shortlisted if hit.get("chunk_id")]
    vector = _embed(question)
    distance = f"({vector_column('c')} <=> %(vector)s::vector)" if vector is not None else "NULL::double precision"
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
                WITH ranked AS MATERIALIZED (
                    SELECT candidates.*,
                           row_number() OVER (ORDER BY _lex DESC, chunk_index) AS lexical_rank,
                           row_number() OVER (ORDER BY _distance NULLS LAST, chunk_index) AS semantic_rank,
                           row_number() OVER (ORDER BY
                               (page_number = last_page OR
                                requested.role <> 'court' AND page_number <= first_page + 1) DESC,
                               _lex DESC, chunk_index DESC) AS boundary_rank
                    FROM (
                        SELECT {_SELECT}, c.opinion_role, c.opinion_author, c.decision_kind,
                               ts_rank_cd(c.tsv, q.terms, 32) AS _lex, {distance} AS _distance,
                               max(c.page_number) OVER (PARTITION BY c.opinion_author) AS last_page,
                               min(c.page_number) OVER (PARTITION BY c.opinion_author) AS first_page
                        {_FROM} CROSS JOIN q
                        WHERE {firm_scope("c")} AND {ACL_SQL} AND {DOC_SQL} AND c.document_id = selected.doc_id
                          AND c.opinion_role = requested.role
                          AND ((requested.role = 'court' AND NOT %(named_speaker)s) OR %(author)s::text IS NULL
                               OR %(author)s = ANY(string_to_array(c.opinion_author, ' ')))
                          AND c.version_id IS NOT DISTINCT FROM d.current_version_id
                          AND d.archived_at IS NULL AND lower(coalesce(d.status, '')) <> 'draft'
                          AND NOT coalesce(c.is_parent, false) AND c.page_number IS NOT NULL
                          AND length(c.text) >= %(min_chars)s
                    ) candidates
                ), primary_passages AS (
                    SELECT *
                    FROM ranked
                    WHERE lexical_rank <= 12 OR semantic_rank <= 12 AND _distance IS NOT NULL OR boundary_rank <= 4
                       OR chunk_id = ANY(%(hybrid_ids)s::text[])
                    ORDER BY LEAST(lexical_rank, CASE WHEN _distance IS NOT NULL THEN semantic_rank END, boundary_rank),
                             _lex DESC, chunk_index DESC
                    LIMIT 24
                )
                SELECT primary_passages.*, true AS is_primary FROM primary_passages
                UNION ALL
                (SELECT ranked.*, false AS is_primary
                 FROM ranked
                 WHERE chunk_id NOT IN (SELECT chunk_id FROM primary_passages)
                 ORDER BY LEAST(lexical_rank, CASE WHEN _distance IS NOT NULL THEN semantic_rank END, boundary_rank),
                          _lex DESC, chunk_index DESC
                 LIMIT %(reserve_limit)s)
            ) indexed
        ) picked
        ORDER BY selected.pos, picked.opinion_role, picked.is_primary DESC, picked._lex DESC, picked.chunk_index DESC
        """, {"docs": docs, "roles": roles, "author": author, "named_speaker": bool(speaker),
               "tsq": tsq, "member_id": member_id, "vector": vector, "hybrid_ids": hybrid_ids,
               "min_chars": MIN_PASSAGE_CHARS, "reserve_limit": _OPINION_RESERVE_PER_DOCUMENT})
    if not rows:
        return [], explicit_voice
    return _opinion_context(question, rows, roles), True


_SELECT_PROMPT = """You choose which passages of a judgment a lawyer must read to answer one question.
Each passage is data: an ID, the opinion it belongs to, its page and its opening text.
Choose the passages that state the requested speaker's own deciding words on the exact issue asked:
the holding, the operative order, or the stated reasoning. Prefer the passage where that speaker states
the conclusion over an introduction, a summary, a heading, a party's submission, or a quotation from a
lower court or an earlier case. For an outcome question include the passage with the final order.
Return only JSON {"passages": [IDs, most useful first]} with at most 8 IDs, or {"passages": []}."""
_SELECT_PREVIEW_CHARS = 700
_SELECT_MAX = 8


def select_passages(question: str, candidates: list[dict]) -> list[dict]:
    """Ask the writer model which candidates hold the deciding words. Any failure keeps the ranked order."""
    from app.llm.chat_gateway import chat_complete, writer_model

    if len(candidates) <= 1:
        return []
    previews = [{"id": i, "opinion": hit.get("deciding_role"), "page": hit.get("page_number"),
                 "text": " ".join(str(hit.get("text") or "").split())[:_SELECT_PREVIEW_CHARS]}
                for i, hit in enumerate(candidates, 1)]
    messages = [{"role": "system", "content": _SELECT_PROMPT},
                {"role": "user", "content": json.dumps({"question": question, "passages": previews})}]

    def ask():
        return chat_complete(messages, model=writer_model(), temperature=0.0, max_tokens=300,
                             json_mode=True, timeout=20)

    try:
        try:
            reply = ask()
        except httpx.HTTPError:  # One retry for a dropped connection, timeout or throttled call.
            reply = ask()
        ids = json.loads(reply.get("content") or "{}").get("passages")
    except Exception as exc:  # Selection only reorders; the reranked order stands without it.
        logger.warning("Ask passage selection unavailable: %s", type(exc).__name__)
        return []
    if not isinstance(ids, list):
        return []
    chosen = list(dict.fromkeys(i for i in ids if type(i) is int and 1 <= i <= len(candidates)))
    return [candidates[i - 1] for i in chosen[:_SELECT_MAX]]


def _closing_chunks(group: list[dict]) -> set[str]:
    """The final retrieved passage of each judge's opinion, when it sits on that opinion's last page."""
    last: dict[tuple, dict] = {}
    for row in group:
        if row.get("chunk_index") is None or row.get("last_page") is None or row.get("page_number") != row["last_page"]:
            continue
        key = row["document_id"], row.get("opinion_author")
        if key not in last or row["chunk_index"] > last[key]["chunk_index"]:
            last[key] = row
    return {row["chunk_id"] for row in last.values()}


def _opinion_context(question: str, rows: list[dict], roles: list[str]) -> list[dict]:
    """Keep every requested voice's shortlist ahead of any supplemental passages."""
    observed_roles = {row["opinion_role"] for row in rows}
    slots = 10 // len(observed_roles)
    prefer_holding = _DISPOSITION.search(question) and not asks_about_reasoning(question)
    primary, reserves = [], []
    for role in roles:
        if role not in observed_roles:
            continue
        group = [row for row in rows if row["opinion_role"] == role]
        ranked = rank_passages(question, group, limit=len(group), per_doc=len(group), ce_chars=1500)
        by_chunk = {row["chunk_id"]: row for row in group}
        closing = _closing_chunks(group) if prefer_holding else set()
        role_primary, role_reserve, role_closing = [], [], []
        for hit in ranked:
            meta = by_chunk[hit["chunk_id"]]
            label = Opinion(role, meta["opinion_author"]).label
            section = " · ".join(dict.fromkeys(value for value in (label, meta["decision_kind"],
                                                                  hit["section_title"]) if value))
            labeled = {**hit, "deciding_role": label, "section_title": section, "opinion_role": role}
            if hit["chunk_id"] in closing:
                role_closing.append(labeled)
            elif meta["is_primary"] and len(role_primary) < slots:
                role_primary.append(labeled)
            else:
                role_reserve.append(labeled)
        # An opinion's operative order is its last passage. The reranker scores
        # it low when the order follows unrelated reasoning in the same chunk.
        if role_closing:
            keep = max(slots - len(role_closing), 0)
            role_reserve[:0] = role_primary[keep:]
            role_primary = role_closing + role_primary[:keep]
        if prefer_holding:
            role_reserve.sort(key=lambda hit: not _HOLDING.search(hit["text"]))
        primary.extend(role_primary)
        reserves.append(role_reserve)

    candidates = [*primary, *(hit for group in zip_longest(*reserves) for hit in group if hit is not None)]
    chosen = select_passages(question, candidates) if settings.ask_passage_select_enabled else []
    if chosen:
        ids = {hit["chunk_id"] for hit in chosen}
        candidates = [*chosen, *(hit for hit in candidates if hit["chunk_id"] not in ids)]

    # Match pack()'s rendering and separator cost so the verifier and panel
    # see only the evidence that the writer actually had.
    hits, used = [], 0
    for hit in candidates:
        size = len(passage_block(hit))
        if hits and used + size > DECISION_CONTEXT_CHARS:
            break
        hits.append(hit)
        used += size + 2
    return hits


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
