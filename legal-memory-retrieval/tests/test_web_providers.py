"""LangSearch searches and Firecrawl reads (plan 38, phase 4): what is sent, what comes back, and which provider runs
with which keys. No network: httpx is replaced."""
from __future__ import annotations

import httpx
import pytest

from app.config import settings
from app.research.web import provider as web
from app.research.web.langsearch import LangSearchProvider
from app.research.web.provider import WebPage, WebProviderError

RESULT = {"code": 200, "data": {"webPages": {"value": [
    {"name": "CERC order", "url": "https://cercind.gov.in/order.pdf", "snippet": "Connectivity...", "text": "Full order text."},
    {"name": "No address"},
    {"name": "CERC order again", "url": "http://www.cercind.gov.in/order.pdf/"},
]}}}


class Reader:
    name = "reader"

    def fetch(self, url):
        return WebPage(url=url, final_url=url, title="read", text="rendered page")


@pytest.fixture
def sent(monkeypatch):
    calls = []

    def post(url, json=None, headers=None, timeout=None):
        calls.append({"url": url, "json": json, "headers": headers})
        return httpx.Response(200, json=RESULT, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    return calls


def test_a_search_sends_the_query_freshness_and_official_domains(sent):
    p = LangSearchProvider("sk-test", reader=Reader())
    hits = p.search("connectivity amendment", limit=30, recency="month", include_domains=["cercind.gov.in"])
    body = sent[0]["json"]
    assert sent[0]["url"] == "https://api.langsearch.com/v1/web-search"
    assert sent[0]["headers"]["Authorization"] == "Bearer sk-test"
    assert body == {"query": "connectivity amendment", "count": 10, "freshness": "oneMonth", "includeDomains": ["cercind.gov.in"]}
    # no address: dropped; the same page under http/www/slash: once
    assert [(h.title, h.url) for h in hits] == [("CERC order", "https://cercind.gov.in/order.pdf")]
    assert p.fetch(hits[0].url).text == "rendered page"  # a reader is set: pages are read by it


def test_without_a_reader_the_page_text_comes_with_the_search_and_only_for_pages_it_found(sent):
    p = LangSearchProvider("sk-test")
    hits = p.search("connectivity amendment")
    assert sent[0]["json"]["contents"] == {"maxCharacters": 20_000}
    page = p.fetch(hits[0].url)
    assert page.text == "Full order text." and page.extra == {"from": "search_text"}
    with pytest.raises(WebProviderError):
        p.fetch("https://elsewhere.example/page")


def test_a_failure_is_a_provider_error(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda url, **k: httpx.Response(429, json={}, request=httpx.Request("POST", url)))
    with pytest.raises(WebProviderError):
        LangSearchProvider("sk-test").search("x")

    def down(url, **k):
        raise httpx.ConnectTimeout("slow")

    monkeypatch.setattr(httpx, "post", down)
    with pytest.raises(WebProviderError):
        LangSearchProvider("sk-test").search("x")


@pytest.mark.parametrize("kind, lang, fire, expect", [
    ("auto", "sk", "fc", ("firecrawl+langsearch", None)),
    ("langsearch", "sk", "fc", ("langsearch", "firecrawl")),
    ("auto", "sk", "", ("langsearch", None)),
    ("auto", "", "fc", ("firecrawl", None)),
    ("auto", "", "", None),
    ("langsearch", "", "fc", None),
    ("firecrawl", "sk", "fc", ("firecrawl", None)),
    ("fake", "", "", ("fake", None)),
])
def test_which_provider_runs_with_which_keys(monkeypatch, kind, lang, fire, expect):
    monkeypatch.setattr(settings, "web_provider", kind)
    monkeypatch.setattr(settings, "langsearch_api_key", lang)
    monkeypatch.setattr(settings, "firecrawl_api_key", fire)
    got = web.get_provider()
    if expect is None:
        assert got is None
    else:
        assert got.name == expect[0]
        assert getattr(getattr(got, "reader", None), "name", None) == expect[1]


def test_official_results_must_be_about_the_question():
    from app.chat.tools.web_tools import relevant
    from app.research.web.provider import WebHit

    q = "APTEL decision carrying cost delayed tariff payments"
    site = "APPELLATE TRIBUNAL FOR ELECTRICITY"
    hits = [WebHit("http://aptel.gov.in/en/node/6726", site, "File Fee Schedule.pdf"),
            WebHit("http://aptel.gov.in/en/about-aptel", site, "Keeping in mind the statutory objective"),
            WebHit("https://rbi.org.in/x", "Reserve Bank of India", "Credit card dues are personal loans"),
            WebHit("https://aptel.gov.in/judgment-345", site, "allowed carrying cost on the delayed tariff at the rate")]
    assert [h.url for h in relevant(hits, q)] == ["https://aptel.gov.in/judgment-345"]
    # Words in the site's name do not make a page relevant: "electricity" is in every title here.
    late = [WebHit(f"http://aptel.gov.in/n{i}", site, "Daily orders of the court") for i in range(3)]
    assert relevant(late, "Electricity Late Payment Surcharge Rules amendments") == []


def test_with_both_keys_official_searches_and_reading_go_to_firecrawl_and_the_open_web_to_langsearch():
    from app.research.web.provider import SplitProvider, WebHit

    class P:
        def __init__(self, name):
            self.name, self.calls = name, []

        def search(self, query, *, limit=8, recency=None, include_domains=None):
            self.calls.append(include_domains)
            return [WebHit(f"https://{self.name}.example", self.name)]

        def fetch(self, url):
            return WebPage(url=url, final_url=url, title=self.name, text="x")

    fire, lang = P("firecrawl"), P("langsearch")
    split = SplitProvider(fire, lang)
    assert split.search("q", include_domains=["cercind.gov.in"])[0].title == "firecrawl"
    assert split.search("q")[0].title == "langsearch"
    assert split.search("carrying cost site:aptel.gov.in")[0].title == "firecrawl"
    assert split.fetch("https://a.example").title == "firecrawl"


def test_a_rate_limited_model_call_waits_as_long_as_it_is_told_capped():
    from app.chat.agent import RETRY_AFTER_CAP_SECONDS, _retry_wait

    req = httpx.Request("POST", "https://x.example")
    assert _retry_wait(httpx.Response(429, headers={"retry-after-ms": "4500"}, request=req)) == 4.5
    assert _retry_wait(httpx.Response(429, headers={"retry-after": "7"}, request=req)) == 7.0
    assert _retry_wait(httpx.Response(429, headers={"retry-after": "600"}, request=req)) == RETRY_AFTER_CAP_SECONDS
    assert 2.0 <= _retry_wait(httpx.Response(429, request=req)) < 3.0
    assert _retry_wait(httpx.Response(503, request=req)) < 1.0


def test_a_long_pdf_gets_time_and_one_more_try_with_the_time_firecrawl_asks_for(monkeypatch):
    from app.research.web.firecrawl import FirecrawlProvider

    asked = []

    def post(url, json=None, headers=None, timeout=None):
        asked.append(json["timeout"])
        req = httpx.Request("POST", url)
        if len(asked) == 1:
            return httpx.Response(408, json={"success": False, "error": "The PDF has 300 pages ... increase the timeout "
                                             "parameter in your scrape request to at least 61000ms (61 seconds)."}, request=req)
        return httpx.Response(200, json={"success": True, "data": {"markdown": "JUDGMENT", "metadata": {"title": "J"}}}, request=req)

    monkeypatch.setattr(httpx, "post", post)
    page = FirecrawlProvider("fc-test", "https://api.firecrawl.dev").fetch("https://api.sci.gov.in/judgment.pdf")
    assert page.text == "JUDGMENT"
    assert asked == [int(settings.web_pdf_fetch_timeout * 1000), int(61 * 1.2 * 1000)]
    asked.clear()
    FirecrawlProvider("fc-test", "https://api.firecrawl.dev").fetch("https://example.org/page")
    assert asked[0] == int(settings.web_fetch_timeout * 1000)  # an ordinary page keeps the short timeout
