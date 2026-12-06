"""Passage evidence for Ask the Firm.

Inside a resolved scope the candidate universe is small (one matter is at
most a few thousand chunks), so we can afford to rank it properly: BM25 and
an exact (non-ANN) vector scan restricted to the scoped matters, merged, with
heading-only chunks dropped and parent/child duplicates collapsed, then a
cross-encoder over the survivors. The top passages are kept with a per-document
cap so one long agreement cannot crowd out the board resolution.
"""
from __future__ import annotations

import re
from typing import Any

from app.embeddings.profiles import column as vector_column
from app.km.scope import ACL_SQL, DOC_SQL, _fetch
from app.retrieval.matter_resolver import chunk_or_tsquery

MIN_PASSAGE_CHARS = 60
# The cross-encoder is the slow step on CPU. In scope, candidates are first ordered by reciprocal-rank fusion of the
# BM25 and vector lists; only the best CE_CANDIDATES are scored, on their first CE_CHARS characters (None scores all).
# Plan 37 C1 (evals/scoped_rerank_bench.py, 80 questions, interleaved): 40 x 700 cut the scoped search from 736 to
# 429 ms p50 and 1,612 to 897 ms p95 with the same supporting-document and fact recall in the top 14.
CE_CANDIDATES: int | None = 40
CE_CHARS = 700
RRF_K = 60

_SELECT = """
    c.chunk_id, c.chunk_index, c.document_id, c.matter_id, c.text, c.page_number, c.version_id,
    c.section_title, c.parent_chunk_id, c.is_parent,
    d.title, d.document_type, d.doc_date, d.author_name, d.matter_code,
    cl.name AS client_name, m.title AS matter_title, m.court, m.practice_area
"""
_FROM = """
    FROM chunks c
    JOIN documents d ON d.document_id = c.document_id
    JOIN matters m ON m.matter_id = c.matter_id
    JOIN clients cl ON cl.client_id = m.client_id
    JOIN permissions p ON p.matter_id = c.matter_id
"""


def _is_heading(row: dict) -> bool:
    text = " ".join(str(row.get("text") or "").split())
    if len(text) < MIN_PASSAGE_CHARS:
        return True
    stem = re.sub(r"\.(docx?|pdf|txt)$", "", str(row.get("title") or ""), flags=re.I).strip().lower()
    return bool(stem) and text.lower() == stem


def _collapse(rows: list[dict]) -> list[dict]:
    """Keep one row per passage (a parent and its child carry the same text)."""
    best: dict[str, dict] = {}
    for r in rows:
        key = r.get("parent_chunk_id") or r["chunk_id"]
        cur = best.get(key)
        if cur is None or float(r.get("_lex", 0)) + float(r.get("_vec", 0)) > float(cur.get("_lex", 0)) + float(cur.get("_vec", 0)):
            merged = dict(r)
            if cur is not None:
                merged["_lex"] = max(float(cur.get("_lex", 0)), float(r.get("_lex", 0)))
                merged["_vec"] = max(float(cur.get("_vec", 0)), float(r.get("_vec", 0)))
            best[key] = merged
        else:
            cur["_lex"] = max(float(cur.get("_lex", 0)), float(r.get("_lex", 0)))
            cur["_vec"] = max(float(cur.get("_vec", 0)), float(r.get("_vec", 0)))
    return list(best.values())


def _embed(question: str) -> str | None:
    try:
        from app.embeddings.profiles import encode_query
        from app.retrieval.engine_v2 import _get_embedder

        vec = encode_query(_get_embedder(), [question])[0]
        return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
    except Exception:
        return None


def _cross_encode(question: str, rows: list[dict], chars: int = 1200) -> list[float]:
    try:
        from app.retrieval.reranker import _predict

        pairs = [(question, f"{r.get('title') or ''}\n{(r.get('text') or '')[:chars]}") for r in rows]
        return _predict(pairs)
    except Exception:
        return [float(r.get("_lex", 0)) + float(r.get("_vec", 0)) for r in rows]


def scoped_passages(
    conn,
    question: str,
    matter_ids: list[str],
    member_id: str | None,
    *,
    limit: int = 14,
    per_doc: int = 4,
    overview: bool = False,
) -> list[dict]:
    if not matter_ids:
        return []
    base = {"member_id": member_id, "ids": list(matter_ids)}
    cands: list[dict] = []
    tsq = chunk_or_tsquery(question)
    if tsq:
        cands += [
            {**r, "_lex": float(r["lex"])}
            for r in _fetch(
                conn,
                f"""
                SELECT {_SELECT}, ts_rank_cd(c.tsv, to_tsquery('english', %(tsq)s)) AS lex
                {_FROM}
                WHERE {ACL_SQL} AND {DOC_SQL} AND c.matter_id = ANY(%(ids)s)
                  AND c.tsv @@ to_tsquery('english', %(tsq)s)
                ORDER BY lex DESC LIMIT 60
                """,
                {**base, "tsq": tsq},
            )
        ]
    vec = _embed(question)
    if vec:
        # "+ 0" keeps the planner off the HNSW index so the scan is exact within scope.
        cands += [
            {**r, "_vec": float(r["sim"])}
            for r in _fetch(
                conn,
                f"""
                SELECT {_SELECT}, 1 - ({vector_column("c")} <=> %(v)s::vector) AS sim
                {_FROM}
                WHERE {ACL_SQL} AND {DOC_SQL} AND c.matter_id = ANY(%(ids)s) AND {vector_column("c")} IS NOT NULL
                ORDER BY ({vector_column("c")} <=> %(v)s::vector) + 0 LIMIT 60
                """,
                {**base, "v": vec},
            )
        ]
    if overview:
        # Opening passages of every document: parties, recitals, operative purpose.
        cands += _fetch(
            conn,
            f"""
            SELECT * FROM (
              SELECT {_SELECT}, row_number() OVER (PARTITION BY c.document_id ORDER BY c.chunk_index) AS rn
              {_FROM}
              WHERE {ACL_SQL} AND {DOC_SQL} AND c.matter_id = ANY(%(ids)s) AND length(c.text) >= {MIN_PASSAGE_CHARS}
            ) x WHERE rn <= 4
            """,
            base,
        )
    rows = [r for r in _collapse(cands) if not _is_heading(r)]
    return rank_passages(question, _fused_top(rows, CE_CANDIDATES, keep_openings=overview),
                         limit=limit, per_doc=per_doc, overview=overview, ce_chars=CE_CHARS)


def _fused_top(rows: list[dict], n: int | None, *, keep_openings: bool) -> list[dict]:
    """The ``n`` rows ranked best by reciprocal-rank fusion of the BM25 and vector lists (all rows when ``n`` is None).

    An overview keeps every document's opening passages as well: they carry neither score but answer "what is this".
    """
    if n is None or len(rows) <= n:
        return rows

    def ranks(key: str) -> dict[str, int]:
        scored = sorted((r for r in rows if key in r), key=lambda r: -float(r[key]))
        return {r["chunk_id"]: i for i, r in enumerate(scored)}

    lex, vec = ranks("_lex"), ranks("_vec")

    def fused(r: dict) -> float:
        cid = r["chunk_id"]
        return sum(1.0 / (RRF_K + rk[cid] + 1) for rk in (lex, vec) if cid in rk)

    ordered = sorted(rows, key=lambda r: -fused(r))
    top = ordered[:n]
    if keep_openings:
        top += [r for r in ordered[n:] if "_lex" not in r and "_vec" not in r]
    return top


def rank_passages(
    question: str,
    rows: list[dict],
    *,
    limit: int = 14,
    per_doc: int = 4,
    overview: bool = False,
    ce_chars: int = 1200,
) -> list[dict]:
    rows = [r for r in rows if not _is_heading(r)]
    if not rows:
        return []
    ce = _cross_encode(question, rows, ce_chars)
    for r, s in zip(rows, ce):
        r["ce_score"] = float(s)
        r["score"] = float(s)
    rows.sort(key=lambda r: -r["score"])
    out: list[dict] = []
    per: dict[str, int] = {}
    if overview:
        # Guarantee every document is represented once before filling by score.
        for r in sorted(rows, key=lambda r: (r["document_id"], r.get("chunk_index") or 0)):
            if r["document_id"] not in per:
                per[r["document_id"]] = 1
                out.append(r)
    for r in rows:
        if len(out) >= limit:
            break
        if r in out or per.get(r["document_id"], 0) >= per_doc:
            continue
        per[r["document_id"]] = per.get(r["document_id"], 0) + 1
        out.append(r)
    out.sort(key=lambda r: -r["score"])
    return [_public(r) for r in out[:limit]]


def document_passages(
    conn, question: str, document_id: str, member_id: str | None, *, limit: int = 16,
) -> list[dict]:
    """Passages of one named document, in file order: all of it when it is short, else the parts the question
    is about. Used when a question names the file ("<file>.xlsx explain this sheet", "summarise DOC-…")."""
    rows = _fetch(
        conn,
        f"""
        SELECT {_SELECT}
        {_FROM}
        WHERE {ACL_SQL} AND {DOC_SQL} AND c.document_id = %(doc)s AND NOT coalesce(c.is_parent, false)
        ORDER BY c.chunk_index
        """,
        {"member_id": member_id, "doc": document_id},
    )
    seen: set[str] = set()
    kept = []
    for r in rows:
        text = " ".join(str(r.get("text") or "").split())
        if not text or text in seen:
            continue
        seen.add(text)
        kept.append(r)
    if len(kept) > limit:
        kept = rank_passages(question, kept, limit=limit, per_doc=limit)
        kept.sort(key=lambda r: r.get("chunk_index") or 0)
    return [_public(r) for r in kept]


def _public(r: dict) -> dict[str, Any]:
    keep = (
        "chunk_id", "chunk_index", "document_id", "matter_id", "text", "page_number", "section_title", "version_id",
        "title", "document_type", "doc_date", "author_name", "matter_code", "client_name",
        "matter_title", "court", "practice_area", "score", "ce_score",
    )
    result = {k: r.get(k) for k in keep}
    # Engine v2 keeps chunk provenance in Candidate.metadata. Preserve it when
    # converting a hybrid result into the passage contract used by Ask.
    metadata = r.get("metadata") or {}
    for key in ("page_number", "section_title", "version_id"):
        if result[key] is None and isinstance(metadata, dict):
            result[key] = metadata.get(key)
    return result
