"""Cohere Embed v5 Pro as a firm embedding profile on the Azure resource."""
from __future__ import annotations

import httpx
import pytest

from app.config import settings
from app.embeddings import azure_cohere, profiles
from tests.test_firm_embedding_profiles import FakeBge, bge_firm, fake_bge  # noqa: F401  (fixtures)


class _Reply:
    def __init__(self, status=200, vectors=None):
        self.status_code, self._vectors, self.text = status, vectors, "error"

    def json(self):
        return {"embeddings": {"float": self._vectors}}


@pytest.fixture
def embedder(monkeypatch):
    sent = []

    def post(self, url, json, headers):
        sent.append({"url": url, "body": json, "key": headers["api-key"]})
        return _Reply(vectors=[[0.1] * json["output_dimension"] for _ in json["texts"]])

    monkeypatch.setattr(httpx.Client, "post", post)
    found = azure_cohere.AzureCohereEmbedder(model="Cohere-embed-v5-pro", dim=2048,
                                             url="https://res.services.ai.azure.com/providers/cohere/v2/embed",
                                             api_key="k")
    return found, sent


def test_the_profile_uses_the_halfvec_column_and_its_own_levels():
    p = profiles.get_profile("cohere-v5-2048")
    assert (p.model, p.dim, p.provider, p.chunk_column, p.profile_column) == (
        "Cohere-embed-v5-pro", 2048, "azure_cohere", "embedding_cohere", "embedding_cohere")
    assert "embedding_cohere" in profiles.VECTOR_COLUMNS
    assert p.vector_min_score < p.vector_abstain_score < p.precedent_min_similarity


def test_stored_text_and_questions_are_embedded_as_different_input_types(embedder):
    found, sent = embedder
    assert len(found.encode(["a passage"])[0]) == 2048
    assert len(profiles.encode_query(found, ["a question"])[0]) == 2048
    assert [s["body"]["input_type"] for s in sent] == ["search_document", "search_query"]
    assert sent[0]["body"]["model"] == "Cohere-embed-v5-pro" and sent[0]["body"]["output_dimension"] == 2048
    assert sent[0]["key"] == "k"


def test_a_local_embedder_embeds_questions_the_usual_way():
    class Local:
        def encode(self, texts):
            return [[1.0] for _ in texts]

    assert profiles.encode_query(Local(), ["q"]) == [[1.0]]


def test_long_lists_are_sent_in_batches_of_96(embedder):
    found, sent = embedder
    assert len(found.encode([f"p{i}" for i in range(200)])) == 200
    assert [len(s["body"]["texts"]) for s in sent] == [96, 96, 8]


def test_a_refused_request_is_an_embedding_error(monkeypatch, embedder):
    found, _ = embedder
    monkeypatch.setattr(httpx.Client, "post", lambda self, url, json, headers: _Reply(status=400))
    with pytest.raises(azure_cohere.EmbeddingServiceError):
        found.encode(["x"])


def test_the_embed_route_is_on_the_azure_resource_unless_configured(monkeypatch):
    monkeypatch.setattr(settings, "azure_cohere_embed_url", "")
    monkeypatch.setattr("app.llm.azure_openai_client.azure_endpoint", lambda: "https://precentis-ai.openai.azure.com/")
    assert azure_cohere.embed_url() == "https://precentis-ai.services.ai.azure.com/providers/cohere/v2/embed"
    monkeypatch.setattr(settings, "azure_cohere_embed_url", "https://other.example/embed")
    assert azure_cohere.embed_url() == "https://other.example/embed"


def test_the_profile_gets_the_azure_cohere_embedder(monkeypatch):
    monkeypatch.setattr("app.llm.azure_openai_client.azure_api_key", lambda: "k")
    monkeypatch.setattr("app.llm.azure_openai_client.azure_endpoint", lambda: "https://precentis-ai.openai.azure.com")
    monkeypatch.setattr(settings, "azure_cohere_embed_url", "")
    profiles._embedders.pop("cohere-v5-2048", None)
    found = profiles.embedder_for(profiles.get_profile("cohere-v5-2048"))
    assert isinstance(found, azure_cohere.AzureCohereEmbedder) and found.dim == 2048
    profiles._embedders.pop("cohere-v5-2048", None)


def test_a_cohere_firm_writes_halfvec_vectors_and_searches_them(bge_firm, monkeypatch):  # noqa: F811
    """Upload embedding, semantic search, matter profiles and the resolver all work on the halfvec(2048) column."""
    from app.db.connection import connect
    from app.db.firm_context import use_firm
    from app.embeddings.pending import embed_pending_chunks
    from app.km.profiles import rebuild
    from app.km.resolver import _vector_scores
    from app.retrieval.semantic import semantic_search

    class Fake(FakeBge):
        dim = 2048

        def __init__(self):
            super().__init__()
            self.queries = 0

        def encode_query(self, texts):
            self.queries += 1
            return self.encode(texts)

    fake = Fake()
    monkeypatch.setitem(profiles._embedders, "cohere-v5-2048", fake)
    firm = bge_firm["firm"]
    with connect("system") as conn:
        conn.execute("UPDATE firms SET embedding_profile = 'cohere-v5-2048' WHERE firm_id = %s", (firm,))
        conn.commit()
    profiles.forget_firm_profiles()
    with use_firm(firm):
        assert embed_pending_chunks([bge_firm["doc"]]) == 3
        with connect() as conn:
            rows = semantic_search(conn, "notice of readiness tendered at the anchorage", None, limit=3)
        assert rows[0]["chunk_id"] == f"{bge_firm['doc']}-C01" and rows[0]["score"] > 0.99
        with connect() as conn:
            assert rebuild(conn, [bge_firm["matter"]]) == 1
            assert _vector_scores(conn, "Charter dispute shipping arbitration", {bge_firm["matter"]})[bge_firm["matter"]] > 0
    assert fake.queries == 2  # the two questions were embedded as questions
    with connect("system") as conn:
        row = conn.execute("SELECT count(*) FILTER (WHERE embedding_cohere IS NOT NULL) AS cohere, "
                           "count(*) FILTER (WHERE embedding IS NOT NULL OR embedding_1024 IS NOT NULL) AS other "
                           "FROM chunks WHERE document_id = %s", (bge_firm["doc"],)).fetchone()
    assert (row["cohere"], row["other"]) == (3, 0)
