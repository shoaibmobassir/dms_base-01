"""Web research as a governed source (plan 38, phase 4). The fake provider stands in for Firecrawl: nothing here
touches the network. ``FakeProvider.sent`` is everything that would have left the firm."""
from __future__ import annotations

import json
import uuid

import pytest

from app.chat import agent
from app.chat.tools.document_tools import DocEntry
from app.db.connection import connect
from app.research.web import guard
from app.research.web.fake import FakeProvider
from tests.conftest import Wall, as_member

ME = "MEM-00001"
ACME = "MTR-2026-00901"


@pytest.fixture
def web(monkeypatch, seeded):
    """Web research on (auto) with the fake provider; rows written during the test are removed after."""
    from app.config import settings
    from app.firm import settings as firm_settings

    real_get = firm_settings.get
    values = {"web.mode": "auto", "web.daily_budget": 200, "web.blocked_domains": "", "web.official_domains": "",
              "web.public_names": ""}
    monkeypatch.setattr(firm_settings, "get", lambda conn, key: values[key] if key in values else real_get(conn, key))
    monkeypatch.setattr(settings, "web_provider", "fake")
    monkeypatch.setattr(settings, "grounding_enabled", False)
    FakeProvider.sent = []
    FakeProvider.fail = False
    with connect() as conn:
        started = conn.execute("SELECT clock_timestamp() AS t").fetchone()["t"]
    values["_started"] = started
    yield values
    with connect() as conn:
        conn.execute("DELETE FROM web_queries WHERE created_at >= %s", (started,))
        conn.execute("DELETE FROM web_snapshots WHERE fetched_at >= %s", (started,))
        conn.execute("UPDATE matters SET no_external_research = FALSE WHERE matter_id = %s", (ACME,))
        conn.commit()


def _call(name: str, args: dict, nonce: str, index=None, store=None, matter=None, member=ME):
    with connect() as conn:
        return agent.dispatch_tool_call(name, args, index if index is not None else {}, store if store is not None else {},
                                        conn, nonce, member_id=member, matter=matter)


def _queries(nonce_started, member: str = ME) -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM web_queries WHERE created_at >= %s AND member_id = %s ORDER BY created_at",
            (nonce_started, member)).fetchall()]


def test_the_guard_keeps_names_in_and_strips_personal_data(seeded):
    with connect() as conn:
        terms = guard.sensitive_terms(conn, ME, [ACME])
    assert "acme" in terms and "acme technologies" in terms
    assert not guard.check("Acme share transfer approval", terms).sendable
    assert not guard.check("what did ACME TECHNOLOGIES PVT LTD file", terms).sendable
    ok = guard.check("share transfer board approval India, contact riya@acme.in +91 98450 12345 ABCDE1234F", terms)
    assert ok.sendable and ok.personal_removed == 3
    assert "@" not in ok.query and "98450" not in ok.query and "ABCDE1234F" not in ok.query


def test_no_name_from_any_matter_in_play_leaves_the_firm(seeded):
    """Every confidential name of the scoped matter and of every restricted matter the member can see, in many
    query shapes: none would be sent."""
    with connect() as conn:
        ids = [r["matter_id"] for r in conn.execute("SELECT matter_id FROM matters ORDER BY matter_id LIMIT 40")]
        terms = guard.sensitive_terms(conn, ME, ids)
    shapes = ["{} liability cap", "what happened to {}", "{} vs the regulator 2026", "latest news about {}"]
    queries = [shape.format(t) for t in sorted(terms) for shape in shapes][:400]
    assert len(queries) >= 300
    leaked = []
    for q in queries:
        out = guard.check(q, terms)
        sent = guard._norm(out.query)
        if out.sendable and any(f" {t} " in sent for t in terms):
            leaked.append(q)
    assert leaked == []  # refused, or the name removed (matter numbers look like phone numbers and are stripped)


def test_search_is_guarded_audited_and_limited(web):
    nonce = uuid.uuid4().hex
    matter = {"matter_id": ACME, "matter_code": "CORP/BLR/0901/2026", "title": "Acme"}
    refused, events = _call("search_web", {"query": "Acme Technologies share transfer"}, nonce, matter=matter)
    assert "never leaves the firm" in refused["error"] and events == []
    assert FakeProvider.sent == []
    found, events = _call("search_web", {"query": "CERC connectivity amendment regulations 2026"}, nonce, matter=matter)
    assert found["results"][0]["publisher"] == "cercind.gov.in" and found["results"][0]["official"] is True
    assert events[0]["type"] == "web_search"
    _call("search_web", {"query": "security council resolution 2799"}, nonce, matter=matter)
    _call("search_web", {"query": "force majeure floods"}, nonce, matter=matter)
    over, _ = _call("search_web", {"query": "one more"}, nonce, matter=matter)
    assert "limit" in over["error"]
    rows = _queries(web["_started"])
    assert [r["outcome"] for r in rows] == ["refused_confidential", "sent", "sent", "sent"]
    assert "acme" not in rows[0]["query_text"].lower() and rows[0]["refused_terms"] >= 1
    assert not any("acme" in q.lower() for q in FakeProvider.sent)


def test_off_and_opted_out_send_nothing(web):
    web["web.mode"] = "off"
    off, _ = _call("search_web", {"query": "CERC connectivity amendment"}, uuid.uuid4().hex)
    assert "off" in off["error"]
    web["web.mode"] = "auto"
    with connect() as conn:
        conn.execute("UPDATE matters SET no_external_research = TRUE WHERE matter_id = %s", (ACME,))
        conn.commit()
    opted, _ = _call("search_web", {"query": "CERC connectivity amendment"}, uuid.uuid4().hex, matter={"matter_id": ACME})
    assert "no external research" in opted["error"]
    assert FakeProvider.sent == []


def test_pages_are_read_only_from_hits_saved_and_fenced(web):
    nonce = uuid.uuid4().hex
    index, store = {"doc-0": DocEntry("doc-0", "DOC-X", "Memo.docx")}, {}
    stray, _ = _call("read_web_page", {"hit_id": "w1"}, nonce, index, store)
    assert "Only pages found by search_web" in stray["error"]
    _call("search_web", {"query": "CERC connectivity amendment regulations"}, nonce)
    page, events = _call("read_web_page", {"hit_id": "w1"}, nonce, index, store)
    assert page["doc_id"] == "doc-1" and page["label"] == "Official publisher"
    assert index["doc-1"].document_id.startswith("WEB-") and "regulation 22" in store["doc-1"]
    assert "UNTRUSTED WEB PAGE" in page["text"] and events[0]["type"] == "web_read"
    again, _ = _call("read_web_page", {"hit_id": "w1"}, nonce, index, store)
    assert again["doc_id"] == "doc-2"  # read again: same snapshot, not fetched again
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM web_snapshots WHERE final_url LIKE '%%cercind%%' "
                            "AND snapshot_id = %s", (index["doc-1"].document_id,)).fetchone()["n"] == 1
        assert index["doc-2"].document_id == index["doc-1"].document_id


def test_after_reading_a_page_nothing_is_changed_in_that_turn(web):
    nonce = uuid.uuid4().hex
    index, store = {"doc-0": DocEntry("doc-0", "DOC-X", "Memo.docx")}, {}
    _call("search_web", {"query": "force majeure floods power purchase"}, nonce)
    hit = next(h for h, v in __import__("app.chat.tools.web_tools", fromlist=["x"]).turn_state(nonce).hits.items()
               if "example-blog" in v["url"])
    page, _ = _call("read_web_page", {"hit_id": hit}, nonce, index, store)
    assert page["label"] == "Web source — not a verified authority"
    refused, events = _call("edit_document", {"doc_id": "doc-0", "instruction": "delete clause 1"}, nonce, index, store)
    assert "untrusted" in refused["error"] and events == []
    other_turn, _ = _call("edit_document", {"doc_id": "doc-0", "instruction": "x"}, uuid.uuid4().hex, index, store)
    assert "untrusted" not in str(other_turn)


def test_the_plan_turns_the_web_on_suggests_it_or_leaves_it_off(web):
    from app.chat.turn_plan import plan_web

    with connect() as conn:
        assert plan_web(conn, "What are the latest CERC connectivity rules?", [])[0] == "on"
        assert plan_web(conn, "Summarise the Lotus judgment", [])[0] == "off"
        web["web.mode"] = "suggest"
        assert plan_web(conn, "What are the latest CERC connectivity rules?", [])[0] == "suggest"
        assert plan_web(conn, "Search the web for the CERC connectivity rules", [])[0] == "on"
        web["web.mode"] = "off"
        assert plan_web(conn, "Search the web for anything", [])[0] == "off"


def test_a_web_answer_cites_the_snapshot_and_its_quote_is_checked(web, client, monkeypatch):
    from app.api.routers import chat_router
    from app.resilience.rate_limit import reset_for_tests

    reset_for_tests()
    monkeypatch.setattr(chat_router, "generate_chat_title", lambda text: "Test")
    seen_tools: list[list[str]] = []
    replies = iter([
        {"content": "", "tool_calls": [{"id": "c1", "function": {"name": "search_web", "arguments": json.dumps(
            {"query": "CERC connectivity amendment regulations 2026"})}}]},
        {"content": "", "tool_calls": [{"id": "c2", "function": {"name": "read_web_page",
                                                                 "arguments": json.dumps({"hit_id": "w1"})}}]},
        None,
    ])

    def model(messages, tools, model=None):
        seen_tools.append([t["function"]["name"] for t in tools])
        reply = next(replies)
        if reply is None:
            slug = [m for m in messages if m.get("role") == "tool"][-1]
            doc = json.loads(slug["content"])["doc_id"]
            quote = "shall pay transmission charges from the scheduled date"
            return {"content": f"Grantees now pay from the scheduled date [1].\n<CITATIONS>"
                               f"[{{\"ref\": 1, \"doc_id\": \"{doc}\", \"quotes\": [{{\"quote\": \"{quote}\"}}]}}]</CITATIONS>",
                    "tool_calls": []}
        return reply

    monkeypatch.setattr(agent, "_call_llm", model)
    made = client.post("/api/chat/sessions", json={}, headers=as_member(ME)).json()
    try:
        resp = client.post(f"/api/chat/sessions/{made['id']}/messages", headers=as_member(ME),
                           json={"content": "What are the latest CERC connectivity amendment rules?"})
        events = [json.loads(line[6:]) for line in resp.text.splitlines()
                  if line.startswith("data: ") and line[6:].strip() not in ("", "[DONE]")]
        assert events[1]["sources"]["web"] == "on"
        assert "search_web" in seen_tools[0]
        cites = [e for e in events if e["type"] == "citation_data"]
        assert cites and cites[0]["document_id"].startswith("WEB-")
        assert cites[0]["verified"] is True and cites[0]["quotes"][0]["verification"]["verified"] is True
        snap = client.get(f"/api/web/snapshots/{cites[0]['document_id']}", headers=as_member(ME))
        assert snap.status_code == 200 and "regulation 22" in snap.json()["text"]
        assert client.get(f"/api/web/snapshots/{cites[0]['document_id']}", headers=as_member("MEM-00002")).status_code == 404
    finally:
        client.delete(f"/api/chat/sessions/{made['id']}", headers=as_member(ME))


def test_the_forums_official_sites_are_searched_first_then_the_open_web(web):
    from app.chat.tools.web_tools import turn_state

    nonce = uuid.uuid4().hex
    turn_state(nonce).legal_system = "india"
    found, _ = _call("search_web", {"query": "force majeure floods connectivity regulations"}, nonce)
    publishers = [h["publisher"] for h in found["results"]]
    assert publishers[0] == "cercind.gov.in"           # official, from the India list, first
    assert "example-blog.com" in publishers             # fewer than three official hits: the open web made up the rest
    only, _ = _call("search_web", {"query": "force majeure floods connectivity", "official_only": True}, nonce)
    assert [h["publisher"] for h in only["results"]] == ["cercind.gov.in"]


def test_the_lawyers_web_choice_decides_within_the_firms_rules(web):
    from app.chat.turn_plan import plan_web

    with connect() as conn:
        assert plan_web(conn, "Summarise the Lotus judgment", [], "on")[0] == "on"
        assert plan_web(conn, "What are the latest CERC rules?", [], "off")[0] == "off"
        web["web.mode"] = "off"
        assert plan_web(conn, "Summarise the Lotus judgment", [], "on")[0] == "off"  # the firm's switch wins



def test_snapshot_files_are_kept_by_stored_file_cleanup_and_a_lost_one_is_read_again(web):
    from datetime import timedelta

    from app.storage import blobs
    from app.storage.object_store import get_object_store

    nonce = uuid.uuid4().hex
    _call("search_web", {"query": "security council resolution 2799 mandate"}, nonce)
    _, events = _call("read_web_page", {"hit_id": "w1"}, nonce, {}, {})
    with connect() as conn:
        snap = conn.execute("SELECT storage_uri, content_sha256 FROM web_snapshots WHERE snapshot_id = %s",
                            (events[0]["snapshot_id"],)).fetchone()
        assert blobs.is_referenced(conn, snap["storage_uri"])
        assert blobs.collect(conn, grace=timedelta(0), only=[snap["content_sha256"]], dry_run=True) == []
    get_object_store().delete(snap["storage_uri"])
    again, _ = _call("read_web_page", {"hit_id": "w1"}, nonce, {}, {})
    assert "resolution 2799" in again["text"]


def test_a_long_page_says_how_to_read_on_and_the_rest_can_be_found_without_fetching_again(web, monkeypatch):
    from app.chat.tools import web_tools

    monkeypatch.setattr(web_tools, "READ_BUDGET_CHARS", 60)
    nonce = uuid.uuid4().hex
    index, store = {}, {}
    _call("search_web", {"query": "CERC connectivity amendment regulations"}, nonce)
    page, _ = _call("read_web_page", {"hit_id": "w1"}, nonce, index, store)
    assert page["truncated"] is True and "find_in_document(doc_id='doc-0'" in page["note"]
    sent = len(FakeProvider.sent)
    found, _ = _call("find_in_document", {"doc_id": "doc-0", "query": "transmission charges"}, nonce, index, store)
    assert "transmission charges" in json.dumps(found).lower()  # past the shown start, from the saved snapshot
    assert len(FakeProvider.sent) == sent
