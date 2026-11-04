"""US case law in the Assistant (plan 38, phase 7.3): a US forum routes search_authority / read_authority /
resolve_citation to CourtListener. Only guarded search words and citation strings leave; every opinion is its own
doc-N, so a dissent never stands in for the holding. The fake CourtListener (test_courtlistener_provider) is used:
nothing here touches the network."""
from __future__ import annotations

import uuid

import pytest

from app.chat import agent
from app.chat.tools import us_caselaw
from app.chat.turn_plan import forum_in_text
from app.config import settings
from app.db.connection import connect
from app.integrations import outbound
from tests.test_courtlistener_provider import DIS, MAJ, Fake

ME = "MEM-00001"
ACME = "MTR-2026-00901"


@pytest.fixture
def us(monkeypatch, seeded):
    f = Fake()
    monkeypatch.setattr(outbound, "request", f)
    monkeypatch.setattr(settings, "courtlistener_api_key", "test-token")
    with connect() as conn:
        started = conn.execute("SELECT clock_timestamp() AS t").fetchone()["t"]
    yield f
    with connect() as conn:
        conn.execute("DELETE FROM web_queries WHERE created_at >= %s AND provider = 'courtlistener'", (started,))
        conn.execute("DELETE FROM authority_snapshots WHERE provider = 'courtlistener' AND authority_id = 'courtlistener:101'")
        conn.execute("UPDATE matters SET no_external_research = FALSE WHERE matter_id = %s", (ACME,))
        conn.commit()


def _turn(forum: dict | None = None) -> str:
    nonce = uuid.uuid4().hex
    us_caselaw.set_turn_forum(nonce, forum)
    return nonce


def _call(name, args, nonce, index, store=None, matter=None):
    with connect() as conn:
        return agent.dispatch_tool_call(name, args, index, store if store is not None else {}, conn, nonce,
                                        member_id=ME, matter=matter)


def _sent(fake: Fake) -> list[str]:
    return [url for _, url, _, _ in fake.calls]


def test_a_us_question_is_planned_with_a_us_forum():
    f = forum_in_text("Would the Ninth Circuit enforce this arbitration waiver?")
    assert (f.legal_system, f.court) == ("us", "Ninth Circuit")
    assert forum_in_text("Is the clause valid under Indian law?").legal_system == "india"


def test_search_and_read_in_a_us_forum_keep_each_opinion_apart(us):
    nonce = _turn({"legal_system": "us", "court": "N.D. Cal.", "scope_ids": []})
    index, store = {}, {}
    found = _call("search_authority", {"query": "warrantless vehicle search"}, nonce, index, store)
    result = found[0] if isinstance(found, tuple) else found
    text = str(result)
    assert "Roe v. Wade Motors" in text and "binding" in text and "CourtListener" in text
    slug = next(k for k, e in index.items() if e.document_id == "courtlistener:101")

    read = _call("read_authority", {"authority": slug}, nonce, index, store)
    out = read[0] if isinstance(read, tuple) else read
    roles = {o["role"]: o for o in out["opinions"]}
    assert set(roles) == {"majority", "dissent"}
    assert roles["majority"]["doc_id"] != roles["dissent"]["doc_id"]
    assert store[roles["majority"]["doc_id"]] == MAJ and store[roles["dissent"]["doc_id"]] == DIS
    assert roles["majority"]["binding"]["label"] == "binding" and roles["dissent"]["binding"]["label"] == "not_binding"
    assert index[roles["dissent"]["doc_id"]].document_id.startswith("AS-")      # the panel opens the opinion as read
    assert "dissent" in index[roles["dissent"]["doc_id"]].filename
    with connect() as conn:
        logged = conn.execute("SELECT query_text, outcome FROM web_queries WHERE provider = 'courtlistener' "
                              "ORDER BY created_at").fetchall()
    assert ("warrantless vehicle search", "sent") in [(r["query_text"], r["outcome"]) for r in logged]


def test_a_query_naming_the_matters_client_never_leaves(us):
    nonce = _turn({"legal_system": "us", "court": None, "scope_ids": [ACME]})
    out = _call("search_authority", {"query": "Acme Technologies non-compete enforceability"}, nonce, {})
    assert "error" in str(out) and "never" in str(out)
    assert not any("/search/" in u for u in _sent(us))


def test_a_matter_marked_no_external_research_is_not_searched(us):
    with connect() as conn:
        conn.execute("UPDATE matters SET no_external_research = TRUE WHERE matter_id = %s", (ACME,))
        conn.commit()
    nonce = _turn({"legal_system": "us", "court": None, "scope_ids": [ACME]})
    out = _call("search_authority", {"query": "non-compete enforceability"}, nonce, {})
    assert "no external research" in str(out) and not _sent(us)


def test_only_citation_strings_are_sent_to_check_a_us_citation(us):
    nonce = _turn({"legal_system": "us", "court": "N.D. Cal.", "scope_ids": []})
    index: dict = {}
    out = _call("resolve_citation", {"citation": "Our client relies on Roe v. Wade Motors, 920 F.3d 1 (9th Cir. 2019)."},
                nonce, index)
    assert "Roe v. Wade Motors" in str(out) and "resolved" in str(out)
    bodies = [b.decode() for _, url, b, _ in us.calls if "/citation-lookup/" in url and b]
    assert bodies and all("client" not in b and "920+F.3d+1" in b for b in bodies)


def test_other_forums_never_reach_courtlistener(us):
    nonce = _turn({"legal_system": "international", "court": None, "scope_ids": []})
    _call("search_authority", {"query": "Mavrommatis jurisdiction"}, nonce, {})
    assert not _sent(us)
