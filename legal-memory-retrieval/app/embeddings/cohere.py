"""Cohere Embed v5 Pro client over Azure AI Foundry (/providers/cohere/v2/embed).

Uses httpx (already in app dependencies) with batching, exponential backoff on
429/5xx, and model+dim+input_type-scoped L1 caching.
"""

from __future__ import annotations

import os
import time

import httpx

from app.cache.multi_tier import embedding_cache_get, embedding_cache_set
from app.config import settings

MODEL_KEY = "cohere-v5-pro"
DEFAULT_DIM = 2048
DEFAULT_BATCH_SIZE = 96
MAX_RETRIES = 12


class CohereV5Embedder:
    model_key = MODEL_KEY

    def __init__(
        self,
        *,
        endpoint: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        dim: int | None = None,
        batch_size: int | None = None,
        timeout: float | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._endpoint = (
            endpoint or getattr(settings, "cohere_embed_url", "") or os.environ.get("COHERE_EMBED_URL", "")
        ).strip()
        self._api_key = (
            api_key
            or getattr(settings, "cohere_embed_api_key", "")
            or os.environ.get("COHERE_EMBED_API_KEY", "")
            or getattr(settings, "azure_openai_api_key", "")
            or os.environ.get("AZURE_OPENAI_API_KEY", "")
        ).strip()
        self._model = (
            model if model is not None else (getattr(settings, "cohere_embed_model", "") or os.environ.get("COHERE_EMBED_MODEL", ""))
        ).strip()
        self.dim = int(dim or getattr(settings, "cohere_embed_dim", 0) or os.environ.get("COHERE_EMBED_DIM", DEFAULT_DIM))
        self._batch_size = int(
            batch_size or getattr(settings, "cohere_embed_batch_size", 0) or os.environ.get("COHERE_EMBED_BATCH_SIZE", DEFAULT_BATCH_SIZE)
        )
        self._timeout = float(
            timeout or getattr(settings, "cohere_embed_timeout_seconds", 0) or os.environ.get("COHERE_EMBED_TIMEOUT_SECONDS", 60.0)
        )
        self._client = client

    def _http_client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self._timeout)
        return self._client

    def _request_batch(self, texts: list[str], input_type: str) -> list[list[float]]:
        if not self._endpoint:
            raise RuntimeError("COHERE_EMBED_URL is not configured")
        if not self._api_key:
            raise RuntimeError("COHERE_EMBED_API_KEY (or AZURE_OPENAI_API_KEY) is not configured")

        payload: dict[str, object] = {
            "texts": texts,
            "input_type": input_type,
            "embedding_types": ["float"],
            "output_dimension": self.dim,
        }
        if self._model:
            payload["model"] = self._model

        headers = {
            "Content-Type": "application/json",
            "api-key": self._api_key,
            "Authorization": f"Bearer {self._api_key}",
        }

        client = self._http_client()
        last_exc: Exception | None = None
        err_attempts = 0
        while err_attempts < MAX_RETRIES:
            try:
                resp = client.post(self._endpoint, json=payload, headers=headers)
                if resp.status_code == 429:
                    retry_after = resp.headers.get("retry-after")
                    wait = float(retry_after) if retry_after and retry_after.replace(".", "", 1).isdigit() else 60.0
                    time.sleep(min(max(wait, 1.0), 120.0))
                    continue
                if resp.status_code >= 500:
                    err_attempts += 1
                    time.sleep(min(2.0 ** err_attempts, 30.0))
                    last_exc = RuntimeError(f"Cohere embed HTTP {resp.status_code}: {resp.text[:200]}")
                    continue
                resp.raise_for_status()
                body = resp.json()
                embeddings = body.get("embeddings")
                if isinstance(embeddings, dict):
                    vectors = embeddings.get("float")
                else:
                    vectors = embeddings
                if not isinstance(vectors, list) or len(vectors) != len(texts):
                    raise RuntimeError(f"Unexpected Cohere embed response shape: got {type(vectors).__name__}")
                return [[float(x) for x in v] for v in vectors]
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                err_attempts += 1
                last_exc = exc
                time.sleep(min(2.0 ** err_attempts, 30.0))

        raise RuntimeError(f"Cohere embed failed after {MAX_RETRIES} attempts: {last_exc}") from last_exc

    def encode(self, texts: list[str], *, input_type: str = "search_document") -> list[list[float]]:
        if not texts:
            return []

        out: list[list[float] | None] = [None] * len(texts)
        missing_idx: list[int] = []
        missing_texts: list[str] = []

        for i, text in enumerate(texts):
            cached = embedding_cache_get(
                text,
                model=self.model_key,
                dim=self.dim,
                input_type=input_type,
            )
            if cached is not None:
                out[i] = cached
            else:
                missing_idx.append(i)
                missing_texts.append(text)

        for start in range(0, len(missing_texts), self._batch_size):
            batch_texts = missing_texts[start : start + self._batch_size]
            batch_indices = missing_idx[start : start + self._batch_size]
            vectors = self._request_batch(batch_texts, input_type=input_type)
            for idx, vec in zip(batch_indices, vectors):
                embedding_cache_set(
                    texts[idx],
                    vec,
                    model=self.model_key,
                    dim=self.dim,
                    input_type=input_type,
                )
                out[idx] = vec

        return [row or [] for row in out]
