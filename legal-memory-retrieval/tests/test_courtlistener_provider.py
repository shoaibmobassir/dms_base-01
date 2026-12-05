"""US case law from CourtListener (plan 38, R7.3, doc 07 §5): binding labels by the US hierarchy, a dissent never
labelled as the holding, quotations checked against the opinion as fetched, a per-turn budget. CourtListener itself is
replaced by a fake; the 30-citation run against the real service is evals/courtlistener_eval.py."""
from __future__ import annotations

import json

import pytest

from app.config import settings
from app.db.connection import connect
from app.integrations import outbound
from app.research import courtlistener_provider as cl
from app.research.legal_systems import Forum, label_for

US = "us"


@pytest.mark.parametrize("court,forum,role,expected", [
    ("scotus", "nysd", None, "binding"),
    ("scotus", "cal", None, "binding"),                 # federal law in a state court
    ("ca9", "cand", None, "binding"),                   # own circuit, district court
    ("ca9", "ca9", None, "binding"),                    # later panel
    ("ca9", "nysd", None, "persuasive"),                # another circuit
    ("ca2", "N.D. Cal.", None, "persuasive"),
    ("ca9", "9th Cir.", "dissent", "not_binding"),      # never the holding
    ("scotus", "nysd", "dissent", "not_binding"),
    ("scotus", "nysd", "concurrence", "persuasive"),
    ("scotus", "nysd", "plurality", "unknown"),
    ("nysd", "nyed", None, "persuasive"),               # district courts bind nobody
    ("cal", "calctapp", None, "binding"),               # state supreme court, same state
    ("cal", "ny", None, "persuasive"),                  # another state
    ("cal", "cand", None, "likely_binding"),            # Erie: federal court in that state, state law
    ("calctapp", "cal", None, "persuasive"),
    ("ca9", "cal", None, "persuasive"),                 # federal circuit on state law
    ("cafc", "cafc", None, "binding"),
    ("cafc", "ca9", None, "persuasive"),
    ("ca9", None, None, "unknown"),                     # forum unknown: says so
    ("zzcourt", "nysd", None, "unknown"),
])
def test_us_binding_labels(court, forum, role, expected):
    got = label_for({"legal_system": US, "court": {"id": court}}, Forum(legal_system=US, court=forum), {"role": role} if role else None)
    assert got.label == expected, got
    assert got.reason


# ── a fake CourtListener ─────────────────────────────────────────────────────

MAJ = "We hold that the warrantless search of the vehicle was reasonable under the Fourth Amendment."
DIS = "I would hold that the search violated the Fourth Amendment and suppress the evidence."


class Fake:
    def __init__(self):
        self.calls: list[tuple[str, str, bytes | None, dict]] = []

    def __call__(self, method, url, *, headers=None, body=None, **kw):
        self.calls.append((method, url, body, headers or {}))
        path = url.split("/api/rest/v4", 1)[-1]
        if path.startswith("/search/"):
            data = {"results": [{"cluster_id": 101, "caseName": "Roe v. Wade Motors", "court": "Court of Appeals for the Ninth Circuit",
                                 "court_id": "ca9", "dateFiled": "2019-05-01", "citation": ["920 F.3d 1"], "absolute_url": "/opinion/101/roe/",
                                 "status": "Published", "opinions": [{"id": 1, "type": "020lead", "snippet": "<mark>search</mark> was reasonable"},
                                                                     {"id": 2, "type": "040dissent", "snippet": "I would hold"}]}]}
        elif path.startswith("/citation-lookup/"):
            data = [
                {"citation": "920 F.3d 1", "normalized_citations": ["920 F.3d 1"], "start_index": 4, "end_index": 14, "status": 200,
                 # As CourtListener answers: the cluster names its docket, not its court.
                 "clusters": [{"id": 101, "case_name": "Roe v. Wade Motors", "date_filed": "2019-05-01", "absolute_url": "/opinion/101/roe/",
                               "docket": "https://www.courtlistener.com/api/rest/v4/dockets/55/", "docket_id": 55,
                               "citations": [{"volume": 920, "reporter": "F.3d", "page": "1"}]}]},
                {"citation": "1 U.S. 1", "status": 300, "clusters": [{"id": 7, "case_name": "A v. B"}, {"id": 8, "case_name": "C v. D"}]},
                {"citation": "999 F.4th 999", "status": 404, "clusters": [], "error_message": "Citation not found"},
                # The same decision held twice by CourtListener: one decision, not a choice between cases.
                {"citation": "372 U.S. 335", "status": 300, "clusters": [
                    {"id": 8954562, "case_name": "Gideon v. Wainwright", "citation_count": 3, "docket_id": 55},
                    {"id": 106545, "case_name": "Gideon v. Wainwright", "citation_count": 900, "docket_id": 55}]},
            ]
        elif path.startswith("/clusters/101/"):
            data = {"id": 101, "case_name": "Roe v. Wade Motors", "date_filed": "2019-05-01", "absolute_url": "/opinion/101/roe/",
                    "citations": [{"volume": 920, "reporter": "F.3d", "page": "1"}], "precedential_status": "Published",
                    "docket": "https://www.courtlistener.com/api/rest/v4/dockets/55/",
                    "sub_opinions": ["https://www.courtlistener.com/api/rest/v4/opinions/1/",
                                     "https://www.courtlistener.com/api/rest/v4/opinions/2/"]}
        elif path.startswith("/dockets/55/"):
            data = {"court_id": "ca9"}
        elif path.startswith("/opinions/?"):
            # One request lists every opinion of the decision; the combined text is dropped when separate ones exist.
            data = {"results": [
                {"id": 2, "type": "040dissent", "author_str": "Judge Byrne", "plain_text": DIS},
                {"id": 3, "type": "010combined", "author_str": "", "plain_text": MAJ + " " + DIS},
                {"id": 1, "type": "020lead", "author_str": "Judge Ames", "plain_text": "", "html_with_citations": f"<p>{MAJ}</p>"}]}
        elif path.startswith("/opinions/1/"):
            data = {"id": 1, "type": "020lead", "author_str": "Judge Ames", "plain_text": "", "html_with_citations": f"<p>{MAJ}</p>"}
        elif path.startswith("/opinions/2/"):
            data = {"id": 2, "type": "040dissent", "author_str": "Judge Byrne", "plain_text": DIS}
        else:
            return outbound.Reply(status=404, headers={}, body=b"{}", truncated=False)
        return outbound.Reply(status=200, headers={"content-type": "application/json"}, body=json.dumps(data).encode(), truncated=False)


@pytest.fixture
def fake(monkeypatch, seeded):
    f = Fake()
    monkeypatch.setattr(outbound, "request", f)
    monkeypatch.setattr(settings, "courtlistener_api_key", "test-token")
    yield f
    with connect() as conn:
        conn.execute("DELETE FROM authority_snapshots WHERE provider = 'courtlistener' AND authority_id = 'courtlistener:101'")
        conn.commit()


SF = Forum(legal_system=US, court="N.D. Cal.")


def test_search_normalises_and_labels_for_the_forum(fake):
    hits = cl.search("warrantless vehicle search", forum=SF)
    a = hits[0]
    assert a["citation"]["primary"] == "Roe v. Wade Motors, 920 F.3d 1 (2019)" and a["court"]["id"] == "ca9"
    assert a["label"]["label"] == "binding"                                   # Ninth Circuit, Northern District of California
    assert [o["role"] for o in a["opinions"]] == ["majority", "dissent"] and "<mark>" not in a["opinions"][0]["snippet"]
    assert fake.calls[0][3]["Authorization"] == "Token test-token"
    assert "warrantless" in fake.calls[0][1]                                  # only the search words leave


def test_citation_lookup_never_guesses_between_candidates(fake):
    out = {r["citation"]: r for r in cl.resolve_citations("See 920 F.3d 1; 1 U.S. 1; 999 F.4th 999; 372 U.S. 335.", forum=SF)}
    gideon = out["372 U.S. 335"]
    assert gideon["status"] == "resolved" and gideon["authority"]["cluster_id"] == 106545 and gideon["duplicates"] == 2
    assert out["920 F.3d 1"]["status"] == "resolved" and out["920 F.3d 1"]["authority"]["case_name"] == "Roe v. Wade Motors"
    # The court comes from the docket, so the decision is weighed for the forum.
    assert out["920 F.3d 1"]["authority"]["court"]["id"] == "ca9" and out["920 F.3d 1"]["authority"]["label"]["label"] == "binding"
    assert out["1 U.S. 1"]["status"] == "ambiguous" and out["1 U.S. 1"]["authority"] is None and len(out["1 U.S. 1"]["candidates"]) == 2
    assert out["999 F.4th 999"]["status"] == "not_found"


def test_rate_limit_says_how_long_to_wait(fake, monkeypatch):
    monkeypatch.setattr(outbound, "request", lambda *a, **k: outbound.Reply(status=429, headers={"retry-after": "120"}, body=b"{}", truncated=False))
    with pytest.raises(cl.CourtListenerError) as exc:
        cl.resolve_citations("See 920 F.3d 1.")
    assert exc.value.status == 429 and exc.value.retry_after == 120


def test_read_keeps_each_opinion_and_quotes_are_checked_against_it(fake):
    with connect() as conn:
        a = cl.read(conn, 101, forum=SF)
        roles = {o["role"]: o for o in a["opinions"]}
        assert set(roles) == {"majority", "dissent"} and a["court"]["id"] == "ca9"
        assert len(a["opinions"]) == 2                                        # the combined text was left out
        assert sum("/opinions/?" in url for _, url, _, _ in fake.calls) == 1   # one request for every opinion
        assert roles["majority"]["label"]["label"] == "binding" and roles["dissent"]["label"]["label"] == "not_binding"
        assert roles["majority"]["text"] == MAJ                               # markup stripped
        # The court's words: found, binding here.
        q = cl.verify_quote(conn, "courtlistener:101", "the warrantless search of the vehicle was reasonable", forum=SF)
        assert q["found"] and q["exact"] and q["role"] == "majority" and q["label"]["label"] == "binding"
        # The dissent's words: found, and reported as the dissent's — never as the holding.
        d = cl.verify_quote(conn, "courtlistener:101", "the search violated the Fourth Amendment and suppress the evidence", forum=SF)
        assert d["found"] and d["role"] == "dissent" and d["label"]["label"] == "not_binding"
        assert cl.verify_quote(conn, "courtlistener:101", "the exclusionary rule does not apply to border searches", forum=SF)["found"] is False
        # Reading again stores nothing new when the text has not changed.
        before = conn.execute("SELECT count(*) AS n FROM authority_snapshots WHERE authority_id = 'courtlistener:101'").fetchone()["n"]
        cl.read(conn, 101, forum=SF)
        after = conn.execute("SELECT count(*) AS n FROM authority_snapshots WHERE authority_id = 'courtlistener:101'").fetchone()["n"]
        assert before == after == 2


def test_a_quote_before_reading_is_refused(fake):
    with connect() as conn:
        assert cl.verify_quote(conn, "courtlistener:101", "anything at all here")["found"] is False


def test_the_per_turn_budget_and_missing_token(fake, monkeypatch):
    budget = cl.Budget(limit=2)
    cl.search("one", budget=budget)
    cl.search("two", budget=budget)
    with pytest.raises(cl.CourtListenerError) as exc:
        cl.search("three", budget=budget)
    assert exc.value.status == 429 and len(fake.calls) == 2
    monkeypatch.setattr(settings, "courtlistener_api_key", "")
    with pytest.raises(cl.CourtListenerError) as exc:
        cl.search("x")
    assert exc.value.status == 503


def test_rate_limit_is_reported_not_retried(monkeypatch, seeded):
    monkeypatch.setattr(settings, "courtlistener_api_key", "t")
    calls = []
    monkeypatch.setattr(outbound, "request", lambda *a, **k: calls.append(1) or outbound.Reply(429, {}, b"{}", False))
    with pytest.raises(cl.CourtListenerError) as exc:
        cl.search("x")
    assert exc.value.status == 429 and len(calls) == 1


def test_the_api_reads_and_checks_a_quote(client, fake, monkeypatch):
    from app.api import surface  # noqa: F401  (the caselaw service is mounted with the research feature)

    r = client.get("/api/caselaw/us/decisions/101", params={"forum_court": "N.D. Cal."})
    if r.status_code == 404:
        pytest.skip("research feature switched off in this build")
    assert r.status_code == 200, r.text
    assert {o["role"] for o in r.json()["opinions"]} == {"majority", "dissent"}
    q = client.post("/api/caselaw/us/decisions/101/verify-quote",
                    json={"quote": "I would hold that the search violated the Fourth Amendment", "forum_court": "N.D. Cal."}).json()
    assert q["found"] and q["role"] == "dissent" and q["label"]["label"] == "not_binding"
