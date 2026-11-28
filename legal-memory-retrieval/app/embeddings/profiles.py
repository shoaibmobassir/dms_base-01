"""Which embedding model each firm uses, and where that model's vectors are stored.

A firm's profile (``firms.embedding_profile``) decides both the model that embeds its text and the vector columns
its rows use. Every place that embeds or compares vectors asks this module for the two together, so a question is
always compared with vectors made by the same model:

    profile = current_profile()                 # the firm the code is acting for
    vec = embedder_for(profile).encode([q])[0]
    sql = f"... ORDER BY c.{profile.chunk_column} <=> %(v)s::vector"

Code acting for no firm (scripts, evals) uses DEFAULT_EMBEDDING_PROFILE.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmbeddingProfile:
    key: str
    model: str
    dim: int
    provider: str          # "local": in this process; "remote": an /embeddings API; "azure_cohere": Cohere on Azure
    chunk_column: str      # chunks.<column>
    profile_column: str    # matter_profiles.<column>
    # Cosine levels depend on the model: each model spreads related and unrelated text differently.
    vector_min_score: float        # below this a vector hit is dropped
    vector_abstain_score: float    # with no keyword hit, the best vector hit must reach this
    precedent_min_similarity: float  # a passage below this is "about something else" (precedents tool)


# Cohere's cosine levels, measured on 28 Nov 2026 against Vinvere's 161,443 production passages: the best hit for
# 10 questions in the firm's own areas scored 0.31-0.57 (median 0.48), for 8 unrelated questions 0.07-0.29.
# Hits under 0.25 are dropped; without a keyword hit the best vector hit must reach 0.32.
COHERE_MIN, COHERE_ABSTAIN, COHERE_PRECEDENT = 0.25, 0.32, 0.45

PROFILES: dict[str, EmbeddingProfile] = {
    "minilm-384": EmbeddingProfile(
        key="minilm-384", model="sentence-transformers/all-MiniLM-L6-v2", dim=384, provider="local",
        chunk_column="embedding", profile_column="embedding",
        vector_min_score=0.42, vector_abstain_score=0.50, precedent_min_similarity=0.6,
    ),
    "bge-m3-1024": EmbeddingProfile(
        key="bge-m3-1024", model="baai/bge-m3", dim=1024, provider="remote",
        chunk_column="embedding_1024", profile_column="embedding_1024",
        # Provisional (BGE-M3 scores unrelated legal text higher than MiniLM does); calibrated in plan 39.
        vector_min_score=0.45, vector_abstain_score=0.55, precedent_min_similarity=0.65,
    ),
    # Stored as halfvec(2048) (pgvector >= 0.7). A query vector compared with ::vector is cast to halfvec by
    # pgvector, so the same SQL serves this column and the partial HNSW index on it.
    "cohere-v5-2048": EmbeddingProfile(
        key="cohere-v5-2048", model="Cohere-embed-v5-pro", dim=2048, provider="azure_cohere",
        chunk_column="embedding_cohere", profile_column="embedding_cohere",
        vector_min_score=COHERE_MIN, vector_abstain_score=COHERE_ABSTAIN, precedent_min_similarity=COHERE_PRECEDENT,
    ),
}

# Only these names are ever put into SQL text.
VECTOR_COLUMNS = frozenset({p.chunk_column for p in PROFILES.values()} | {p.profile_column for p in PROFILES.values()})


class UnknownProfile(ValueError):
    pass


def get_profile(key: str) -> EmbeddingProfile:
    try:
        return PROFILES[key]
    except KeyError:
        raise UnknownProfile(f"unknown embedding profile {key!r}; known: {', '.join(sorted(PROFILES))}") from None


def default_profile() -> EmbeddingProfile:
    from app.config import settings

    return get_profile(settings.default_embedding_profile)


# ── Which profile a firm uses ────────────────────────────────────────────────

# A firm's profile changes only when an operator re-indexes it, so a short cache saves a lookup per question.
_TTL = 30.0
_cache: dict[str, tuple[float, dict]] = {}
_cache_lock = threading.Lock()


def _firm_settings(firm_id: str) -> dict:
    """The firm's embedding_profile and pdf_parser (cached for _TTL seconds)."""
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(firm_id)
        if hit and now - hit[0] < _TTL:
            return hit[1]
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    # Read as the firm itself: the request login sees its own firm's row (and only that one).
    with use_firm(firm_id), connect() as conn:
        row = conn.execute("SELECT embedding_profile, pdf_parser FROM firms WHERE firm_id = %s", (firm_id,)).fetchone()
    found = dict(row) if row else {}
    with _cache_lock:
        _cache[firm_id] = (now, found)
    return found


def profile_for_firm(firm_id: str | None) -> EmbeddingProfile:
    if not firm_id:
        return default_profile()
    key = _firm_settings(firm_id).get("embedding_profile")
    return get_profile(key) if key else default_profile()


def pdf_parser_for_firm(firm_id: str | None) -> str:
    """'nvidia' or 'text': the firm's own choice, else the deployment's PDF_PARSER."""
    from app.config import settings

    chosen = _firm_settings(firm_id).get("pdf_parser") if firm_id else None
    return chosen or settings.pdf_parser


def current_pdf_parser() -> str:
    from app.db.firm_context import get_firm

    return pdf_parser_for_firm(get_firm())


def current_profile() -> EmbeddingProfile:
    """The profile of the firm the running code acts for."""
    from app.db.firm_context import get_firm

    return profile_for_firm(get_firm())


def forget_firm_profiles() -> None:
    """Drop cached profiles (after a firm is switched to another model, and in tests)."""
    with _cache_lock:
        _cache.clear()


# ── Embedders ────────────────────────────────────────────────────────────────

_embedders: dict[str, object] = {}
_embedders_lock = threading.Lock()


def embedder_for(profile: EmbeddingProfile):
    """One shared embedder per profile, with ``encode(texts) -> list[list[float]]``."""
    with _embedders_lock:
        found = _embedders.get(profile.key)
        if found is not None:
            return found
        if profile.provider == "local":
            from app.embeddings.factory import get_minilm

            found = get_minilm()
        elif profile.provider == "azure_cohere":
            from app.config import settings
            from app.embeddings.azure_cohere import AzureCohereEmbedder, embed_url
            from app.llm.azure_openai_client import azure_api_key

            found = AzureCohereEmbedder(model=profile.model, dim=profile.dim, url=embed_url(), api_key=azure_api_key(),
                                        timeout=settings.embedding_api_timeout)
        else:
            from app.config import settings
            from app.embeddings.remote import RemoteEmbedder

            found = RemoteEmbedder(
                model=settings.embedding_api_model or profile.model, dim=profile.dim,
                base_url=settings.embedding_api_base, api_key=settings.embedding_api_key,
                timeout=settings.embedding_api_timeout,
            )
        _embedders[profile.key] = found
        return found


def encode_query(embedder, texts: list[str]) -> list[list[float]]:
    """Vectors for questions. Cohere embeds a question differently from stored text; other models do not."""
    method = getattr(embedder, "encode_query", None)
    return method(texts) if callable(method) else embedder.encode(texts)


def current_embedder():
    return embedder_for(current_profile())


def column(alias: str | None = None, *, profile: EmbeddingProfile | None = None, matter_profile: bool = False) -> str:
    """The vector column for the current firm, e.g. ``c.embedding_1024``; safe to put in SQL text."""
    profile = profile or current_profile()
    name = profile.profile_column if matter_profile else profile.chunk_column
    if name not in VECTOR_COLUMNS:  # never reached: the names come from PROFILES
        raise ValueError(name)
    return f"{alias}.{name}" if alias else name
