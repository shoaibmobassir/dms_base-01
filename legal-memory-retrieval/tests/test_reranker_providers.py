"""The hosted reranker is tried first and the local cross-encoder answers when it cannot."""
from __future__ import annotations

import httpx
import pytest

from app.config import settings
from app.retrieval import reranker


class _Reply:
    def __init__(self, status=200, results=None, headers=None):
        self.status_code, self._results, self.headers = status, results, headers or {}

    def json(self):
        return {"results": self._results}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("error", request=httpx.Request("POST", "https://x"), response=httpx.Response(self.status_code))


@pytest.fixture(autouse=True)
def hosted(monkeypatch):
    monkeypatch.setattr(settings, "azure_openai_api_key", "test-key")
    monkeypatch.setattr(settings, "azure_openai_endpoint", "https://acme.openai.azure.com")
    monkeypatch.setattr(settings, "rerank_providers", "azure_cohere,local")
    monkeypatch.setattr(settings, "rerank_breaker_failures", 3)
    monkeypatch.setattr(settings, "rerank_breaker_cooldown_seconds", 60.0)
    monkeypatch.setattr(reranker, "_local_predict", lambda pairs: [-1.0] * len(pairs))
    monkeypatch.setattr(reranker.time, "sleep", lambda _: None)
    reranker._state.update(failures=0, open_until=0.0, tripped=False, probing=False)
    reranker.STATS.update(azure_cohere=0, local=0, hosted_failures=0)
    return monkeypatch


PAIRS = [("q", "first"), ("q", "second"), ("q", "third")]


def test_hosted_scores_come_back_in_input_order(hosted):
    seen = {}

    def post(url, headers, json, timeout):
        seen.update(url=url, key=headers["api-key"], body=json)
        # The service returns results best-first, not in input order.
        return _Reply(results=[{"index": 2, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.4},
                               {"index": 1, "relevance_score": 0.1}])

    hosted.setattr(reranker.httpx, "post", post)
    assert reranker._predict(PAIRS) == [0.4, 0.1, 0.9]
    assert seen["url"] == "https://acme.services.ai.azure.com/providers/cohere/v2/rerank"
    assert seen["key"] == "test-key"
    assert seen["body"]["model"] == "Cohere-rerank-v5-pro"
    assert seen["body"]["documents"] == ["first", "second", "third"] and seen["body"]["query"] == "q"
    assert reranker.STATS["azure_cohere"] == 1 and reranker.STATS["local"] == 0


def test_a_failing_hosted_reranker_falls_back_to_the_local_one(hosted):
    def post(*_, **__):
        raise httpx.ConnectTimeout("slow")

    hosted.setattr(reranker.httpx, "post", post)
    assert reranker._predict(PAIRS) == [-1.0, -1.0, -1.0]
    assert reranker.STATS["local"] == 1 and reranker.STATS["hosted_failures"] == 1


def test_a_dropped_connection_is_retried_once_but_a_timeout_is_not(hosted):
    calls = []

    def dropped_then_ok(*_, **__):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("reset")
        return _Reply(results=[{"index": i, "relevance_score": 0.2} for i in range(3)])

    hosted.setattr(reranker.httpx, "post", dropped_then_ok)
    assert reranker._predict(PAIRS) == [0.2, 0.2, 0.2] and len(calls) == 2

    calls.clear()

    def hangs(*_, **__):
        calls.append(1)
        raise httpx.ReadTimeout("slow")

    hosted.setattr(reranker.httpx, "post", hangs)
    assert reranker._predict(PAIRS) == [-1.0, -1.0, -1.0] and len(calls) == 1


def test_a_reply_with_missing_scores_is_not_used(hosted):
    hosted.setattr(reranker.httpx, "post", lambda *_, **__: _Reply(results=[{"index": 0, "relevance_score": 0.5}]))
    assert reranker._predict(PAIRS) == [-1.0, -1.0, -1.0]


def test_a_throttled_request_is_retried_once(hosted):
    replies = iter([_Reply(status=429, headers={"retry-after": "1"}),
                    _Reply(results=[{"index": i, "relevance_score": 0.1 * i} for i in range(3)])])
    hosted.setattr(reranker.httpx, "post", lambda *_, **__: next(replies))
    assert reranker._predict(PAIRS) == pytest.approx([0.0, 0.1, 0.2])
    assert reranker.STATS["hosted_failures"] == 0


def test_repeated_failures_open_the_breaker_and_a_failed_probe_reopens_it_at_once(hosted):
    hosted.setattr(settings, "rerank_breaker_failures", 3)
    calls = []

    def post(*_, **__):
        calls.append(1)
        raise httpx.ReadTimeout("slow")

    hosted.setattr(reranker.httpx, "post", post)
    for _ in range(3):
        reranker._predict(PAIRS)
    assert len(calls) == 3 and not reranker._allow_hosted()
    assert reranker._predict(PAIRS) == [-1.0, -1.0, -1.0]
    assert len(calls) == 3  # not even attempted during the cool-down
    # Cool-down over: one probe is allowed, and its failure reopens the breaker without three more tries.
    reranker._state["open_until"] = 0.0
    reranker._predict(PAIRS)
    assert len(calls) == 4 and not reranker._allow_hosted()
    # Another cool-down, and a successful probe closes it for good.
    reranker._state["open_until"] = 0.0
    hosted.setattr(reranker.httpx, "post", lambda *_, **__: _Reply(
        results=[{"index": i, "relevance_score": 0.5} for i in range(3)]))
    assert reranker._predict(PAIRS) == [0.5, 0.5, 0.5]
    assert reranker._allow_hosted() and reranker._state["tripped"] is False and reranker._state["failures"] == 0


def test_only_one_request_probes_a_tripped_breaker(hosted):
    reranker._state.update(tripped=True, open_until=0.0, probing=False)
    assert reranker._allow_hosted() is True   # the probe
    assert reranker._allow_hosted() is False  # everyone else keeps using the local reranker meanwhile
    reranker._record(True)
    assert reranker._allow_hosted() is True


def test_pairs_for_different_queries_use_the_local_reranker(hosted):
    hosted.setattr(reranker.httpx, "post", lambda *_, **__: pytest.fail("hosted call for mixed queries"))
    assert reranker._predict([("a", "x"), ("b", "y")]) == [-1.0, -1.0]


def test_the_provider_list_can_turn_the_hosted_reranker_off(hosted):
    hosted.setattr(settings, "rerank_providers", "local")
    hosted.setattr(reranker.httpx, "post", lambda *_, **__: pytest.fail("hosted reranker was called"))
    assert reranker._predict(PAIRS) == [-1.0, -1.0, -1.0]


def test_without_an_azure_key_the_hosted_reranker_is_skipped(hosted):
    hosted.setattr(settings, "azure_openai_api_key", "")
    hosted.setenv("AZURE_OPENAI_API_KEY", "")
    hosted.setattr(reranker.httpx, "post", lambda *_, **__: pytest.fail("hosted reranker was called"))
    assert reranker._predict(PAIRS) == [-1.0, -1.0, -1.0]


def test_large_candidate_lists_are_sent_in_batches(hosted):
    sizes = []

    def post(url, headers, json, timeout):
        sizes.append(len(json["documents"]))
        return _Reply(results=[{"index": i, "relevance_score": float(i)} for i in range(len(json["documents"]))])

    hosted.setattr(reranker.httpx, "post", post)
    scores = reranker._predict([("q", f"passage {i}") for i in range(1100)])
    assert sizes == [500, 500, 100] and len(scores) == 1100
    assert scores[0] == 0.0 and scores[500] == 0.0 and scores[1099] == 99.0
