"""Async parallel retrieval engine — the core of the retrieval plane.

This replaces the old engine.py which had vector retrieval downstream of lexical,
used ThreadPoolExecutor, and opened fresh DB connections per channel.

Architecture:
    Query
      ↓
    understand()
      ↓
    plan()           ← Retrieval Planner decides channels + config
      ↓
    ┌──────────────────────────────────────────────────────┐
    │ asyncio.gather(*channel_tasks)                       │
    │ BM25 │ Vector │ Metadata │ Matter │ Hierarchical │ Graph │ Similar  │
    └──────────────────────────────────────────────────────┘
      ↓
    ACL filter (already in SQL, but double-check here)
      ↓
    Deduplication
      ↓
    Graph expansion (conditional, post-fusion)
      ↓
    Weighted RRF fusion
      ↓
    Cross-encoder rerank (conditional)
      ↓
    Top-K results with provenance

Key design decisions:
  - Each channel gets its own connection from the async pool
  - Failures in one channel don't block others (return_exceptions=True)
  - Vector score filtering moved to post-fusion (no lexical dependency)
  - Every candidate carries full provenance through the pipeline
  - The Retrieval Planner controls which channels run
  - The old synchronous `retrieve()` is preserved as a thin wrapper
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

from app.db.pool import acquire, init_pool, pool_stats
from app.observability.tracing import span
from app.query.understand import ParsedQuery, query_class, understand
from app.retrieval.matter_llm import (
    MAX_SHORTLIST,
    disambiguate_matters,
    llm_resolve_enabled,
    party_spans,
)
from app.retrieval.matter_scope import (
    active_matter_scope,
    adjust_fusion_weights,
    apply_channel_plan,
    scope_filters,
    scope_stats,
    should_apply_matter_scope,
)
from app.retrieval.contracts import (
    Candidate,
    Provenance,
    RetrievalContext,
    RetrievalPlan,
)
from app.retrieval.fusion_policy import (
    active_policy,
    apply_ce_protection,
    channel_limit,
    merge_plan_weights,
    policy_to_dict,
)
from app.retrieval.planner import plan as plan_retrieval
from app.retrieval.reranker import rerank
from app.storage.postgres import (
    PgGraphStore,
    PgHierarchicalStore,
    PgMatterStore,
    PgMetadataStore,
    PgSearchStore,
    PgVectorStore,
)

logger = logging.getLogger(__name__)

# Safety bound: a channel that exceeds this is dropped and reported in
# latency["channel_timeouts"] instead of stalling the request.
CHANNEL_TIMEOUT_S = float(os.environ.get("RETRIEVAL_CHANNEL_TIMEOUT_S", "20"))

# ── Stores (singleton-ish, stateless so safe to share) ───────────────────────

_search_store = PgSearchStore()
_vector_store = PgVectorStore()
_metadata_store = PgMetadataStore()
_graph_store = PgGraphStore()
_matter_store = PgMatterStore()
_hierarchical_store = PgHierarchicalStore()

# ── Embedder (lazy init) ────────────────────────────────────────────────────


def _get_embedder():
    """The embedder of the firm the code acts for (its embedding profile); the vectors it makes are compared only
    with that profile's columns (``app.embeddings.profiles.column``)."""
    from app.embeddings.profiles import current_embedder

    return current_embedder()


def encode_query(embedder, texts):
    from app.embeddings.profiles import encode_query as encode

    return encode(embedder, texts)


# ═══════════════════════════════════════════════════════════════════════════════
# Channel functions — each runs independently, gets its own connection
# ═══════════════════════════════════════════════════════════════════════════════


async def _channel_bm25(ctx: RetrievalContext, limit: int) -> list[Candidate]:
    """BM25 full-text search channel."""
    # Prefer cleaned search_text so question boilerplate does not AND-kill FTS.
    query = ctx.query_search_text or ctx.query_raw
    filters = scope_filters(ctx.matter_ids, ctx.intent)
    async with acquire() as conn:
        rows = await _search_store.search(
            conn, query, ctx.member_id, limit=limit, filters=filters,
        )
        # Fallback to raw if cleaned query was over-stripped or empty.
        if not rows and query != ctx.query_raw:
            rows = await _search_store.search(
                conn, ctx.query_raw, ctx.member_id, limit=limit, filters=filters,
            )
    return [Candidate.from_db_row(r, "bm25") for r in rows]


async def _channel_vector(ctx: RetrievalContext, limit: int) -> list[Candidate]:
    """Vector ANN search channel."""
    from app.embeddings.profiles import current_profile

    min_score = current_profile().vector_min_score
    embedder = _get_embedder()
    qvec = encode_query(embedder, [ctx.query_raw])[0]
    filters = scope_filters(ctx.matter_ids, ctx.intent)
    async with acquire() as conn:
        rows = await _vector_store.search(
            conn, qvec.tolist() if hasattr(qvec, "tolist") else list(qvec),
            ctx.member_id, limit=limit, filters=filters,
        )
    # Apply minimum score threshold (but no lexical dependency anymore)
    candidates = []
    for r in rows:
        c = Candidate.from_db_row(r, "vector")
        if c.raw_score >= min_score:
            candidates.append(c)
    return candidates


async def _channel_metadata(ctx: RetrievalContext, limit: int) -> list[Candidate]:
    """Metadata exact/near-exact lookup channel."""
    exact_title = ctx.intent == "exact_lookup"
    async with acquire() as conn:
        rows = await _metadata_store.search(
            conn,
            ctx.query_search_text or ctx.query_raw,
            member_id=ctx.member_id,
            limit=limit if not exact_title else max(limit, 80),
            matter_ids=ctx.matter_ids or None,
            matter_codes=ctx.matter_codes or None,
            practice_area=ctx.practice_area,
            rank_query=ctx.query_raw,
            dedupe_matters=ctx.intent == "experience_search",
            exact_title_mode=exact_title and not (ctx.matter_ids or ctx.matter_codes),
        )
    return [Candidate.from_db_row(r, "metadata") for r in rows]


async def _channel_matter(ctx: RetrievalContext, limit: int) -> list[Candidate]:
    """Matter-level retrieval — find relevant matters, then their documents."""
    async with acquire() as conn:
        rows: list[dict] = []
        if ctx.practice_area:
            rows.extend(await _matter_store.search_by_practice(
                conn, ctx.practice_area, ctx.member_id, limit=limit,
            ))
        if ctx.client_name:
            rows.extend(await _matter_store.search_by_client(
                conn, ctx.client_name, ctx.member_id, limit=limit,
            ))
        if ctx.entities:
            rows.extend(await _matter_store.search_by_legal_issues(
                conn, ctx.entities, ctx.member_id, limit=limit,
            ))
        # Free-text fallback so matter channel contributes without NER.
        if not rows:
            needle = ctx.client_name or ctx.query_search_text or ctx.query_raw
            rows.extend(await _matter_store.search_by_text(
                conn, needle, ctx.member_id, limit=limit,
            ))
    # Prefer document title field when store returned doc_title
    candidates = []
    for r in rows:
        if not r.get("title") and r.get("doc_title"):
            r = {**r, "title": r["doc_title"]}
        candidates.append(Candidate.from_db_row(r, "matter"))
    return candidates


async def _channel_graph_seed(ctx: RetrievalContext, limit: int) -> list[Candidate]:
    """Graph seed retrieval — find docs connected to seed entities.

    This is Graph Operation A: runs in parallel with other channels.
    """
    seeds = ctx.matter_ids + ctx.matter_codes + ctx.member_ids
    if not seeds:
        return []
    async with acquire() as conn:
        rows = await _graph_store.seed(
            conn, seeds, ctx.member_id, limit=limit,
            rel_types=ctx.relationship_types or None,
        )
    return [Candidate.from_db_row(r, "graph_seed") for r in rows]


async def _channel_similar_matter(ctx: RetrievalContext, limit: int) -> list[Candidate]:
    """Similar matter retrieval — find structurally similar engagements.

    Uses vector similarity on the query to find matters with similar
    legal issues, practice area, and themes.
    """
    # For now, delegate to vector search with matter-level deduplication
    embedder = _get_embedder()
    qvec = encode_query(embedder, [ctx.query_raw])[0]
    filters = scope_filters(ctx.matter_ids, ctx.intent)
    async with acquire() as conn:
        rows = await _vector_store.search(
            conn, qvec.tolist() if hasattr(qvec, "tolist") else list(qvec),
            ctx.member_id, limit=limit, filters=filters,
        )
    # Deduplicate by matter_id, keeping highest scoring per matter
    seen_matters: dict[str, Candidate] = {}
    for r in rows:
        c = Candidate.from_db_row(r, "similar_matter")
        mid = c.matter_id
        if mid not in seen_matters or c.raw_score > seen_matters[mid].raw_score:
            seen_matters[mid] = c
    return list(seen_matters.values())


async def _channel_matter_scope(ctx: RetrievalContext, limit: int) -> list[Candidate]:
    """Document heads inside resolved matter IDs (hard/hier scope evidence)."""
    if not ctx.matter_ids:
        return []
    # One head per resolved matter is enough; BM25/vector expand within scope.
    fetch_limit = max(limit, 40)
    async with acquire() as conn:
        rows = await _matter_store.documents_in_matters(
            conn, ctx.matter_ids, ctx.member_id, limit=fetch_limit,
        )
    return [Candidate.from_db_row(r, "matter_scope") for r in rows]


def argument_scope_enabled(query_class_name: str, matter_ids: list[str]) -> bool:
    """True only for the argument metric label after hard scope resolved."""
    return query_class_name == "argument_support" and bool(matter_ids)


def title_match_enabled(query_class_name: str) -> bool:
    return query_class_name == "document_title"


async def _channel_argument_scope(ctx: RetrievalContext, limit: int) -> list[Candidate]:
    """Supporting-document heads for already resolved matters. ACL stays in SQL."""
    if not ctx.matter_ids:
        return []
    async with acquire() as conn:
        rows = await _matter_store.supporting_document_heads(
            conn, ctx.matter_ids, ctx.member_id, limit=limit,
        )
    return [Candidate.from_db_row(r, "argument_scope") for r in rows]


async def _channel_title_match(ctx: RetrievalContext, limit: int) -> list[Candidate]:
    """Exact document-title heads after boilerplate strip. ACL stays in SQL."""
    needle = ctx.query_search_text or ""
    async with acquire() as conn:
        rows = await _matter_store.document_title_heads(
            conn, needle, ctx.member_id, limit=limit,
        )
    return [Candidate.from_db_row(r, "title_match") for r in rows]


async def _channel_hierarchical(ctx: RetrievalContext, limit: int) -> list[Candidate]:
    """Matter → Document → Chunk cascade preferring version-scoped children."""
    query = ctx.query_search_text or ctx.query_raw
    async with acquire() as conn:
        rows = await _hierarchical_store.retrieve(
            conn,
            query,
            ctx.member_id,
            top_matters=min(15, max(limit // 4, 5)),
            top_docs=min(40, max(limit, 20)),
            top_chunks=limit,
            matter_ids=ctx.matter_ids or None,
        )
        if not rows and query != ctx.query_raw:
            rows = await _hierarchical_store.retrieve(
                conn,
                ctx.query_raw,
                ctx.member_id,
                top_matters=min(15, max(limit // 4, 5)),
                top_docs=min(40, max(limit, 20)),
                top_chunks=limit,
                matter_ids=ctx.matter_ids or None,
            )
    return [Candidate.from_db_row(r, "hierarchical") for r in rows]


# ── Channel registry ─────────────────────────────────────────────────────────

_CHANNEL_FNS = {
    "bm25": _channel_bm25,
    "vector": _channel_vector,
    "metadata": _channel_metadata,
    "matter": _channel_matter,
    "matter_scope": _channel_matter_scope,
    "argument_scope": _channel_argument_scope,
    "title_match": _channel_title_match,
    "graph_seed": _channel_graph_seed,
    "similar_matter": _channel_similar_matter,
    "hierarchical": _channel_hierarchical,
}


# ═══════════════════════════════════════════════════════════════════════════════
# Pipeline stages
# ═══════════════════════════════════════════════════════════════════════════════


def _build_context(parsed: ParsedQuery, member_id: str | None, k: int) -> RetrievalContext:
    """Convert ParsedQuery → RetrievalContext for channel consumption."""
    return RetrievalContext(
        query_raw=parsed.raw,
        query_search_text=parsed.search_text or parsed.raw,
        intent=parsed.intent,
        member_id=member_id,
        matter_ids=list(parsed.matter_ids),
        matter_codes=list(parsed.matter_codes),
        document_ids=list(parsed.document_ids),
        member_ids=list(parsed.member_ids),
        practice_area=parsed.practice_area,
        relationship_types=list(parsed.relationship_types),
        entities=[],  # Will be populated by NER in Phase 8
        k=k,
    )


def _deduplicate(candidates: list[Candidate]) -> list[Candidate]:
    """Deduplicate candidates, keeping the highest-scoring per dedup_key.

    Also merges provenance: if the same chunk was found by multiple channels,
    the provenance.channels_found_in list tracks all of them.
    """
    best: dict[str, Candidate] = {}
    all_channels: dict[str, list[str]] = {}
    all_scores: dict[str, dict[str, float]] = {}

    for c in candidates:
        key = c.dedup_key
        if key not in all_channels:
            all_channels[key] = []
            all_scores[key] = {}
        all_channels[key].append(c.channel)

        # Store per-channel scores
        score_attr = f"{c.channel}_score"
        all_scores[key][score_attr] = c.raw_score

        if key not in best or c.raw_score > best[key].raw_score:
            best[key] = c

    # Enrich provenance with multi-channel info
    for key, candidate in best.items():
        candidate.provenance.channels_found_in = list(set(all_channels.get(key, [])))
        scores = all_scores.get(key, {})
        candidate.provenance.bm25_score = scores.get("bm25_score")
        candidate.provenance.vector_score = scores.get("vector_score")
        candidate.provenance.metadata_score = scores.get("metadata_score")
        candidate.provenance.matter_score = scores.get("matter_score")
        candidate.provenance.graph_score = scores.get("graph_seed_score")
        candidate.provenance.similar_matter_score = scores.get("similar_matter_score")
        candidate.provenance.hierarchical_score = scores.get("hierarchical_score")

    return list(best.values())


# Dedupe keeps the highest raw_score channel as `c.channel`. These channels
# must still contribute their own RRF term when they found the chunk, or a
# typed lookup (argument supporting docs, exact title) is erased by a weaker
# BM25/vector win on the same chunk. Not a global weight change.
_PIN_CHANNELS = frozenset({"argument_scope", "title_match"})


def _fuse_candidates(
    candidates: list[Candidate],
    weights: dict[str, float],
    limit: int = 100,
) -> list[Candidate]:
    """Weighted Reciprocal Rank Fusion across channels.

    Preserves provenance — each candidate knows its fusion score.
    """
    from collections import defaultdict

    k = 60  # RRF constant
    # Group by channel first
    by_channel: dict[str, list[Candidate]] = defaultdict(list)
    for c in candidates:
        by_channel[c.channel].append(c)
        seen = {c.channel}
        for extra in c.provenance.channels_found_in or []:
            if extra in seen or extra not in _PIN_CHANNELS:
                continue
            seen.add(extra)
            by_channel[extra].append(c)

    # Sort each channel by raw_score descending
    for ch in by_channel:
        by_channel[ch].sort(key=lambda x: x.raw_score, reverse=True)

    # Compute RRF scores
    rrf_scores: dict[str, float] = defaultdict(float)
    candidate_map: dict[str, Candidate] = {}

    for channel, channel_candidates in by_channel.items():
        w = weights.get(channel, 1.0)
        for rank, c in enumerate(channel_candidates, start=1):
            key = c.dedup_key
            rrf_scores[key] += w / (k + rank)
            if key not in candidate_map:
                candidate_map[key] = c

    # Sort by fusion score
    ranked = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)
    result = []
    for key, score in ranked[:limit]:
        c = candidate_map[key]
        c.fusion_score = round(score, 6)
        result.append(c)

    return result


async def _graph_expand(
    candidates: list[Candidate],
    member_id: str | None,
    depth: int = 2,
    limit: int = 50,
    rel_types: list[str] | None = None,
    seed_matter_ids: list[str] | None = None,
) -> list[Candidate]:
    """Graph Operation B — expand from candidate matter IDs.

    Runs AFTER initial candidate pool. Discovers related matters/documents
    the initial retrieval missed. A named relationship walks only those
    edge types, and only from the matter ids the analyser extracted.
    """
    seed_ids = list(seed_matter_ids or []) or list(
        {c.matter_id for c in candidates if c.matter_id}
    )
    if not seed_ids:
        return []

    async with acquire() as conn:
        rows = await _graph_store.expand(
            conn, seed_ids, depth=depth,
            member_id=member_id, limit=limit,
            rel_types=rel_types,
        )

    expanded = []
    for r in rows:
        c = Candidate.from_db_row(r, "graph_expansion")
        c.provenance.graph_path = ["candidate_matter", "expansion", "document"]
        c.provenance.expansion_depth = depth
        expanded.append(c)
    return expanded


async def _rerank_candidates(
    query: str, candidates: list[Candidate], plan: RetrievalPlan,
) -> list[Candidate]:
    """Rerank using cross-encoder, preserving provenance."""
    if not plan.rerank or len(candidates) <= 1:
        return candidates

    # Convert Candidates → dicts for the existing reranker
    hit_dicts = [c.to_dict() for c in candidates[:plan.rerank_candidates]]
    reranked_dicts = rerank(query, hit_dicts)

    # Rebuild Candidates with rerank scores
    result = []
    for rd in reranked_dicts:
        # Find the original Candidate
        for c in candidates:
            if c.dedup_key == (rd.get("chunk_id") or rd.get("document_id")):
                c.rerank_score = float(rd.get("rerank_score", 0.0))
                c.provenance.ce_score = float(rd.get("ce_score", 0.0))
                result.append(c)
                break

    return result


# ═══════════════════════════════════════════════════════════════════════════════
# Main entry points
# ═══════════════════════════════════════════════════════════════════════════════


async def retrieve_async(
    query: str,
    member_id: str | None = None,
    k: int = 20,
) -> tuple[list[Candidate], dict[str, Any]]:
    """Async parallel retrieval — the primary entry point.

    Returns (candidates, latency_dict).
    """
    latency: dict[str, Any] = {}
    timers: dict[str, float] = {}

    if not pool_stats().get("initialized"):
        await init_pool()

    # ── Step 1: Query understanding ──────────────────────────────────────
    t0 = time.perf_counter()
    parsed = understand(query)
    latency["understand"] = round((time.perf_counter() - t0) * 1000, 1)
    latency["intent"] = parsed.intent
    latency["query_class"] = query_class(parsed)

    if parsed.intent == "empty" or not parsed.raw:
        return [], latency

    # ── Step 2: Retrieval planning ───────────────────────────────────────
    t1 = time.perf_counter()
    retrieval_plan = plan_retrieval(parsed)
    latency["plan"] = round((time.perf_counter() - t1) * 1000, 1)

    ctx = _build_context(parsed, member_id, k)
    policy = active_policy()
    latency["fusion_policy"] = policy.name
    scope_mode = active_matter_scope()
    latency["matter_scope_mode"] = scope_mode

    # ── Step 2b: Matter scope resolution (hard/hier) ─────────────────────
    if should_apply_matter_scope(parsed.intent, scope_mode):
        t_scope = time.perf_counter()
        needle = ctx.client_name or ctx.query_search_text or ctx.query_raw
        async with acquire() as conn:
            matters = await _matter_store.resolve_matters(
                conn, needle, ctx.member_id, limit=20,
            )
            corpus_docs = None
            try:
                async with conn.cursor() as cur:
                    await cur.execute("SELECT COUNT(*) FROM documents")
                    row = await cur.fetchone()
                    corpus_docs = int(row[0]) if row else None
            except Exception:
                corpus_docs = None
        if not matters and parsed.intent == "matter_research" and latency.get("query_class") != "document_title":
            needle = ctx.client_name or ctx.query_search_text or ctx.query_raw
            spans = party_spans(needle)
            if len(spans) >= 2:
                async with acquire() as conn:
                    shortlist = await _matter_store.shortlist_by_party_spans(
                        conn, spans, ctx.member_id, limit=MAX_SHORTLIST + 1,
                    )
                latency["party_span_count"] = len(shortlist)
                chosen: list[dict] = []
                if len(shortlist) > MAX_SHORTLIST:
                    latency["matter_resolution"] = "party_span_wide"
                    shortlist = []
                if len(shortlist) == 1:
                    chosen = shortlist
                    latency["matter_resolution"] = "party_span"
                elif len(shortlist) > 1 and llm_resolve_enabled():
                    t_llm = time.perf_counter()
                    picked_id, status = await disambiguate_matters(needle, shortlist)
                    latency["llm_resolution_ms"] = round((time.perf_counter() - t_llm) * 1000, 1)
                    latency["matter_resolution"] = f"llm_{status}"
                    if picked_id:
                        chosen = [
                            row for row in shortlist
                            if str(row.get("matter_id") or "").upper() == picked_id
                        ]
                elif len(shortlist) > 1:
                    latency["matter_resolution"] = "party_span_ambiguous"
                if chosen:
                    matters = chosen
        if matters:
            ctx.matter_ids = [str(m["matter_id"]) for m in matters]
            latency["matter_scope"] = scope_stats(matters, corpus_documents=corpus_docs)
        else:
            latency["matter_scope"] = {
                "matter_count": 0,
                "document_universe": 0,
                "fallback": "unscoped",
            }
        latency["matter_scope_ms"] = round((time.perf_counter() - t_scope) * 1000, 1)

    latency["scoped"] = "scoped" if ctx.matter_ids else "unscoped"
    # Adopted: resolved matter-research is already scoped, so CE is optional.
    # SCOPED_MATTER_RERANK=on keeps the cross-encoder for a typed ablation.
    scoped_rerank = os.environ.get("SCOPED_MATTER_RERANK", "skip").strip().lower()
    if scoped_rerank != "on" and parsed.intent == "matter_research" and ctx.matter_ids:
        retrieval_plan.rerank = False
        latency["scoped_rerank"] = "skip"
    if latency.get("query_class") == "document_title":
        retrieval_plan.rerank = False
    planned_channels = list(retrieval_plan.channels)
    if parsed.skip_vector:
        planned_channels = [c for c in planned_channels if c != "vector"]
    if parsed.skip_rerank:
        retrieval_plan.rerank = False
    if not policy.include_hierarchical_channel:
        planned_channels = [c for c in planned_channels if c != "hierarchical"]
    planned_channels = apply_channel_plan(planned_channels, parsed.intent, scope_mode)
    if argument_scope_enabled(str(latency.get("query_class") or ""), ctx.matter_ids):
        if "argument_scope" not in planned_channels:
            planned_channels.append("argument_scope")
    if title_match_enabled(str(latency.get("query_class") or "")):
        if "title_match" not in planned_channels:
            planned_channels.append("title_match")
    latency["channels_planned"] = planned_channels

    # ── Step 3: Parallel channel execution ───────────────────────────────
    t_parallel = time.perf_counter()

    async def _timed_channel(name: str) -> tuple[str, list[Candidate], float]:
        t = time.perf_counter()
        fn = _CHANNEL_FNS.get(name)
        if fn is None:
            return name, [], 0.0
        limit = channel_limit(name, default=50, policy=policy)
        try:
            with span(f"retrieval.{name}", {"intent": parsed.intent}):
                results = await asyncio.wait_for(fn(ctx, limit=limit), CHANNEL_TIMEOUT_S)
        except TimeoutError:
            logger.warning("Channel %s timed out after %.1fs", name, CHANNEL_TIMEOUT_S)
            latency.setdefault("channel_timeouts", []).append(name)
            results = []
        except Exception as exc:
            logger.warning("Channel %s failed: %s", name, exc, exc_info=True)
            results = []
        elapsed = round((time.perf_counter() - t) * 1000, 1)
        return name, results, elapsed

    channel_tasks = [_timed_channel(ch) for ch in planned_channels]
    channel_results = await asyncio.gather(*channel_tasks)

    all_candidates: list[Candidate] = []
    for name, candidates, elapsed in channel_results:
        # matter_scope holds the resolve stats dict; do not overwrite it with a timer.
        if isinstance(latency.get(name), dict):
            latency[f"{name}_channel_ms"] = elapsed
        else:
            latency[name] = elapsed
        latency[f"{name}_count"] = len(candidates)
        all_candidates.extend(candidates)

    latency["parallel_wall_ms"] = round((time.perf_counter() - t_parallel) * 1000, 1)
    latency["total_raw_candidates"] = len(all_candidates)

    # ── Step 4: Deduplication ────────────────────────────────────────────
    t_dedup = time.perf_counter()
    deduped = _deduplicate(all_candidates)
    latency["dedup"] = round((time.perf_counter() - t_dedup) * 1000, 1)
    latency["unique_candidates"] = len(deduped)

    # ── Step 5: Graph expansion (conditional, post-dedup) ────────────────
    if retrieval_plan.graph_expansion and deduped:
        t_expand = time.perf_counter()
        with span("retrieval.graph_expansion", {"depth": retrieval_plan.graph_expansion_depth}):
            expanded = await _graph_expand(
                deduped, member_id,
                depth=1 if parsed.relationship_types else retrieval_plan.graph_expansion_depth,
                rel_types=parsed.relationship_types or None,
                seed_matter_ids=parsed.matter_ids if parsed.relationship_types else None,
            )
        if expanded:
            deduped.extend(expanded)
            deduped = _deduplicate(deduped)
        latency["graph_expansion"] = round((time.perf_counter() - t_expand) * 1000, 1)
        latency["graph_expansion_added"] = len(expanded)

    # ── Step 6: Weighted RRF Fusion ──────────────────────────────────────
    t_fusion = time.perf_counter()
    fusion_limit = retrieval_plan.rerank_candidates if retrieval_plan.rerank else retrieval_plan.final_k
    fusion_limit = max(fusion_limit, retrieval_plan.final_k, k)
    fusion_weights = merge_plan_weights(
        retrieval_plan.weights, policy, intent=parsed.intent,
    )
    fusion_weights = adjust_fusion_weights(fusion_weights, parsed.intent, scope_mode)
    if "argument_scope" in planned_channels:
        # Typed to this path. Do not write this into _REPAIR_WEIGHTS.
        fusion_weights["argument_scope"] = 2.5
    if "title_match" in planned_channels:
        fusion_weights["title_match"] = 2.5
    latency["fusion_weights"] = fusion_weights
    with span("retrieval.fusion"):
        fused = _fuse_candidates(
            deduped,
            weights=fusion_weights,
            limit=fusion_limit,
        )
    latency["fusion"] = round((time.perf_counter() - t_fusion) * 1000, 1)
    latency["fusion_candidates"] = len(fused)

    # ── Step 7: Reranking (conditional) ──────────────────────────────────
    if retrieval_plan.rerank and fused:
        t_rerank = time.perf_counter()
        with span("retrieval.rerank", {"candidates": len(fused)}):
            fused = await _rerank_candidates(query, fused, retrieval_plan)
            fused = apply_ce_protection(fused, policy)
        latency["rerank"] = round((time.perf_counter() - t_rerank) * 1000, 1)
        latency["rerank_candidates"] = len(fused)
        latency["ce_protection"] = policy.ce_protection

    result = fused[:k]
    latency["final_count"] = len(result)
    latency["policy"] = policy_to_dict(policy)
    return result, latency


def retrieve(
    conn,
    query: str,
    member_id: str | None = None,
    k: int | None = None,
    channels: list[str] | None = None,
) -> tuple[list[dict], dict[str, float]]:
    """Synchronous backward-compatible wrapper.

    Existing callers (answer_question, retrieval router) use this.
    It runs the async engine in the current event loop or creates one.

    The conn parameter is accepted but IGNORED — the async engine
    uses the pool. This preserves the call signature while channels
    are migrated.
    """
    from app.api.acl import acl_epoch
    from app.cache.multi_tier import CacheTier, cache_get, cache_set
    from app.config import settings
    from app.query.understand import understand
    from app.retrieval.fusion_policy import active_policy
    from app.retrieval.matter_scope import active_matter_scope

    final_k = k or settings.retrieve_k
    parsed = understand(query)
    scope = "|".join(
        [
            member_id or "",
            f"k={final_k}",
            active_policy().name,
            active_matter_scope(),
            parsed.intent,
            query_class(parsed),
            ",".join(parsed.relationship_types) or "-",
            f"sv={int(parsed.skip_vector)}",
            f"sr={int(parsed.skip_rerank)}",
            os.environ.get("SCOPED_MATTER_RERANK", "skip").strip().lower() or "skip",
            "llm=on" if llm_resolve_enabled() else "llm=off",
            f"acl={acl_epoch()}",  # a screen or revoked grant must not be served from cache
        ]
    )
    cached = cache_get(CacheTier.RETRIEVAL, (query or "").strip().lower(), scope)
    if isinstance(cached, dict) and isinstance(cached.get("hits"), list):
        latency = dict(cached.get("latency") or {})
        latency["cache"] = "hit"
        return cached["hits"][:final_k], latency

    # Run on a long-lived loop worker: the async pool is bound to its loop, so a
    # per-call asyncio.run() loop would strand pooled connections.
    from app.db.loop import run_sync

    candidates, latency = run_sync(retrieve_async(query, member_id, final_k))

    # Convert Candidates → dicts for backward compat with API / answers
    hits = []
    for c in candidates:
        d = c.to_dict()
        d["fused_score"] = c.fusion_score
        d["score"] = c.rerank_score or c.fusion_score or c.raw_score
        if c.provenance and c.provenance.ce_score is not None:
            d["ce_score"] = c.provenance.ce_score
        hits.append(d)

    cache_set(
        CacheTier.RETRIEVAL,
        (query or "").strip().lower(),
        scope,
        value={"hits": hits, "latency": latency},
    )
    return hits, latency
