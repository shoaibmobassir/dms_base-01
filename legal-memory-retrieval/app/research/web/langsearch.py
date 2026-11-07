"""LangSearch web search over its REST API (POST /v1/web-search), called with httpx; no SDK.

LangSearch finds pages and can return each page's text with the result. Reading a page by address is not one of its
calls, so ``fetch`` goes to the reader given (Firecrawl when its key is set: it renders pages and reads PDFs), and
otherwise uses the text LangSearch returned for that page in this process's recent searches. Only the guarded query and
public URLs are sent.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict

from urllib.parse import unquote, urlsplit

import httpx

from app.research.web.provider import WebHit, WebPage, WebProvider, WebProviderError

_FRESHNESS = {"day": "oneDay", "week": "oneWeek", "month": "oneMonth", "year": "oneYear"}
_KEEP = 200          # pages remembered for a reader-less fetch
_KEEP_SECONDS = 3600
TEXT_CHARS = 20_000  # page text asked for with each result (LangSearch's default is 5,000)


def same_page(url: str) -> str:
    """One key for the variants a search index returns for one page (http/https, www, encoding, a trailing slash)."""
    p = urlsplit(unquote(url.strip()))
    host = (p.hostname or "").lower().removeprefix("www.")
    return f"{host}{p.path.rstrip('/') or '/'}?{p.query}".lower()


class LangSearchProvider:
    name = "langsearch"

    def __init__(self, api_key: str, base_url: str = "https://api.langsearch.com", reader: WebProvider | None = None):
        self.base = base_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        self.reader = reader
        self._texts: OrderedDict[str, tuple[float, str, str]] = OrderedDict()
        self._lock = threading.Lock()

    def search(self, query: str, *, limit: int = 8, recency: str | None = None,
               include_domains: list[str] | None = None) -> list[WebHit]:
        from app.config import settings

        body: dict = {"query": query[:500], "count": max(1, min(limit, 10))}
        if recency in _FRESHNESS:
            body["freshness"] = _FRESHNESS[recency]
        if include_domains:
            body["includeDomains"] = include_domains[:20]
        if self.reader is None:  # nothing else can read the pages: keep their text from the search
            body["contents"] = {"maxCharacters": TEXT_CHARS}
        try:
            resp = httpx.post(f"{self.base}/v1/web-search", json=body, headers=self.headers, timeout=settings.web_search_timeout)
        except httpx.HTTPError as exc:
            raise WebProviderError(f"web search unreachable: {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            raise WebProviderError(f"web search answered {resp.status_code}")
        data = resp.json()
        if data.get("code") not in (None, 200):
            raise WebProviderError("web search reported a failure")
        hits: list[WebHit] = []
        seen: set[str] = set()
        for r in ((data.get("data") or {}).get("webPages") or {}).get("value") or []:
            url = str(r.get("url") or "")
            if not url or same_page(url) in seen:
                continue
            seen.add(same_page(url))
            text = str(r.get("text") or "")
            snippet = str(r.get("snippet") or r.get("summary") or text[:300])
            hits.append(WebHit(url=url, title=str(r.get("name") or ""), snippet=snippet))
            if text and self.reader is None:
                self._remember(url, str(r.get("name") or ""), text)
        return hits

    def _remember(self, url: str, title: str, text: str) -> None:
        with self._lock:
            self._texts[url] = (time.monotonic(), title, text)
            self._texts.move_to_end(url)
            while len(self._texts) > _KEEP:
                self._texts.popitem(last=False)

    def fetch(self, url: str) -> WebPage:
        if self.reader is not None:
            return self.reader.fetch(url)
        with self._lock:
            kept = self._texts.get(url)
        if not kept or time.monotonic() - kept[0] > _KEEP_SECONDS:
            raise WebProviderError("this page can only be read right after a search found it")
        return WebPage(url=url, final_url=url, title=kept[1], text=kept[2], extra={"from": "search_text"})
