"""The context API and the agent tools (plan 32, phase 5).

Through the HTTP API against the real database, on a matter made for the test (see ``space`` in test_mcp.py: a team
matter with a member, an outsider and a read-only colleague). What matters most is what is *not* said: a person
outside the matter, or in another firm, learns nothing, not even that something was left out.
"""
from __future__ import annotations

import contextlib
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.config import settings
from app.context import search as ctx_search
from app.db.connection import connect
from tests.conftest import as_member
from tests.test_firms_rls import other_firm, rls_only  # noqa: F401  (fixture)
from tests.test_mcp import _rpc, space  # noqa: F401  (fixtures)

NOT_FOUND = "No such item, or you cannot open it."


def _find(client, who, query, **extra):
    r = client.post("/api/context/search", json={"query": query, **extra}, headers=as_member(who))
    assert r.status_code == 200, r.text
    return r.json()


def _set_status(document_id, status):
    """The document's status and its current version's: the version's is what authority is read from."""
    with connect() as conn:
        conn.execute("UPDATE documents SET status = %s WHERE document_id = %s", (status, document_id))
        conn.execute("""UPDATE document_versions SET version_status = lower(%s)
                         WHERE version_id = (SELECT current_version_id FROM documents WHERE document_id = %s)""", (status, document_id))
        conn.commit()


@contextlib.contextmanager
def _view_only(client, space):
    mid = space["matter"]["matter_id"]
    assert client.put(f"/api/access/matters/{mid}/view-only", json={"on": True}, headers=as_member(space["lead"])).status_code == 200
    try:
        yield
    finally:
        assert client.put(f"/api/access/matters/{mid}/view-only", json={"on": False}, headers=as_member(space["lead"])).status_code == 200


# ── what an item says about itself ───────────────────────────────────────────

def test_an_item_carries_its_source_authority_evidence_and_the_reason_it_may_be_used(client, space):
    _set_status(space["document_id"], "Final")
    got = _find(client, space["member"], f"quarrymaster {space['tag']}")
    item = got["items"][0]
    assert item["item_id"] == space["document_id"] and got["acting_as"] == space["member"]
    assert item["source"]["kind"] == "upload" and item["source"]["system"] is None
    assert item["authority"] == "final" and not any(c["code"] == "draft" for c in item["cautions"])
    assert item["matter"]["number"] == space["matter"]["matter_number"] and item["client"]
    assert item["relevance"]["rank"] == 1 and item["relevance"]["matched_by"] and item["relevance"]["score"] is not None
    assert "quarrymaster" in item["evidence"][0]["text"].lower() and item["evidence"][0]["chunk_id"]
    assert "matter_team" in [r["code"] for r in item["permitted_because"]]
    assert all(r["text"] for r in item["permitted_because"])


def test_a_draft_says_it_is_a_draft(client, space):
    _set_status(space["document_id"], "Draft")
    item = _find(client, space["member"], f"quarrymaster {space['tag']}")["items"][0]
    assert item["authority"] == "draft" and "draft" in [c["code"] for c in item["cautions"]]
    _set_status(space["document_id"], "Final")


def test_a_matter_under_legal_hold_says_so_until_the_hold_is_released(client, space):
    hold = f"HLD-CTX-{space['tag']}"
    with connect() as conn:
        conn.execute("INSERT INTO legal_holds (hold_id, name, reason) VALUES (%s, %s, 'test')", (hold, "Quarry inquiry"))
        conn.execute("INSERT INTO legal_hold_matters (hold_id, matter_id) VALUES (%s, %s)", (hold, space["matter"]["matter_id"]))
        conn.commit()
    try:
        item = _find(client, space["member"], f"quarrymaster {space['tag']}")["items"][0]
        assert "legal_hold" in [c["code"] for c in item["cautions"]]
        with connect() as conn:
            conn.execute("UPDATE legal_holds SET released_at = now() WHERE hold_id = %s", (hold,))
            conn.commit()
        item = _find(client, space["member"], f"quarrymaster {space['tag']}")["items"][0]
        assert "legal_hold" not in [c["code"] for c in item["cautions"]]
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM legal_holds WHERE hold_id = %s", (hold,))
            conn.commit()


def test_the_card_and_the_text_are_separate_and_the_text_is_read_in_parts(client, space):
    h = as_member(space["member"])
    card = client.get(f"/api/context/items/{space['document_id']}", headers=h)
    assert card.status_code == 200 and "text" not in card.json() and card.json()["authority_meaning"]
    first = client.get(f"/api/context/items/{space['document_id']}", params={"text": "true"}, headers=h).json()["text"]
    assert first["offset"] == 0 and "quarrymaster" in first["part"].lower() and first["total"] >= first["characters"]
    by_number = client.get(f"/api/context/items/{space['number']}", headers=h)
    assert by_number.status_code == 200 and by_number.json()["item_id"] == space["document_id"]


def test_why_says_what_the_authority_means(client, space):
    why = client.get(f"/api/context/items/{space['document_id']}/why", headers=as_member(space["member"])).json()
    assert why["may_use"] and why["authority"] == "final" and why["authority_meaning"] and why["may_read_full_text"] is True
    assert why["source"]["kind"] == "upload"


# ── a named grant, and a person who may only read ────────────────────────────

def test_a_read_only_colleague_sees_the_named_grant_and_cannot_take_the_text(client, space):
    item = _find(client, space["reader"], f"quarrymaster {space['tag']}")["items"][0]
    assert "named_grant" in [r["code"] for r in item["permitted_because"]]
    h = as_member(space["reader"])
    url = f"/api/context/items/{space['document_id']}"
    assert client.get(url, headers=h).status_code == 200
    assert client.get(url, params={"text": "true"}, headers=h).status_code == 200            # a reader reads, until the matter is view-only
    with _view_only(client, space):
        assert client.get(url, headers=h).status_code == 200                                   # the card and the evidence still come
        assert _find(client, space["reader"], f"quarrymaster {space['tag']}")["items"]
        taken = client.get(url, params={"text": "true"}, headers=h)
        assert taken.status_code == 403 and "view-only" in taken.text
        assert client.get(f"{url}/why", headers=h).json()["may_read_full_text"] is False
        viewonly = _rpc(client, space["reader"], "tools/call", {"name": "get_item", "arguments": {"item": space["document_id"], "text": True}}).json()["result"]
        assert viewonly["isError"] is True and "quarrymaster" not in viewonly["content"][0]["text"].lower()
        assert client.get(url, params={"text": "true"}, headers=as_member(space["member"])).status_code == 200   # the team still can


# ── what is not said ─────────────────────────────────────────────────────────

def test_someone_outside_the_matter_learns_nothing_and_is_not_told_something_was_left_out(client, space):
    got = _find(client, space["outsider"], f"quarrymaster {space['tag']}")
    assert got["items"] == []
    dumped = str(got)
    assert space["tag"] not in dumped.replace(f"quarrymaster {space['tag']}", "") and space["document_id"] not in dumped
    assert "hidden" not in dumped.lower() and "withheld" not in dumped.lower() and "restricted" not in dumped.lower()
    h = as_member(space["outsider"])
    real = client.get(f"/api/context/items/{space['document_id']}", headers=h)
    nothing = client.get("/api/context/items/DOC-NOT-A-REAL-ONE", headers=h)
    assert (real.status_code, real.json()) == (nothing.status_code, nothing.json()) == (404, {"detail": NOT_FOUND})
    for suffix in ("/why",):
        a = client.get(f"/api/context/items/{space['document_id']}{suffix}", headers=h)
        b = client.get(f"/api/context/items/DOC-NOT-A-REAL-ONE{suffix}", headers=h)
        assert (a.status_code, a.json()) == (b.status_code, b.json()) == (404, {"detail": NOT_FOUND})
    assert client.get(f"/api/context/items/{space['document_id']}", params={"text": "true"}, headers=h).status_code == 404


def test_a_matter_the_person_cannot_open_is_not_found_not_forbidden(client, space):
    r = client.post("/api/context/search", json={"query": "anything", "matter": space["matter"]["matter_number"]}, headers=as_member(space["outsider"]))
    assert r.status_code == 404 and "cannot open it" in r.json()["detail"]


@rls_only
def test_another_firm_learns_nothing_through_the_api_or_the_agent_tools(client, space, other_firm):  # noqa: F811
    who = other_firm["admin"]
    assert _find(client, who, f"quarrymaster {space['tag']}")["items"] == []
    h = as_member(who)
    assert client.get(f"/api/context/items/{space['document_id']}", headers=h).status_code == 404
    assert client.get(f"/api/context/items/{space['document_id']}/why", headers=h).status_code == 404
    listed = client.get("/api/context/matters", headers=h).json()["matters"]
    assert space["matter"]["matter_id"] not in {m["matter_id"] for m in listed}
    assert client.get(f"/api/context/matters/{space['matter']['matter_number']}/summary", headers=h).status_code == 404
    mcp = _rpc(client, who, "tools/call", {"name": "search_context", "arguments": {"query": f"quarrymaster {space['tag']}"}}).json()["result"]
    assert mcp["isError"] is False and mcp["structuredContent"]["items"] == []
    item = _rpc(client, who, "tools/call", {"name": "get_item", "arguments": {"item": space["document_id"], "text": True}}).json()["result"]
    assert item["isError"] is True and NOT_FOUND in item["content"][0]["text"]


# ── words become filters ─────────────────────────────────────────────────────

def test_plain_words_become_filters_the_person_can_see(client, space):
    with connect() as conn:
        client_name = conn.execute("SELECT name FROM clients WHERE client_id = 'CLI-00901'").fetchone()["name"]
        other = conn.execute("SELECT name FROM clients WHERE client_id <> 'CLI-00901' AND name IS NOT NULL ORDER BY client_id LIMIT 1").fetchone()["name"]
    ours = _find(client, space["member"], f"quarrymaster {space['tag']} for {client_name}")
    assert any(f["operator"] == "client" for f in ours["filters"]) and ours["interpreted"]["applied"][0]["because"]
    assert ours["items"][0]["item_id"] == space["document_id"]
    theirs = _find(client, space["member"], f"quarrymaster {space['tag']} for {other}")
    assert any(f["operator"] == "client" for f in theirs["filters"]) and theirs["items"] == []
    off = _find(client, space["member"], f"quarrymaster {space['tag']} for {client_name}", natural=False)
    assert off["filters"] == [] and off["interpreted"] is None


def test_filters_with_no_words_list_matching_documents_by_date(client, space):
    got = _find(client, space["member"], f"type:\"{_type_of(space)}\" matter:{space['matter']['matter_number']}")
    assert any(i["item_id"] == space["document_id"] for i in got["items"])
    assert got["items"][0]["relevance"]["matched_by"] == ["filters"] and got["items"][0]["relevance"]["score"] is None


def _type_of(space):
    with connect() as conn:
        return conn.execute("SELECT document_type FROM documents WHERE document_id = %s", (space["document_id"],)).fetchone()["document_type"]


def test_a_request_with_neither_words_nor_filters_says_what_to_give(client, space):
    got = _find(client, space["member"], "the")
    assert got["items"] == [] or got["problems"] is not None


# ── the matter tools ─────────────────────────────────────────────────────────

def test_matters_and_a_summary_for_someone_who_can_open_them(client, space):
    h = as_member(space["member"])
    listed = client.get("/api/context/matters", params={"q": space["tag"]}, headers=h).json()["matters"]
    assert [m["matter_id"] for m in listed] == [space["matter"]["matter_id"]]
    summary = client.get(f"/api/context/matters/{space['matter']['matter_number']}/summary", headers=h).json()
    assert summary["matter"]["matter_id"] == space["matter"]["matter_id"] and summary["team"]
    assert summary["documents"]["by_authority"].get("final", 0) >= 1
    assert client.get("/api/context/matters", params={"q": space["tag"]}, headers=as_member(space["outsider"])).json()["matters"] == []


def test_the_sources_say_which_systems_are_live_and_which_are_planned(client, space):
    got = client.get("/api/context/sources", headers=as_member(space["member"])).json()
    by_kind = {s["kind"]: s for s in got["sources"]}
    assert by_kind["upload"]["status"] == "live" and by_kind["email"]["status"] == "planned" and by_kind["imanage"]["status"] == "planned"
    assert set(got["authority"]) >= {"executed", "final", "draft", "superseded"}


# ── an agent key ─────────────────────────────────────────────────────────────

def test_an_agent_key_acts_as_its_holder_reaches_only_the_context_api_and_is_on_the_record(client, space, monkeypatch):
    made = client.post("/api/keys", json={"label": "Contract review agent", "scopes": ["context"]}, headers=as_member(space["member"]))
    assert made.status_code == 201, made.text
    key = made.json()
    try:
        monkeypatch.setattr(settings, "auth_enabled", True)
        web = TestClient(app)
        h = {"X-Api-Key": key["secret"]}
        got = web.post("/api/context/search", json={"query": f"quarrymaster {space['tag']}"}, headers=h)
        assert got.status_code == 200 and got.json()["items"][0]["item_id"] == space["document_id"]
        assert got.json()["acting_as"] == space["member"]
        assert web.get("/api/matters", headers=h).status_code == 403
        assert web.get("/api/people/me", headers=h).status_code == 403
        with connect() as conn:
            row = conn.execute("""SELECT detail FROM audit_events WHERE action = 'context.search' AND member_id = %s
                                  ORDER BY seq DESC LIMIT 1""", (space["member"],)).fetchone()
        assert row["detail"]["via_key"] == key["key_id"] and row["detail"]["results"] == 1 and space["document_id"] in row["detail"]["item_ids"]
        # the same key reaches the agent tools too
        rpc = web.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=h)
        assert rpc.status_code == 200
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM api_keys WHERE key_id = %s", (key["key_id"],))
            conn.commit()


# ── the agent tools over MCP ─────────────────────────────────────────────────

def test_the_agent_tools_are_listed_beside_the_plain_ones(client, space):
    tools = _rpc(client, space["member"], "tools/list").json()["result"]["tools"]
    names = [t["name"] for t in tools]
    assert names[:5] == ["search_context", "get_item", "explain_access", "list_matters", "get_matter_summary"] and names[5:] == ["search", "fetch"]
    assert all(t["description"] and t["inputSchema"]["type"] == "object" for t in tools)


def test_search_context_returns_data_for_the_program_and_words_for_the_model(client, space):
    r = _rpc(client, space["member"], "tools/call", {"name": "search_context", "arguments": {"query": f"quarrymaster {space['tag']}"}}).json()["result"]
    assert r["isError"] is False
    item = r["structuredContent"]["items"][0]
    assert item["item_id"] == space["document_id"] and item["permitted_because"] and item["evidence"]
    text = r["content"][0]["text"]
    assert space["document_id"] in text and "may use because" in text and "final" in text


def test_explain_access_and_get_item_over_mcp(client, space):
    ok = _rpc(client, space["member"], "tools/call", {"name": "explain_access", "arguments": {"item": space["number"]}}).json()["result"]
    assert ok["isError"] is False and ok["structuredContent"]["may_use"] and "You may use it because" in ok["content"][0]["text"]
    text = _rpc(client, space["member"], "tools/call", {"name": "get_item", "arguments": {"item": space["document_id"], "text": True}}).json()["result"]
    assert text["isError"] is False and "quarrymaster" in text["content"][0]["text"].lower()
    gone = _rpc(client, space["outsider"], "tools/call", {"name": "explain_access", "arguments": {"item": space["document_id"]}}).json()["result"]
    assert gone["isError"] is True and NOT_FOUND in gone["content"][0]["text"]


def test_every_agent_call_is_in_the_audit_trail(client, space):
    _rpc(client, space["member"], "tools/call", {"name": "search_context", "arguments": {"query": f"quarrymaster {space['tag']}"}})
    _rpc(client, space["member"], "tools/call", {"name": "explain_access", "arguments": {"item": space["document_id"]}})
    with connect() as conn:
        seen = {r["action"] for r in conn.execute(
            "SELECT DISTINCT action FROM audit_events WHERE member_id = %s AND occurred_at > now() - interval '5 minutes'", (space["member"],))}
    assert {"mcp.search_context", "mcp.explain_access"} <= seen


# ── cautions, without the database ───────────────────────────────────────────

TODAY = date(2026, 10, 23)


def _row(**kw):
    return {"authority": "final", "chunk_version_id": "V2", "current_version_id": "V2", "doc_date": date(2026, 1, 1), **kw}


@pytest.mark.parametrize("row, code", [
    (_row(authority="draft"), "draft"),
    (_row(authority="superseded"), "superseded"),
    (_row(authority="unspecified"), "status_unknown"),
    (_row(authority="reference"), "reference"),
    (_row(chunk_version_id="V1", chunk_version_number=1, current_version_number=3), "earlier_version"),
    (_row(doc_date=date(2015, 5, 1)), "old"),
    (_row(hold_name="Northbridge inquiry"), "legal_hold"),
])
def test_cautions_name_what_to_be_careful_of(row, code):
    assert code in [c["code"] for c in ctx_search._cautions(row, TODAY)]


def test_a_final_current_recent_document_has_no_cautions():
    assert ctx_search._cautions(_row(), TODAY) == []


def test_an_earlier_version_says_which_versions():
    caution = next(c for c in ctx_search._cautions(_row(chunk_version_id="V1", chunk_version_number=1, current_version_number=3), TODAY) if c["code"] == "earlier_version")
    assert "v1" in caution["text"] and "v3" in caution["text"]
