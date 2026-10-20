"""Embedder factory — keeps MiniLM as the production default.

MiniLM 384-d is the only embedder; changing it needs a schema change and a re-embed.
"""

from __future__ import annotations

from app.embeddings.minilm import MiniLMEmbedder

EmbedderImpl = MiniLMEmbedder

_embedder: EmbedderImpl | None = None
_minilm: MiniLMEmbedder | None = None


def get_minilm() -> MiniLMEmbedder:
    """The one MiniLM instance in the process.

    ``chunks.embedding`` is MiniLM 384-d, so every query against it (retrieval, Ask the
    Firm passages, batch-review screening) must use this model. Sharing one instance also
    means the startup warm-up covers all of them; two copies cost a second ~7 s load on
    the first batch review.
    """
    global _minilm
    if _minilm is None:
        _minilm = MiniLMEmbedder()
    return _minilm


def get_embedder() -> EmbedderImpl:
    """Return the configured embedder (singleton)."""
    global _embedder
    if _embedder is not None:
        return _embedder
    _embedder = get_minilm()
    return _embedder


def reset_embedder() -> None:
    """Clear singleton (tests / provider switch)."""
    global _embedder
    _embedder = None
