"""LangSearch as the web provider (WEB_PROVIDER=langsearch, LANGSEARCH_API_KEY).

Search is LangSearch's web-search API (POST /v1/web-search): only the guarded query leaves. LangSearch has no
page-reading call, so ``fetch`` reads the public page itself through the outbound guard (public addresses only,
each redirect checked again, size and time caps) and keeps its main text. No LangSearch SDK is used.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlparse

from app.integrations import outbound
from app.research.web.provider import WebHit, WebPage, WebProviderError

_FRESHNESS = {"day": "oneDay", "week": "oneWeek", "month": "oneMonth", "year": "oneYear"}
_DROP = ("script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg", "iframe", "template")
_BLOCKS = {"p", "div", "section", "article", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote",
           "pre", "table", "ul", "ol", "dd", "dt"}
PAGE_BYTES = 3_000_000
MAX_REDIRECTS = 4


def _domain_ok(url: str, domains: list[str]) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in (x.lower().lstrip(".") for x in domains))


def html_to_text(raw: bytes, charset: str | None = None) -> tuple[str, str]:
    """(title, main text) of an HTML page: scripts, menus, headers and footers left out; one block per line."""
    from lxml import html as lhtml

    try:
        doc = lhtml.fromstring(raw.decode(charset or "utf-8", errors="replace"))
    except Exception as exc:  # noqa: BLE001 — not HTML we can read
        raise WebProviderError("the page could not be read as HTML") from exc
    title = " ".join((doc.findtext(".//title") or "").split())
    for el in list(doc.iter(*_DROP)):
        if el.getparent() is not None:
            el.drop_tree()
    body = doc.find(".//body")
    candidates = [el for el in (doc.find(".//main"), doc.find(".//article"), body) if el is not None] or [doc]
    for root in candidates:
        text = _text_of(root)
        if len(text) >= 400:
            return title, text
    return title, max((_text_of(el) for el in candidates), key=len)


def _text_of(root) -> str:
    parts: list[str] = []

    def walk(el) -> None:
        if not isinstance(el.tag, str):
            return
        block = el.tag.lower() in _BLOCKS
        if block:
            parts.append("\n")
        if el.tag.lower() in ("h1", "h2", "h3"):
            parts.append("#" * int(el.tag[1]) + " ")
        if el.text:
            parts.append(el.text)
        for child in el:
            walk(child)
            if child.tail:
                parts.append(child.tail)
        if block:
            parts.append("\n")

    walk(root)
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(parts))
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


class LangSearchProvider:
    name = "langsearch"

    def __init__(self, api_key: str, base_url: str = "https://api.langsearch.com"):
        self.base = base_url.rstrip("/")
        self.api_key = api_key

    def search(self, query: str, *, limit: int = 8, recency: str | None = None,
               include_domains: list[str] | None = None) -> list[WebHit]:
        from app.config import settings

        # LangSearch has no domain filter: name the sites in the query, ask for more, and keep only results on them.
        if include_domains:
            query = f"{query[:300]} (" + " OR ".join(f"site:{d}" for d in include_domains[:6]) + ")"
        body = {"query": query[:400], "freshness": _FRESHNESS.get(recency or "", "noLimit"), "summary": False,
                "count": 10 if include_domains else max(1, min(limit, 10))}
        try:
            reply = outbound.request("POST", f"{self.base}/v1/web-search", body=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                                     timeout=settings.web_search_timeout, max_bytes=2_000_000)
        except (outbound.OutboundRefused, OSError) as exc:
            raise WebProviderError(f"web provider unreachable: {type(exc).__name__}") from exc
        if reply.status >= 400:
            raise WebProviderError(f"web provider answered {reply.status}")
        try:
            data = json.loads(reply.body.decode("utf-8", errors="replace"))
        except ValueError as exc:
            raise WebProviderError("the web provider's answer was not understood") from exc
        if data.get("code") not in (None, 200):
            raise WebProviderError(f"web provider reported {data.get('code')}: {data.get('msg') or 'failure'}")
        rows = ((data.get("data") or {}).get("webPages") or {}).get("value") or []
        hits = [WebHit(url=str(r.get("url") or ""), title=str(r.get("name") or ""), snippet=str(r.get("snippet") or ""))
                for r in rows if r.get("url")]
        if include_domains:
            # Search pages of a court's own site ("?p=pdf_search") are not documents to cite.
            hits = [h for h in hits if _domain_ok(h.url, include_domains) and "search" not in urlparse(h.url).path.lower()]
        seen: set[str] = set()
        hits = [h for h in hits if not (h.url in seen or seen.add(h.url))]
        return hits[:limit]

    def fetch(self, url: str) -> WebPage:
        from app.config import settings

        current = url
        for _ in range(MAX_REDIRECTS + 1):
            try:
                reply = outbound.request("GET", current, headers={"Accept": "text/html,application/xhtml+xml",
                                                                  "User-Agent": "Precentis-Research/1"},
                                         timeout=settings.web_fetch_timeout, max_bytes=PAGE_BYTES)
            except outbound.OutboundRefused as exc:
                raise WebProviderError(exc.detail) from exc
            except OSError as exc:
                raise WebProviderError(f"the page could not be reached: {type(exc).__name__}") from exc
            location = {k.lower(): v for k, v in reply.headers.items()}.get("location")
            if reply.redirect and location:
                current = urljoin(current, location)   # checked again by the guard on the next request
                continue
            break
        else:
            raise WebProviderError("the page redirected too many times")
        if reply.status >= 400:
            raise WebProviderError(f"the page answered {reply.status}")
        ctype = str(reply.headers.get("content-type") or reply.headers.get("Content-Type") or "")
        if "html" not in ctype and "xml" not in ctype and not ctype.startswith("text/"):
            raise WebProviderError("the page is not a web page (only HTML and text pages are read)")
        charset = (re.search(r"charset=([\w-]+)", ctype) or [None, None])[1]
        if ctype.startswith("text/plain"):
            title, text = "", reply.body.decode(charset or "utf-8", errors="replace").strip()
        else:
            title, text = html_to_text(reply.body, charset)
        if not text:
            raise WebProviderError("the page had no readable text")
        return WebPage(url=url, final_url=current, title=title or (urlparse(current).hostname or ""), text=text,
                       status=reply.status, extra={"truncated": reply.truncated})
