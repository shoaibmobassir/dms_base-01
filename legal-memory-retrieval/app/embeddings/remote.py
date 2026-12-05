"""Embeddings from a hosted model behind an OpenAI-style ``/embeddings`` endpoint.

OpenRouter, NVIDIA's API catalogue and a self-hosted NIM all accept the same request, so which one serves a
profile is configuration only (EMBEDDING_API_BASE, EMBEDDING_API_KEY).
"""
from __future__ import annotations

import logging
import time

import httpx

log = logging.getLogger(__name__)

# Inputs per request, and the characters kept of one input. BGE-M3 reads 8,192 tokens; chunks are far shorter,
# but a whole-matter profile can be long, and a provider refuses an over-long input instead of cutting it.
_BATCH = 32
_MAX_CHARS = 24_000
_RETRIES = 4


class EmbeddingServiceError(RuntimeError):
    """The embedding service did not return vectors."""


class RemoteEmbedder:
    def __init__(self, *, model: str, dim: int, base_url: str, api_key: str, timeout: float = 60.0) -> None:
        if not api_key:
            raise EmbeddingServiceError(f"no API key configured for embedding model {model} (EMBEDDING_API_KEY)")
        self.model = model
        self.dim = dim
        self._url = base_url.rstrip("/") + "/embeddings"
        self._headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        self._client = httpx.Client(timeout=timeout)

    def _post(self, texts: list[str]) -> list[list[float]]:
        body = {"model": self.model, "input": texts, "encoding_format": "float"}
        delay = 1.0
        for attempt in range(_RETRIES):
            try:
                resp = self._client.post(self._url, json=body, headers=self._headers)
            except httpx.HTTPError as exc:
                err: str = f"{type(exc).__name__}"
            else:
                if resp.status_code == 200:
                    data = resp.json().get("data") or []
                    if len(data) != len(texts):
                        raise EmbeddingServiceError(f"{self.model}: asked for {len(texts)} vectors, got {len(data)}")
                    vectors = [row["embedding"] for row in sorted(data, key=lambda r: r.get("index", 0))]
                    if any(len(v) != self.dim for v in vectors):
                        raise EmbeddingServiceError(f"{self.model}: vectors are not {self.dim} long")
                    return vectors
                err = f"HTTP {resp.status_code}"
                if resp.status_code < 500 and resp.status_code != 429:
                    raise EmbeddingServiceError(f"{self.model}: {err}: {resp.text[:300]}")
            if attempt + 1 < _RETRIES:
                log.warning("embedding request failed (%s); retrying in %.0f s", err, delay)
                time.sleep(delay)
                delay *= 2
        raise EmbeddingServiceError(f"{self.model}: {err} after {_RETRIES} attempts")

    def encode(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        from app.cache.multi_tier import embedding_cache_get, embedding_cache_set

        out: list[list[float] | None] = [None] * len(texts)
        missing: list[int] = []
        for i, text in enumerate(texts):
            out[i] = embedding_cache_get(text, self.model)
            if out[i] is None:
                missing.append(i)
        for start in range(0, len(missing), _BATCH):
            idx = missing[start:start + _BATCH]
            # A provider refuses an empty input; a single space embeds to a harmless vector.
            vectors = self._post([(texts[i][:_MAX_CHARS] or " ") for i in idx])
            for i, vec in zip(idx, vectors):
                embedding_cache_set(texts[i], vec, self.model)
                out[i] = vec
        return [row or [] for row in out]
