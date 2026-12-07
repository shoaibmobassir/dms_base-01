"""Unit tests for Cohere Embed v5 Pro client, cache key isolation, and firm-scoped routing."""

from __future__ import annotations

import json

import httpx

from app.cache.multi_tier import embedding_cache_get, embedding_cache_set
from app.embeddings.cohere import CohereV5Embedder
from app.embeddings.factory import get_embedding_spec, reset_embedder


def test_cohere_payload_and_input_type_cache_isolation():
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured.append(body)
        n = len(body["texts"])
        dim = body["output_dimension"]
        # Return distinct vectors per input_type so we can verify cache separation
        fill = 0.25 if body["input_type"] == "search_document" else 0.75
        return httpx.Response(200, json={"embeddings": {"float": [[fill] * dim for _ in range(n)]}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    embedder = CohereV5Embedder(
        endpoint="https://example.test/providers/cohere/v2/embed",
        api_key="test-key",
        dim=2048,
        batch_size=2,
        client=client,
    )

    doc_vecs = embedder.encode(["clause alpha", "clause beta", "clause gamma"], input_type="search_document")
    assert len(doc_vecs) == 3
    assert all(len(v) == 2048 and v[0] == 0.25 for v in doc_vecs)
    assert len(captured) == 2  # batch_size=2 -> 2 + 1
    assert captured[0] == {
        "texts": ["clause alpha", "clause beta"],
        "input_type": "search_document",
        "embedding_types": ["float"],
        "output_dimension": 2048,
    }

    # Same text with search_query must NOT hit the search_document cache entry
    q_vecs = embedder.encode(["clause alpha"], input_type="search_query")
    assert len(captured) == 3
    assert captured[2]["input_type"] == "search_query"
    assert q_vecs[0][0] == 0.75

    # Repeating the exact same query hits L1 cache (no extra HTTP call)
    q_vecs_again = embedder.encode(["clause alpha"], input_type="search_query")
    assert len(captured) == 3
    assert q_vecs_again[0][0] == 0.75


def test_cohere_retries_on_429_and_500():
    attempts = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] == 1:
            return httpx.Response(429, headers={"retry-after": "0"}, text="rate limited")
        if attempts["n"] == 2:
            return httpx.Response(503, text="unavailable")
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"embeddings": {"float": [[0.5] * body["output_dimension"]]}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    embedder = CohereV5Embedder(
        endpoint="https://example.test/providers/cohere/v2/embed",
        api_key="test-key",
        dim=2048,
        client=client,
    )
    vecs = embedder.encode(["retry-test-unique-text"], input_type="search_document")
    assert attempts["n"] == 3
    assert len(vecs[0]) == 2048


def test_cache_key_separates_minilm_and_cohere():
    embedding_cache_set("shared text", [0.1] * 384, model="minilm-l6-v2", dim=384, input_type="default")
    embedding_cache_set("shared text", [0.9] * 2048, model="cohere-v5-pro", dim=2048, input_type="search_query")

    v_mini = embedding_cache_get("shared text", model="minilm-l6-v2", dim=384, input_type="default")
    v_coh = embedding_cache_get("shared text", model="cohere-v5-pro", dim=2048, input_type="search_query")
    assert v_mini is not None and len(v_mini) == 384
    assert v_coh is not None and len(v_coh) == 2048


class _FakeCursor:
    def __init__(self, row):
        self._row = row

    def fetchone(self):
        return self._row


class _FakeConn:
    def __init__(self, setting_value):
        self._val = setting_value

    def execute(self, sql, params=None):
        return _FakeCursor({"value": self._val} if self._val is not None else None)


def test_get_embedding_spec_routes_by_firm_setting():
    reset_embedder()
    spec_default = get_embedding_spec(_FakeConn(None), firm_id="FIRM-00001")
    assert spec_default.model == "minilm"
    assert spec_default.column == "embedding"
    assert spec_default.cast == "vector"
    assert spec_default.dim == 384

    spec_cohere = get_embedding_spec(_FakeConn("cohere-v5-pro"), firm_id="FIRM-00002")
    assert spec_cohere.model == "cohere-v5-pro"
    assert spec_cohere.column == "embedding_cohere"
    assert spec_cohere.cast == "halfvec(2048)"
    assert spec_cohere.dim == 2048
    reset_embedder()
