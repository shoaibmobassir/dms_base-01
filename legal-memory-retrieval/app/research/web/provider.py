"""The web provider interface: find pages (search) and read one (fetch). Firecrawl is the default implementation;
a firm's own search service can replace it behind the same two calls."""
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


def get_provider() -> WebProvider | None:
    """The configured provider, or None when web research cannot run here (no key for the chosen provider)."""
    from app.config import settings

    if settings.web_provider == "fake":
        from app.research.web.fake import FakeProvider

        return FakeProvider()
    if settings.web_provider == "firecrawl" and settings.firecrawl_api_key:
        from app.research.web.firecrawl import FirecrawlProvider

        return FirecrawlProvider(settings.firecrawl_api_key, settings.firecrawl_base_url)
    if settings.web_provider == "langsearch" and settings.langsearch_api_key:
        from app.research.web.langsearch import LangSearchProvider

        return LangSearchProvider(settings.langsearch_api_key, settings.langsearch_base_url)
    return None
