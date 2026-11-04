"""The Word pane sends the live text of the open document with each question; the Assistant reads that text, not the
last saved version, and its quotes are checked against it (plan 38, phase 6.2)."""
from __future__ import annotations

import json

from app.chat import agent

LIVE = {"title": "E2E-TMP NDA draft", "paragraphs": [
    {"text": "Mutual NDA", "heading": 1},
    {"text": "2. Term", "heading": 2},
    {"text": "This Agreement continues for seven years from signature, unsaved edit."},
    {"text": "3. Governing law", "heading": 2},
    {"text": "English law governs."},
]}


def _system(messages):
    return next(m["content"] for m in messages if m["role"] == "system")


def test_the_open_document_is_read_and_quoted_from_its_live_text(monkeypatch):
    monkeypatch.setattr(agent.settings, "grounding_enabled", False)
    seen: dict = {}

    def model(messages, tools, model=None):
        seen["system"] = _system(messages)
        cites = [{"ref": 1, "doc_id": "doc-0", "quotes": [{"quote": "continues for seven years from signature"}]},
                 {"ref": 2, "doc_id": "doc-0", "quotes": [{"quote": "continues for five years"}]}]
        return {"content": f"The term is seven years [1]; not five [2].\n<CITATIONS>{json.dumps(cites)}</CITATIONS>",
                "tool_calls": []}

    monkeypatch.setattr(agent, "_call_llm", model)
    out = agent.run_chat_agent_sync(None, "How long is the term?", [], {}, member_id="MEM-00001", open_document=LIVE)
    assert "THE DOCUMENT OPEN IN WORD: [doc-0] “E2E-TMP NDA draft”" in seen["system"]
    assert "seven years from signature, unsaved edit" in seen["system"]  # short: the full text is in front of the model
    used = next(e for e in out["events"] if e["type"] == "open_document")
    assert used["doc_id"] == "doc-0" and used["inline"] is True
    by_ref = {c["ref"]: c for c in out["citations"]}
    assert by_ref[1]["verified"] is True and not by_ref[1].get("document_id")  # a passage of the open file
    assert by_ref[2]["verified"] is False  # words that are not in the live text


def test_a_long_document_gives_the_outline_and_is_read_in_parts(monkeypatch):
    monkeypatch.setattr(agent.settings, "grounding_enabled", False)
    long_doc = {"title": "E2E-TMP Long MSA", "paragraphs": [{"text": "Master Services Agreement", "heading": 1}] + [
        {"text": f"Clause {i}. The supplier shall perform the services with reasonable skill and care, item {i}."}
        for i in range(600)] + [{"text": "Liability", "heading": 2}, {"text": "Liability is capped at twice the annual fees."}]}
    replies = iter([{"content": "", "tool_calls": [{"id": "c1", "function": {"name": "find_in_document", "arguments":
                     json.dumps({"doc_id": "doc-0", "query": "capped"})}}]}, None])
    seen: dict = {}

    def model(messages, tools, model=None):
        reply = next(replies)
        seen.setdefault("system", _system(messages))
        if reply is not None:
            return reply
        seen["found"] = [m for m in messages if m.get("role") == "tool"][-1]["content"]
        return {"content": "Capped at twice the fees [1].\n<CITATIONS>" + json.dumps(
            [{"ref": 1, "doc_id": "doc-0", "quotes": [{"quote": "Liability is capped at twice the annual fees."}]}])
            + "</CITATIONS>", "tool_calls": []}

    monkeypatch.setattr(agent, "_call_llm", model)
    out = agent.run_chat_agent_sync(None, "What is the cap?", [], {}, member_id="MEM-00001", open_document=long_doc)
    assert "item 599" not in seen["system"] and "Liability" in seen["system"]  # outline, not the whole text
    assert "twice the annual fees" in seen["found"]
    assert out["citations"][0]["verified"] is True


def test_edits_to_the_open_document_are_proposed_and_recorded_but_never_written_to_the_dms(client, seeded, monkeypatch):
    from app.api.routers import chat_router
    from app.resilience.rate_limit import reset_for_tests
    from tests.conftest import as_member

    reset_for_tests()
    monkeypatch.setattr(agent.settings, "grounding_enabled", False)
    monkeypatch.setattr(chat_router, "generate_chat_title", lambda text: "Test")
    import re

    calls = []

    def model(messages, tools, model=None):
        calls.append(1)
        if len(calls) > 1:
            return {"content": "Two changes suggested.", "tool_calls": []}
        slug = re.search(r"THE DOCUMENT OPEN IN WORD: \[(doc-\d+)\]", _system(messages)).group(1)
        return {"content": "", "tool_calls": [{"id": "e1", "function": {"name": "propose_edits", "arguments": json.dumps({
            "doc_id": slug, "edits": [
                {"original": "continues for seven years", "proposed": "continues for three years", "reason": "Market term."},
                {"original": "words that are nowhere", "proposed": "x", "reason": "A miss."}]})}}]}

    monkeypatch.setattr(agent, "_call_llm", model)
    who = as_member("MEM-00001")
    sid = client.post("/api/chat/sessions", json={}, headers=who).json()["id"]
    resp = client.post(f"/api/chat/sessions/{sid}/messages", json={"content": "Shorten the term", "open_document": LIVE},
                       headers=who)
    events = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ") and line[6:].strip() not in ("", "[DONE]")]
    group = next(e for e in events if e["type"] == "edit_proposals")
    assert group["document_id"] == "" and [e["located"] for e in group["edits"]] == [True, False]
    mid = client.get(f"/api/chat/sessions/{sid}", headers=who).json()["messages"][-1]["id"]
    edit_id = group["edits"][0]["id"]
    r = client.patch(f"/api/chat/sessions/{sid}/messages/{mid}/edits/{edit_id}", json={"status": "accepted"}, headers=who)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "accepted" and not r.json().get("applied_version_id")
