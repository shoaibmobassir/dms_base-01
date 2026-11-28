"""Cohere Embed v5 Pro on the firm's own Azure AI resource (``/providers/cohere/v2/embed``).

The same resource and key as the answer model and the reranker, so text stays in the firm's tenancy and no new
secret is needed. Cohere embeds stored text and questions differently (``search_document`` and ``search_query``):
``encode`` is for stored text, ``encode_query`` for the question being searched.
"""
from __future__ import annotations

import logging
import time
from urllib.parse import urlparse

import httpx

from app.embeddings.remote import EmbeddingServiceError

log = logging.getLogger(__name__)

_BATCH = 96          # the service's limit per request
_MAX_CHARS = 24_000  # Cohere reads 128k tokens; a provider refuses an over-long input instead of cutting it
_RETRIES = 4


def embed_url() -> str | None:
    """AZURE_COHERE_EMBED_URL, else the embed route on the Azure OpenAI resource's AI Services host."""
    from app.config import settings
    from app.llm.azure_openai_client import azure_endpoint

    if settings.azure_cohere_embed_url.strip():
        return settings.azure_cohere_embed_url.strip()
    host = urlparse(azure_endpoint()).netloc
    return f"https://{host.split('.')[0]}.services.ai.azure.com/providers/cohere/v2/embed" if host else None


class AzureCohereEmbedder:
    def __init__(self, *, model: str, dim: int, url: str | None, api_key: str, timeout: float = 60.0) -> None:
        if not api_key or not url:
            raise EmbeddingServiceError(f"{model}: no Azure endpoint or key configured (AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY)")
        self.model = model
        self.dim = dim
        self._url = url
        self._headers = {"api-key": api_key, "Content-Type": "application/json"}
        self._client = httpx.Client(timeout=timeout)

    def _post(self, texts: list[str], input_type: str) -> list[list[float]]:
        body = {"model": self.model, "texts": texts, "input_type": input_type,
                "embedding_types": ["float"], "output_dimension": self.dim}
        delay = 1.0
        err = ""
        for attempt in range(_RETRIES):
            try:
                resp = self._client.post(self._url, json=body, headers=self._headers)
            except httpx.HTTPError as exc:
                err = type(exc).__name__
            else:
                if resp.status_code == 200:
                    found = resp.json().get("embeddings")
                    vectors = found.get("float") if isinstance(found, dict) else found
                    if not isinstance(vectors, list) or len(vectors) != len(texts):
                        raise EmbeddingServiceError(f"{self.model}: asked for {len(texts)} vectors, got another shape")
                    if any(len(v) != self.dim for v in vectors):
                        raise EmbeddingServiceError(f"{self.model}: vectors are not {self.dim} long")
                    return [[float(x) for x in v] for v in vectors]
                err = f"HTTP {resp.status_code}"
                if resp.status_code < 500 and resp.status_code != 429:
                    raise EmbeddingServiceError(f"{self.model}: {err}: {resp.text[:300]}")
            if attempt + 1 < _RETRIES:
                log.warning("Cohere embedding request failed (%s); retrying in %.0f s", err, delay)
                time.sleep(delay)
                delay *= 2
        raise EmbeddingServiceError(f"{self.model}: {err} after {_RETRIES} attempts")

    def _encode(self, texts: list[str], input_type: str) -> list[list[float]]:
        out: list[list[float]] = []
        for start in range(0, len(texts), _BATCH):
            batch = [(t or " ")[:_MAX_CHARS] for t in texts[start:start + _BATCH]]
            out.extend(self._post(batch, input_type))
        return out

    def encode(self, texts: list[str]) -> list[list[float]]:
        """Vectors for stored text: passages, matter profiles."""
        return self._encode(list(texts), "search_document")

    def encode_query(self, texts: list[str]) -> list[list[float]]:
        """Vectors for the question being searched."""
        return self._encode(list(texts), "search_query")
