"""The web provider interface: find pages (search) and read one (fetch). LangSearch (search) and Firecrawl (search
and reading) are the implementations; a firm's own search service can replace them behind the same two calls."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlparse


class WebProviderError(Exception):
    """The provider failed or timed out; the Assistant says the web was unavailable and answers from firm sources."""


@dataclass
class WebHit:
    url: str
    title: str
    snippet: str = ""


@dataclass
class WebPage:
    url: str          # as asked
    final_url: str    # after redirects
    title: str
    text: str         # the page as Markdown
    status: int | None = None
    extra: dict = field(default_factory=dict)


class WebProvider(Protocol):
    name: str

    def search(self, query: str, *, limit: int = 8, recency: str | None = None,
               include_domains: list[str] | None = None) -> list[WebHit]: ...

    def fetch(self, url: str) -> WebPage: ...


def publisher(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


class SplitProvider:
    """Searches of the official sites go to one provider, open-web searches to another; pages are read by the first.

    Measured on Indian legal questions (2026-11-05): Firecrawl's search of court and regulator sites returns their orders
    and judgments, while LangSearch's index of those sites is mostly navigation pages; on the open web LangSearch
    returns comparable commentary at no per-query cost."""

    name = "firecrawl+langsearch"

    def __init__(self, official: WebProvider, open_web: WebProvider):
        self.official, self.open_web = official, open_web

    def search(self, query: str, *, limit: int = 8, recency: str | None = None,
               include_domains: list[str] | None = None) -> list[WebHit]:
        # "site:" is search-engine syntax LangSearch does not understand; the Assistant writes it for official sites.
        if include_domains or "site:" in query.lower():
            return self.official.search(query, limit=limit, recency=recency, include_domains=include_domains)
        return self.open_web.search(query, limit=limit, recency=recency)

    def fetch(self, url: str) -> WebPage:
        return self.official.fetch(url)


def get_provider() -> WebProvider | None:
    """The configured provider, or None when web research cannot run here (no key).

    ``auto`` (the default): with both keys, the official sites are searched with Firecrawl, the open web with LangSearch,
    and Firecrawl reads pages (``SplitProvider``); with one key, that provider does everything it can.
    """
    from app.config import settings

    kind = settings.web_provider
    if kind == "fake":
        from app.research.web.fake import FakeProvider

        return FakeProvider()
    reader = None
    if settings.firecrawl_api_key and kind in ("auto", "firecrawl", "langsearch"):
        from app.research.web.firecrawl import FirecrawlProvider

        reader = FirecrawlProvider(settings.firecrawl_api_key, settings.firecrawl_base_url)
    if settings.langsearch_api_key and kind in ("auto", "langsearch"):
        from app.research.web.langsearch import LangSearchProvider

        searcher = LangSearchProvider(settings.langsearch_api_key, settings.langsearch_base_url, reader=reader)
        if kind == "auto" and reader is not None:
            return SplitProvider(reader, searcher)
        return searcher
    return reader if kind != "langsearch" else None
