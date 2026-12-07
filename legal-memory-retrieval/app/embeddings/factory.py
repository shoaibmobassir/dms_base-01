"""Embedder factory — keeps MiniLM as the production default and routes opted-in firms to Cohere v5 Pro.

MiniLM 384-d (``embedding vector(384)``) remains the default for all firms.
Firms with ``firm_settings['embedding.model'] = 'cohere-v5-pro'`` use
``embedding_cohere halfvec(2048)`` via ``CohereV5Embedder``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Union

from app.embeddings.cohere import CohereV5Embedder
from app.embeddings.minilm import MiniLMEmbedder

EmbedderImpl = Union[MiniLMEmbedder, CohereV5Embedder]

_embedder: EmbedderImpl | None = None
_minilm: MiniLMEmbedder | None = None
_cohere: CohereV5Embedder | None = None

COHERE_MODEL_KEY = "cohere-v5-pro"


@dataclass(frozen=True)
class EmbeddingSpec:
    """Active embedding model, column name, and SQL cast for a firm."""

    model: str
    embedder: EmbedderImpl
    column: str
    cast: str
    dim: int

    def encode_query(self, text: str) -> list[float]:
        return self.embedder.encode([text], input_type="search_query")[0]

    def encode_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return self.embedder.encode(texts, input_type="search_document")

    def sql_vector(self, vec: list[float]) -> str:
        return json.dumps([float(x) for x in vec])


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


def get_cohere() -> CohereV5Embedder:
    """Return the singleton Cohere Embed v5 Pro client."""
    global _cohere
    if _cohere is None:
        _cohere = CohereV5Embedder()
    return _cohere


def get_embedder() -> MiniLMEmbedder:
    """Return the default embedder (MiniLM singleton)."""
    global _embedder
    if _embedder is not None and isinstance(_embedder, MiniLMEmbedder):
        return _embedder
    _embedder = get_minilm()
    return _embedder


def _firm_embedding_model(conn: Any | None, firm_id: str | None) -> str:
    if conn is None:
        return "minilm"
    try:
        if firm_id:
            row = conn.execute(
                "SELECT value FROM firm_settings WHERE firm_id = %s AND key = 'embedding.model'",
                (firm_id,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT value FROM firm_settings "
                "WHERE firm_id = nullif(current_setting('app.firm_id', true), '') "
                "AND key = 'embedding.model'"
            ).fetchone()
        if row is None:
            return "minilm"
        val = row["value"] if isinstance(row, dict) else row[0]
        return str(val) if val else "minilm"
    except Exception:
        return "minilm"


def get_embedding_spec(conn: Any | None = None, firm_id: str | None = None) -> EmbeddingSpec:
    """Return (model, embedder, column, cast, dim) for the firm on ``conn``."""
    model = _firm_embedding_model(conn, firm_id)
    if model == COHERE_MODEL_KEY:
        embedder = get_cohere()
        return EmbeddingSpec(
            model=COHERE_MODEL_KEY,
            embedder=embedder,
            column="embedding_cohere",
            cast=f"halfvec({embedder.dim})",
            dim=embedder.dim,
        )
    embedder = get_minilm()
    return EmbeddingSpec(
        model="minilm",
        embedder=embedder,
        column="embedding",
        cast="vector",
        dim=embedder.dim,
    )


def get_embedder_for(firm_id: str | None = None, conn: Any | None = None) -> EmbedderImpl:
    """Return the embedder configured for ``firm_id`` (defaults to MiniLM)."""
    return get_embedding_spec(conn, firm_id=firm_id).embedder


def reset_embedder() -> None:
    """Clear singletons (tests / provider switch)."""
    global _embedder, _cohere
    _embedder = None
    _cohere = None
