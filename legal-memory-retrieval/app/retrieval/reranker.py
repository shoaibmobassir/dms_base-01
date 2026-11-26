from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Sequence
from urllib.parse import urlparse

import httpx
from sentence_transformers import CrossEncoder

from app.config import settings

logger = logging.getLogger(__name__)

_model: CrossEncoder | None = None


def _cross_encoder() -> CrossEncoder:
    global _model
    if _model is None:
        _model = CrossEncoder(settings.rerank_model, device=settings.model_device)
    return _model


def _passage(row: dict) -> str:
    text = (row.get("text") or "")[:1200]
    title = row.get("title") or ""
    doc_type = row.get("document_type") or ""
    doc_id = row.get("document_id") or ""
    matter_id = row.get("matter_id") or ""
    return f"{title} [{doc_type}] {doc_id} {matter_id}\n{text}"


def _minmax(values: Sequence[float]) -> list[float]:
    if not values:
        return []
    lo = min(values)
    hi = max(values)
    if hi - lo < 1e-9:
        return [0.5] * len(values)
    return [(v - lo) / (hi - lo) for v in values]


def _local_predict(pairs: list[tuple[str, str]]) -> list[float]:
    scores = _cross_encoder().predict(pairs, batch_size=32, show_progress_bar=False)
    return [float(s) for s in scores]


# ── hosted reranker (Azure, Cohere Rerank) with the local cross-encoder as the fallback ───────────

_BATCH = 500  # documents per request; the service accepts up to 1,000
_state = {"failures": 0, "open_until": 0.0, "tripped": False, "probing": False}
_lock = threading.Lock()
STATS = {"azure_cohere": 0, "local": 0, "hosted_failures": 0}


def _providers() -> list[str]:
    return [p.strip() for p in (settings.rerank_providers or "local").split(",") if p.strip()]


def _azure_rerank_url() -> str | None:
    from app.llm.azure_openai_client import azure_api_key, azure_endpoint

    if not azure_api_key():
        return None
    if settings.azure_rerank_url.strip():
        return settings.azure_rerank_url.strip()
    host = urlparse(azure_endpoint()).netloc
    return f"https://{host.split('.')[0]}.services.ai.azure.com/providers/cohere/v2/rerank" if host else None


def _allow_hosted() -> bool:
    """Closed: yes. Open: no until the cool-down ends. Then one request at a time probes it."""
    with _lock:
        if time.monotonic() < _state["open_until"]:
            return False
        if _state["tripped"]:
            if _state["probing"]:
                return False
            _state["probing"] = True
        return True


def _record(ok: bool) -> None:
    with _lock:
        _state["probing"] = False
        if ok:
            _state["failures"] = 0
            _state["tripped"] = False
            return
        STATS["hosted_failures"] += 1
        _state["failures"] += 1
        # A failed probe reopens at once, so an outage costs one slow request per cool-down.
        if _state["tripped"] or _state["failures"] >= settings.rerank_breaker_failures:
            _state["open_until"] = time.monotonic() + settings.rerank_breaker_cooldown_seconds
            _state["failures"] = 0
            _state["tripped"] = True
            logger.warning("Hosted reranker failing; using the local reranker for %.0fs",
                           settings.rerank_breaker_cooldown_seconds)


def _azure_cohere_predict(pairs: list[tuple[str, str]]) -> list[float]:
    """Relevance scores in input order from one query against its passages. Raises on any failure."""
    from app.llm.azure_openai_client import azure_api_key

    url = _azure_rerank_url()
    queries = {q for q, _ in pairs}
    if url is None or len(queries) != 1:
        raise RuntimeError("hosted reranker not usable here")
    query = next(iter(queries))
    scores = [0.0] * len(pairs)
    headers = {"api-key": azure_api_key(), "Content-Type": "application/json"}
    for start in range(0, len(pairs), _BATCH):
        batch = [text or " " for _, text in pairs[start:start + _BATCH]]
        body = {"model": settings.azure_rerank_deployment, "query": query, "documents": batch, "top_n": len(batch)}
        for attempt in (1, 2):
            try:
                res = httpx.post(url, headers=headers, json=body, timeout=settings.rerank_timeout_seconds)
                if res.status_code in (429, 500, 502, 503, 504) and attempt == 1:
                    time.sleep(min(float(res.headers.get("retry-after") or 0.5), 2.0))
                    continue
                res.raise_for_status()
                break
            except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError):
                # A dropped connection is worth one more try; a timeout is not, so it falls back at once.
                if attempt == 2:
                    raise
        results = res.json().get("results") or []
        if len(results) != len(batch):
            raise RuntimeError(f"hosted reranker returned {len(results)} of {len(batch)} scores")
        for item in results:
            scores[start + int(item["index"])] = float(item["relevance_score"])
    return scores


def _predict(pairs: list[tuple[str, str]]) -> list[float]:
    """Score (query, passage) pairs: the hosted reranker first, the local cross-encoder if it is off or fails."""
    if not pairs:
        return []
    for provider in _providers():
        if provider == "azure_cohere" and _allow_hosted():
            try:
                scores = _azure_cohere_predict(pairs)
            except Exception as exc:  # any failure falls through to the next reranker
                _record(False)
                logger.warning("Hosted reranker unavailable (%s); falling back", type(exc).__name__)
                continue
            _record(True)
            STATS["azure_cohere"] += 1
            return scores
        if provider == "local":
            STATS["local"] += 1
            return _local_predict(pairs)
    STATS["local"] += 1
    return _local_predict(pairs)


def rerank(
    query: str,
    hits: list[dict],
    predict: Callable[[list[tuple[str, str]]], list[float]] | None = None,
    ce_weight: float | None = None,
) -> list[dict]:
    """Reorder fused candidates with a local cross-encoder, blended with RRF."""
    if len(hits) <= 1:
        return hits
    scorer = predict or _predict
    pairs = [(query, _passage(h)) for h in hits]
    ce_raw = scorer(pairs)
    fused_raw = [float(h.get("fused_score") or 0.0) for h in hits]
    ce_n = _minmax(ce_raw)
    fu_n = _minmax(fused_raw)
    alpha = settings.rerank_ce_weight if ce_weight is None else ce_weight
    out: list[dict] = []
    for hit, ce, fu, raw in zip(hits, ce_n, fu_n, ce_raw, strict=True):
        item = dict(hit)
        item["ce_score"] = raw
        item["rerank_score"] = alpha * ce + (1.0 - alpha) * fu
        out.append(item)
    out.sort(key=lambda row: float(row["rerank_score"]), reverse=True)
    return out
