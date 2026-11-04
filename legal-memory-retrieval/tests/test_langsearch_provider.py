"""LangSearch as the web provider: search over its API (only the query leaves), pages read through the outbound guard
(redirects checked again, private addresses refused), main text kept. No network: outbound.request is faked."""
from __future__ import annotations

import json

import pytest

from app.config import settings
from app.integrations import outbound
from app.research.web import provider as web_provider
from app.research.web.langsearch import LangSearchProvider, html_to_text
from app.research.web.provider import WebProviderError

SEARCH = {"code": 200, "data": {"webPages": {"value": [
    {"name": "Seat is not venue", "url": "https://www.sci.gov.in/judgment/1", "snippet": "The juridical seat ..."},
    {"name": "Blog post", "url": "https://blog.example.com/seat", "snippet": "Opinion"},
]}}}
PAGE = b"""<html><head><title>Seat v venue</title><script>var x=1;</script></head><body><nav>Menu Home</nav>
<main><h1>Judgment</h1><p>The juridical seat of arbitration is not determined by the venue of sittings.</p>
<p>Second paragraph of the judgment, long enough to be the main text of this page for the reader to rely on.</p></main>
<footer>Copyright</footer></body></html>"""


class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, *, headers=None, body=None, **kw):
        self.calls.append((method, url, body))
        if "/v1/web-search" in url:
            return outbound.Reply(200, {"content-type": "application/json"}, json.dumps(SEARCH).encode(), False)
        if url == "https://old.example.org/page":
            return outbound.Reply(301, {"Location": "/new"}, b"", False)
        if url == "https://old.example.org/new":
            return outbound.Reply(200, {"content-type": "text/html; charset=utf-8"}, PAGE, False)
        if url == "https://to-private.example.org/":
            return outbound.Reply(302, {"Location": "http://169.254.169.254/latest"}, b"", False)
        if url.startswith("http://169.254"):
            raise outbound.OutboundRefused("Only public addresses can be reached")
        return outbound.Reply(404, {}, b"", False)


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(outbound, "request", f)
    return f


def test_search_sends_only_the_query_and_reads_the_results(fake):
    hits = LangSearchProvider("k").search("juridical seat of arbitration", limit=5, recency="year")
    assert [h.title for h in hits] == ["Seat is not venue", "Blog post"]
    sent = json.loads(fake.calls[0][2])
    assert sent["query"] == "juridical seat of arbitration" and sent["freshness"] == "oneYear" and set(sent) == {"query", "freshness", "summary", "count"}


def test_official_sites_only_keeps_those_domains(fake):
    hits = LangSearchProvider("k").search("seat", include_domains=["sci.gov.in"])
    assert [h.url for h in hits] == ["https://www.sci.gov.in/judgment/1"]
    assert "site:sci.gov.in" in json.loads(fake.calls[-1][2])["query"]


def test_a_page_is_read_through_redirects_and_keeps_its_main_text(fake):
    page = LangSearchProvider("k").fetch("https://old.example.org/page")
    assert page.final_url == "https://old.example.org/new" and page.title == "Seat v venue"
    assert "juridical seat" in page.text and "Menu" not in page.text and "var x" not in page.text and "Copyright" not in page.text


def test_a_redirect_to_a_private_address_is_refused(fake):
    with pytest.raises(WebProviderError):
        LangSearchProvider("k").fetch("https://to-private.example.org/")


def test_html_to_text_falls_back_to_the_body_when_main_is_thin():
    title, text = html_to_text(b"<html><body><main>x</main><div>" + b"Real article text. " * 40 + b"</div></body></html>")
    assert "Real article text." in text


def test_configured_by_web_provider_setting(monkeypatch):
    monkeypatch.setattr(settings, "web_provider", "langsearch")
    monkeypatch.setattr(settings, "langsearch_api_key", "")
    assert web_provider.get_provider() is None                 # no key: web research cannot run
    monkeypatch.setattr(settings, "langsearch_api_key", "k")
    assert web_provider.get_provider().name == "langsearch"
