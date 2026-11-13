"""Each firm embeds and searches with its own model (firms.embedding_profile).

The 1024 model is replaced by a deterministic fake, so nothing here calls a hosted service.
"""
from __future__ import annotations

import hashlib
import json
import math
import uuid

import httpx
import pytest

from app import firms
from app.config import settings
from app.db.connection import connect
from app.db.firm_context import use_firm
from app.embeddings import profiles

BGE = "bge-m3-1024"


class FakeBge:
    """1024-long unit vectors from the words of the text: equal texts give equal vectors."""
    dim = 1024
    model = "fake-bge"

    def __init__(self) -> None:
        self.calls = 0

    def encode(self, texts):
        self.calls += 1
        out = []
        for t in texts:
            v = [0.0] * self.dim
            for w in t.lower().split():
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1.0
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out


@pytest.fixture
def fake_bge(monkeypatch):
    fake = FakeBge()
    monkeypatch.setitem(profiles._embedders, BGE, fake)
    profiles.forget_firm_profiles()
    yield fake
    profiles.forget_firm_profiles()


@pytest.fixture
def bge_firm(seeded, fake_bge, monkeypatch):
    """A firm on BGE-M3 with one matter and one document of three chunks (kept between runs, found by slug)."""
    if not settings.app_database_url:
        pytest.skip("needs APP_DATABASE_URL (row-level security)")
    monkeypatch.setattr(settings, "default_embedding_profile", BGE)
    slug = "embed-profile-test"
    with connect("system") as conn:
        row = conn.execute("SELECT firm_id FROM firms WHERE slug = %s", (slug,)).fetchone()
        if row:
            firm_id = row["firm_id"]
            conn.execute("UPDATE firms SET status = 'active', embedding_profile = %s WHERE firm_id = %s", (BGE, firm_id))
            conn.commit()
        else:
            firm_id = firms.create_firm(conn, name="Embed Profile Test LLP", slug=slug, admin_name="Embed Admin",
                                        admin_email="admin@embed-profile-test.example").firm_id
    tag = uuid.uuid4().hex[:8].upper()
    ids = {"firm": firm_id, "client": f"CLI-EMB-{tag}", "matter": f"MTR-EMB-{tag}", "doc": f"DOC-EMB-{tag}"}
    texts = ["the charterer shall pay demurrage at the agreed daily rate",
             "notice of readiness tendered at the anchorage",
             "governing law is English law with London arbitration"]
    with use_firm(firm_id), connect("system", fallback_firm=firm_id) as conn:
        conn.execute("INSERT INTO clients (client_id, name, industry, firm_id) VALUES (%s, %s, 'Shipping', %s)",
                     (ids["client"], f"Embed Shipping {tag}", firm_id))
        conn.execute("""INSERT INTO matters (matter_id, matter_code, title, client_id, practice_area, matter_type, status, opened_date, firm_id)
                        VALUES (%s, %s, 'Charter dispute', %s, 'Shipping', 'Arbitration', 'open', current_date, %s)""",
                     (ids["matter"], f"EMB/{tag}", ids["client"], firm_id))
        conn.execute("INSERT INTO permissions (matter_id, restricted, firm_id) VALUES (%s, false, %s) "
                     "ON CONFLICT (matter_id) DO UPDATE SET restricted = false", (ids["matter"], firm_id))
        conn.execute("""INSERT INTO documents (document_id, matter_id, client_id, title, document_type, body, firm_id)
                        VALUES (%s, %s, %s, 'Charterparty', 'Agreement', %s, %s)""",
                     (ids["doc"], ids["matter"], ids["client"], "\n".join(texts), firm_id))
        for i, text in enumerate(texts):
            conn.execute("""INSERT INTO chunks (chunk_id, document_id, matter_id, chunk_index, text, tsv, firm_id)
                            VALUES (%s, %s, %s, %s, %s, to_tsvector('english', %s), %s)""",
                         (f"{ids['doc']}-C{i:02d}", ids["doc"], ids["matter"], i, text, text, firm_id))
        conn.commit()
    yield ids
    with use_firm(firm_id), connect("system", fallback_firm=firm_id) as conn:
        conn.execute("DELETE FROM chunks WHERE document_id = %s", (ids["doc"],))
        conn.execute("DELETE FROM documents WHERE document_id = %s", (ids["doc"],))
        conn.execute("DELETE FROM matter_profiles WHERE matter_id = %s", (ids["matter"],))
        conn.execute("DELETE FROM permissions WHERE matter_id = %s", (ids["matter"],))
        conn.execute("DELETE FROM matters WHERE matter_id = %s", (ids["matter"],))
        conn.execute("DELETE FROM clients WHERE client_id = %s", (ids["client"],))
        conn.execute("UPDATE firms SET status = 'suspended' WHERE firm_id = %s", (firm_id,))
        conn.commit()


def _vectors(doc_id: str) -> list[dict]:
    with connect("system") as conn:
        return conn.execute("SELECT embedding IS NOT NULL AS has384, embedding_1024 IS NOT NULL AS has1024 "
                            "FROM chunks WHERE document_id = %s ORDER BY chunk_index", (doc_id,)).fetchall()


# ── Which model a firm uses ──────────────────────────────────────────────────

def test_a_new_firm_starts_on_the_deployment_default_and_the_first_firm_keeps_minilm(bge_firm):
    assert profiles.profile_for_firm(bge_firm["firm"]).key == BGE
    assert profiles.profile_for_firm("FIRM-00001").key == "minilm-384"
    with use_firm(bge_firm["firm"]):
        assert profiles.current_profile().key == BGE
        assert profiles.column("c") == "c.embedding_1024"
        assert profiles.column(matter_profile=True) == "embedding_1024"
    with use_firm("FIRM-00001"):
        assert profiles.column("c") == "c.embedding"


def test_code_acting_for_no_firm_uses_the_default_profile(monkeypatch):
    profiles.forget_firm_profiles()
    with use_firm(None):
        assert profiles.current_profile().key == settings.default_embedding_profile
    monkeypatch.setattr(settings, "default_embedding_profile", BGE)
    assert profiles.profile_for_firm(None).key == BGE


def test_the_database_refuses_an_unknown_profile(seeded):
    import psycopg

    with connect("system") as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE firms SET embedding_profile = 'word2vec-300' WHERE firm_id = 'FIRM-00001'")


# ── Writing vectors ──────────────────────────────────────────────────────────

def test_upload_embedding_writes_only_the_firms_own_column(bge_firm, fake_bge):
    from app.embeddings.pending import embed_pending_chunks

    with use_firm(bge_firm["firm"]):
        assert embed_pending_chunks([bge_firm["doc"]]) == 3
    rows = _vectors(bge_firm["doc"])
    assert all(r["has1024"] and not r["has384"] for r in rows)
    assert fake_bge.calls == 1
    # Run again: nothing left to do.
    with use_firm(bge_firm["firm"]):
        assert embed_pending_chunks([bge_firm["doc"]]) == 0


def test_a_script_acting_for_no_firm_embeds_each_document_with_its_own_firms_model(bge_firm, fake_bge):
    from app.embeddings.pending import embed_pending_chunks

    with use_firm(None):
        assert embed_pending_chunks([bge_firm["doc"]]) == 3
    assert all(r["has1024"] and not r["has384"] for r in _vectors(bge_firm["doc"]))


def test_switching_fills_the_new_column_first(bge_firm, fake_bge):
    from app.embeddings.pending import embed_firm, missing_vectors

    assert missing_vectors(bge_firm["firm"], BGE) == (3, 3)
    assert embed_firm(bge_firm["firm"], profile_key=BGE) == 3
    assert missing_vectors(bge_firm["firm"], BGE) == (0, 3)


# ── Searching ────────────────────────────────────────────────────────────────

def test_semantic_search_compares_the_question_with_the_firms_model(bge_firm, fake_bge):
    from app.embeddings.pending import embed_pending_chunks
    from app.retrieval.semantic import semantic_search

    with use_firm(bge_firm["firm"]):
        embed_pending_chunks([bge_firm["doc"]])
        with connect() as conn:
            rows = semantic_search(conn, "notice of readiness tendered at the anchorage", None, limit=3)
    assert rows and rows[0]["chunk_id"] == f"{bge_firm['doc']}-C01"
    assert rows[0]["score"] > 0.99
    assert {r["matter_id"] for r in rows} == {bge_firm["matter"]}


def test_the_matter_profile_of_a_bge_firm_is_built_with_bge(bge_firm, fake_bge):
    from app.km.profiles import rebuild

    with use_firm(bge_firm["firm"]), connect() as conn:
        assert rebuild(conn, [bge_firm["matter"]]) == 1
    with connect("system") as conn:
        row = conn.execute("SELECT embedding IS NULL AS no384, vector_dims(embedding_1024) AS dims FROM matter_profiles WHERE matter_id = %s",
                           (bge_firm["matter"],)).fetchone()
    assert row["no384"] and row["dims"] == 1024


def test_the_resolver_scores_matters_with_the_firms_model(bge_firm, fake_bge):
    from app.km.profiles import rebuild
    from app.km.resolver import _vector_scores

    with use_firm(bge_firm["firm"]), connect() as conn:
        rebuild(conn, [bge_firm["matter"]])
        scores = _vector_scores(conn, "Charter dispute shipping arbitration", {bge_firm["matter"]})
    assert scores.get(bge_firm["matter"], 0) > 0


# ── The embedding cache knows the model ─────────────────────────────────────

def test_the_embedding_cache_keeps_models_apart():
    from app.cache.multi_tier import embedding_cache_get, embedding_cache_set

    text = f"same words {uuid.uuid4()}"
    embedding_cache_set(text, [1.0, 0.0], "model-a")
    assert embedding_cache_get(text, "model-a") == [1.0, 0.0]
    assert embedding_cache_get(text, "model-b") is None


# ── The hosted embedding service ────────────────────────────────────────────

def _remote(handler, dim=4):
    from app.embeddings.remote import RemoteEmbedder

    emb = RemoteEmbedder(model=f"test-{uuid.uuid4()}", dim=dim, base_url="https://emb.example/v1", api_key="k")
    emb._client = httpx.Client(transport=httpx.MockTransport(handler))
    return emb


def test_remote_embedder_sends_batches_and_keeps_the_order():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(len(body["input"]))
        assert request.url.path == "/v1/embeddings" and request.headers["authorization"] == "Bearer k"
        # Answer out of order: the index decides where each vector goes.
        data = [{"index": i, "embedding": [float(len(t)), 0, 0, 0]} for i, t in enumerate(body["input"])][::-1]
        return httpx.Response(200, json={"data": data})

    emb = _remote(handler)
    texts = ["x" * n for n in range(1, 41)]
    vecs = emb.encode(texts)
    assert [v[0] for v in vecs] == [float(n) for n in range(1, 41)]
    assert seen == [32, 8]
    assert emb.encode(texts[:3]) == vecs[:3] and seen == [32, 8]  # cached


def test_remote_embedder_retries_a_rate_limit_and_refuses_wrong_lengths(monkeypatch):
    from app.embeddings import remote

    monkeypatch.setattr(remote.time, "sleep", lambda s: None)
    answers = iter([httpx.Response(429), httpx.Response(200, json={"data": [{"index": 0, "embedding": [1, 2, 3, 4]}]})])
    assert _remote(lambda r: next(answers)).encode(["a"]) == [[1, 2, 3, 4]]

    with pytest.raises(remote.EmbeddingServiceError):
        _remote(lambda r: httpx.Response(200, json={"data": [{"index": 0, "embedding": [1, 2]}]})).encode(["b"])
    with pytest.raises(remote.EmbeddingServiceError):
        _remote(lambda r: httpx.Response(401, text="bad key")).encode(["c"])


def test_a_hosted_profile_without_a_key_is_reported_by_the_production_check(monkeypatch):
    monkeypatch.setattr(settings, "default_embedding_profile", BGE)
    monkeypatch.setattr(settings, "embedding_api_key", "")
    monkeypatch.setattr(settings, "pdf_parser", "nvidia")
    monkeypatch.setattr(settings, "nvidia_api_key", "")
    problems = " ".join(settings.production_problems()) if hasattr(settings, "production_problems") else None
    if problems is None:
        pytest.skip("no production check method")
    assert "EMBEDDING_API_KEY" in problems and "NVIDIA_API_KEY" in problems


# ── NVIDIA document parsing ─────────────────────────────────────────────────

@pytest.mark.parametrize("arguments, expected", [
    ([{"text": "# Clause 1\n\nThe parties agree."}], "# Clause 1\n\nThe parties agree."),
    ([[{"bbox": {}, "text": "Title", "type": "Title"}, {"bbox": {}, "text": "Body", "type": "Text"}]], "Title\n\nBody"),
    ({"text": "only"}, "only"),
])
def test_page_text_is_read_from_the_tool_call(arguments, expected):
    from app.ingest.extractors.nvidia_parse import page_text_from_response

    body = {"choices": [{"message": {"tool_calls": [{"function": {"name": "markdown_no_bbox", "arguments": json.dumps(arguments)}}]}}]}
    assert page_text_from_response(body) == expected


def _pdf(pages: list[str]) -> bytes:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument.new()
    for _ in pages:
        doc.new_page(595, 842)
    import io

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_a_page_the_model_cannot_read_keeps_its_own_text(tmp_path):
    pytest.importorskip("pypdfium2")
    from app.ingest.extractors.nvidia_parse import NvidiaPageParser, ParseError, parse_pdf_pages

    path = tmp_path / "three.pdf"
    path.write_bytes(_pdf(["a", "b", "c"]))

    class Parser(NvidiaPageParser):
        def __init__(self):
            self.n = 0

        def parse_image(self, data, mime):
            assert mime == "image/png" and data[:4] == b"\x89PNG"
            self.n += 1
            if self.n == 2:
                raise ParseError("HTTP 500")
            return "| Rate | 5,000 |\n|---|---|"

    out = parse_pdf_pages(str(path), ["own 1", "own 2", "own 3"], parser=Parser())
    # Pages are read in parallel, so which page failed is not fixed; one kept its own text, two the model's.
    assert sum(t.startswith("own") for t in out) == 1
    assert sum(t.startswith("| Rate") for t in out) == 2


def test_without_a_key_pdfs_are_read_as_before(tmp_path, monkeypatch):
    from app.ingest.extractors.nvidia_parse import parse_pdf_pages

    monkeypatch.setattr(settings, "nvidia_api_key", "")
    path = tmp_path / "one.pdf"
    path.write_bytes(_pdf(["a"]) if _has_pdfium() else b"")
    assert parse_pdf_pages(str(path), ["own text"]) == ["own text"]


def _has_pdfium() -> bool:
    try:
        import pypdfium2  # noqa: F401
    except ImportError:
        return False
    return True


def test_nvidia_parser_takes_turns_with_several_keys_and_moves_on_when_rate_limited(monkeypatch):
    import httpx

    from app.ingest.extractors import nvidia_parse

    monkeypatch.setattr(nvidia_parse.time, "sleep", lambda s: None)
    monkeypatch.setattr(nvidia_parse, "_PACER", nvidia_parse._KeyPacer())
    seen = []

    def handler(request):
        key = request.headers["authorization"].split()[-1]
        seen.append(key)
        if key == "k2":
            return httpx.Response(429, text="slow down")
        return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [
            {"function": {"arguments": '[{"text": "page from %s"}]' % key}}]}}]})

    parser = nvidia_parse.NvidiaPageParser(base_url="https://nv.test/v1", api_key="k1, k2,k3", model="m", rpm_per_key=6000)
    parser._client = httpx.Client(transport=httpx.MockTransport(handler))
    texts = [parser.parse_png(b"x") for _ in range(3)]
    # k2 is refused for its rate and rests; the retry and later pages go to the keys free soonest
    assert texts == ["page from k1", "page from k3", "page from k1"]
    assert seen == ["k1", "k2", "k3", "k1"]


def test_the_key_pacer_holds_each_key_to_its_rate(monkeypatch):
    from app.ingest.extractors import nvidia_parse

    waits = []
    monkeypatch.setattr(nvidia_parse.time, "sleep", waits.append)
    pacer = nvidia_parse._KeyPacer()
    keys = [pacer.take(["a", "b", "c"], rpm=40) for _ in range(6)]
    assert keys == ["a", "b", "c", "a", "b", "c"]
    assert waits and all(1.3 < w <= 1.5 for w in waits[-3:])  # the second round waits ~60/40 s per key


def test_nemotron_35_parse_blocks_become_plain_page_text():
    from app.ingest.extractors.nvidia_parse import NvidiaPageParser, page_text_from_tagged

    content = ("<x_0.33><y_0.08>ADVISORY OPINION No. 8.<x_0.61><y_0.09><class_Page-header>\n\n"
               "<x_0.30><y_0.12>I. Case of the Polish Government.<x_0.68><y_0.13><class_Section-header>\n\n"
               "<x_0.18><y_0.14>The Polish case\nis based on<x_0.80><y_0.25><class_Text>\n\n"
               "<x_0.4><y_0.9>7<x_0.5><y_0.95><class_Page-footer>")
    assert page_text_from_tagged(content) == "## I. Case of the Polish Government.\n\nThe Polish case\nis based on"
    assert page_text_from_tagged("plain words") == "plain words"
    parser = NvidiaPageParser(base_url="https://nv.test/v1", api_key="k", model="nvidia/nemotron-3.5-parse",
                              retrieval_base="https://ai.test/v1/retrieval")
    assert parser._url == "https://ai.test/v1/retrieval/nvidia/nemotron-3.5-parse/parse"


def test_only_a_firm_that_chose_nvidia_has_its_pdfs_sent_there(bge_firm, monkeypatch):
    from app.config import settings
    from app.db.connection import connect
    from app.embeddings import profiles

    monkeypatch.setattr(settings, "pdf_parser", "text")
    with connect("system") as conn:
        conn.execute("UPDATE firms SET pdf_parser = 'nvidia' WHERE firm_id = %s", (bge_firm["firm"],))
        conn.commit()
    try:
        profiles.forget_firm_profiles()
        assert profiles.pdf_parser_for_firm(bge_firm["firm"]) == "nvidia"
        assert profiles.pdf_parser_for_firm("FIRM-00001") == "text"
        assert profiles.pdf_parser_for_firm(None) == "text"
        with use_firm(bge_firm["firm"]):
            assert profiles.current_pdf_parser() == "nvidia"
    finally:
        with connect("system") as conn:
            conn.execute("UPDATE firms SET pdf_parser = NULL WHERE firm_id = %s", (bge_firm["firm"],))
            conn.commit()
        profiles.forget_firm_profiles()


def test_a_second_active_firm_does_not_lock_out_the_original_firm(bge_firm, monkeypatch):
    from app.auth import public_firm
    from app.config import settings
    from app.db.connection import connect

    with connect("system") as conn:
        conn.execute("UPDATE firms SET status = 'active' WHERE firm_id = %s", (bge_firm["firm"],))
        conn.commit()
    monkeypatch.setattr(settings, "sign_in_fallback_firm", "")
    assert public_firm.firm_for_sign_in("someone@gmail.com") is None
    monkeypatch.setattr(settings, "sign_in_fallback_firm", "FIRM-00001")
    assert public_firm.firm_for_sign_in("someone@gmail.com") == "FIRM-00001"
    slug = public_firm._lookup("SELECT slug AS firm_id FROM firms WHERE firm_id = %s", (bge_firm["firm"],))
    assert public_firm.firm_for_sign_in("someone@gmail.com", slug) == bge_firm["firm"]


def test_a_browser_at_the_bare_address_goes_to_the_app_keeping_the_firm(client):
    r = client.get("/?firm=vinvere", headers={"accept": "text/html,application/xhtml+xml"}, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/ui/?firm=vinvere"
    assert "services" in client.get("/").json()  # programs still get the service list


def test_with_several_firms_the_shared_address_shows_no_firms_name(bge_firm, client, monkeypatch):
    from app.config import settings
    from app.db.connection import connect

    with connect("system") as conn:
        conn.execute("UPDATE firms SET status = 'active' WHERE firm_id = %s", (bge_firm["firm"],))
        slug = conn.execute("SELECT slug FROM firms WHERE firm_id = %s", (bge_firm["firm"],)).fetchone()["slug"]
        conn.commit()
    monkeypatch.setattr(settings, "sign_in_fallback_firm", "FIRM-00001")
    anon = {"X-Member-Id": ""}
    assert client.get("/api/system/firm", headers=anon).json()["name"] == "Precentis"
    named = client.get(f"/api/system/firm?firm={slug}", headers=anon).json()["name"]
    assert named != "Precentis"


def test_the_emailed_link_returns_to_this_services_own_addresses_only(monkeypatch):
    from app.auth import email_code
    from app.config import settings

    monkeypatch.setattr(settings, "public_base_url", "https://app.precentis.com")
    assert email_code.return_base("https://vinvere.precentis.com") == "https://vinvere.precentis.com"
    assert email_code.return_base("https://app.precentis.com") == "https://app.precentis.com"
    assert email_code.return_base("https://evil.example") == "https://app.precentis.com"
    assert email_code.return_base("http://vinvere.precentis.com") == "https://app.precentis.com"
    assert email_code.return_base(None) == "https://app.precentis.com"
