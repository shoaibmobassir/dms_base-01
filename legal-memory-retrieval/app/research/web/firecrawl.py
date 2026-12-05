"""Firecrawl over its REST API (v2: POST /v2/search, POST /v2/scrape), called with httpx.

No Firecrawl SDK and no Firecrawl code is used (the server is AGPL-3.0; calling the hosted API, or a firm's own
unmodified deployment at FIRECRAWL_BASE_URL, over HTTP keeps it a separate service — docs/plan/38_beyond_mike/10 §2).
Only the guarded query and public URLs are sent.
"""
from __future__ import annotations

import httpx

from app.research.web.provider import WebHit, WebPage, WebProviderError

_RECENCY = {"day": "qdr:d", "week": "qdr:w", "month": "qdr:m", "year": "qdr:y"}


class FirecrawlProvider:
    name = "firecrawl"

    def __init__(self, api_key: str, base_url: str):
        self.base = base_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    def _post(self, path: str, body: dict, timeout: float) -> dict:
        try:
            resp = httpx.post(f"{self.base}{path}", json=body, headers=self.headers, timeout=timeout)
        except httpx.HTTPError as exc:
            raise WebProviderError(f"web provider unreachable: {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            try:
                said = str((resp.json() or {}).get("error") or "")
            except ValueError:
                said = ""
            raise WebProviderError(f"web provider answered {resp.status_code}" + (f": {said[:300]}" if said else ""))
        data = resp.json()
        if not data.get("success", True):
            raise WebProviderError("web provider reported a failure")
        return data.get("data") or {}

    def search(self, query: str, *, limit: int = 8, recency: str | None = None,
               include_domains: list[str] | None = None) -> list[WebHit]:
        from app.config import settings

        source: dict = {"type": "web"}
        if recency in _RECENCY:
            source["tbs"] = _RECENCY[recency]
        body: dict = {"query": query[:500], "limit": max(1, min(limit, 10)), "sources": [source]}
        if include_domains:
            body["includeDomains"] = include_domains[:20]
        data = self._post("/v2/search", body, settings.web_search_timeout)
        return [WebHit(url=str(r.get("url") or ""), title=str(r.get("title") or ""),
                       snippet=str(r.get("description") or ""))
                for r in data.get("web") or [] if r.get("url")]

    def fetch(self, url: str) -> WebPage:
        from app.config import settings

        # A long PDF (a judgment of a hundred pages) takes Firecrawl about 0.2 s a page; ordinary pages get the short
        # timeout. If Firecrawl says how long it needs, it is asked once more with that, within a cap.
        timeout = settings.web_pdf_fetch_timeout if _looks_like_pdf(url) else settings.web_fetch_timeout
        try:
            data = self._scrape(url, timeout)
        except WebProviderError as exc:
            needed = _needed_seconds(str(exc))
            if needed is None or needed <= timeout:
                raise
            data = self._scrape(url, min(needed * 1.2, settings.web_pdf_fetch_timeout_cap))
        meta = data.get("metadata") or {}
        text = str(data.get("markdown") or "")
        if not text.strip():
            raise WebProviderError("the page had no readable text")
        return WebPage(url=url, final_url=str(meta.get("url") or meta.get("sourceURL") or url),
                       title=str(meta.get("title") or ""), text=text, status=meta.get("statusCode"))

    def _scrape(self, url: str, timeout: float) -> dict:
        body = {"url": url, "formats": ["markdown"], "onlyMainContent": True, "timeout": int(timeout * 1000)}
        return self._post("/v2/scrape", body, timeout + 5)


def _looks_like_pdf(url: str) -> bool:
    from urllib.parse import urlsplit

    return urlsplit(url).path.lower().endswith(".pdf")


def _needed_seconds(message: str) -> float | None:
    """Firecrawl's "increase the timeout ... to at least 20450ms" as seconds, or None."""
    import re

    m = re.search(r"at least (\d+)\s*ms", message)
    return int(m.group(1)) / 1000 if m else None
