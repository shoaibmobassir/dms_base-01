"""The agent protocol's pieces that need no database (plan 34): payload rules per kind, the draft renderer, the
request fingerprint, expiry, the events cursor, key scopes, error bodies and the MCP tool list."""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

import pytest

from app.agents import AgentError, docx_draft, events, kinds, mcp_tools, proposals
from app.agents.runtime import Agent
from app.auth import keys


def _fail(kind: str, payload, field: str | None = None) -> AgentError:
    with pytest.raises(AgentError) as exc:
        kinds.get(kind).validate(None, payload)
    assert exc.value.status == 422 and exc.value.code == "payload_invalid"
    if field:
        assert exc.value.field == f"payload.{field}", exc.value.field
    return exc.value


# ── kinds ────────────────────────────────────────────────────────────────────

def test_the_list_of_kinds_is_closed_and_unknown_kinds_are_refused():
    assert set(kinds.KINDS) == {"matter.note", "matter.timeline_event", "matter.deadline", "document.draft"}
    for bad in ("matter.delete", "", None, 3, "MATTER.NOTE", "access.grant"):
        with pytest.raises(AgentError) as exc:
            kinds.get(bad)
        assert exc.value.code == "kind_unknown" and exc.value.field == "kind"


def test_only_low_risk_kinds_may_be_approved_in_bulk_and_high_risk_kinds_need_a_lawyer_and_sources():
    assert set(kinds.LOW_RISK) == {"matter.note", "matter.timeline_event"}
    for name in ("matter.deadline", "document.draft"):
        k = kinds.KINDS[name]
        assert k.risk == "high" and k.lawyer_approves and k.grounding_required
    for name in kinds.LOW_RISK:
        assert not kinds.KINDS[name].lawyer_approves


def test_a_note_is_trimmed_and_checked():
    assert kinds.get("matter.note").validate(None, {"text": "  Call the expert  "}) == {"text": "Call the expert", "pinned": False}
    _fail("matter.note", {"text": ""}, "text")
    _fail("matter.note", {"text": "   "}, "text")
    _fail("matter.note", {}, "text")
    _fail("matter.note", {"text": "x" * 5001}, "text")
    _fail("matter.note", {"text": 42}, "text")
    _fail("matter.note", {"text": "ok", "pinned": "yes"}, "pinned")
    _fail("matter.note", {"text": "ok", "author": "me"}, "author")      # no field it does not know
    _fail("matter.note", ["text"])                                        # not an object
    _fail("matter.note", None)
    assert kinds.get("matter.note").validate(None, {"text": "x" * 5000, "pinned": True})["pinned"] is True


def _deadline(**over):
    p = {"title": "Defence due", "due_date": "2026-12-01", "kind": "filing",
         "basis": {"trigger_event": "Claim served", "trigger_date": "2026-11-03", "rule": "CPR 15.4(1)(a)", "calculation": "28 days after service"}}
    p.update(over)
    return p


def test_a_deadline_must_say_how_its_date_was_worked_out():
    ok = kinds.get("matter.deadline").validate(None, _deadline())
    assert ok["basis"]["rule"] == "CPR 15.4(1)(a)" and ok["court"] is None and ok["kind"] == "filing"
    assert kinds.get("matter.deadline").validate(None, {k: v for k, v in _deadline().items() if k != "kind"})["kind"] == "filing"
    _fail("matter.deadline", {k: v for k, v in _deadline().items() if k != "basis"}, "basis")
    _fail("matter.deadline", _deadline(basis="28 days"), "basis")
    _fail("matter.deadline", _deadline(basis={"trigger_event": "x", "trigger_date": "2026-11-03", "rule": "r"}), "calculation")
    _fail("matter.deadline", _deadline(basis={**_deadline()["basis"], "guess": "y"}), "basis.guess")
    _fail("matter.deadline", _deadline(basis={**_deadline()["basis"], "trigger_date": "3 Nov"}), "trigger_date")


@pytest.mark.parametrize("due", ["2026-13-01", "2026-02-30", "01/12/2026", "", None, 20261201, "2026-1-1"])
def test_a_deadline_date_must_be_a_real_iso_date(due):
    _fail("matter.deadline", _deadline(due_date=due), "due_date")


def test_a_deadline_kind_is_one_of_the_firms():
    _fail("matter.deadline", _deadline(kind="birthday"), "kind")
    for k in kinds.DEADLINE_KINDS:
        assert kinds.get("matter.deadline").validate(None, _deadline(kind=k))["kind"] == k


def test_a_timeline_entry():
    ok = kinds.get("matter.timeline_event").validate(None, {"title": "Hearing listed", "occurred_on": "2026-10-01"})
    assert ok == {"title": "Hearing listed", "occurred_on": "2026-10-01", "detail": None, "kind": "event"}
    _fail("matter.timeline_event", {"title": "x"}, "occurred_on")
    _fail("matter.timeline_event", {"title": "x", "occurred_on": "2026-10-01", "kind": "party"}, "kind")
    _fail("matter.timeline_event", {"title": "x" * 301, "occurred_on": "2026-10-01"}, "title")


def test_a_draft_needs_a_title_and_text_and_a_clean_folder():
    ok = kinds.get("document.draft").validate(None, {"title": "Letter of advice", "text": "# Advice\n\nBody"})
    assert ok["folder"] is None and ok["document_type"] is None
    _fail("document.draft", {"title": "x"}, "text")
    _fail("document.draft", {"text": "x"}, "title")
    _fail("document.draft", {"title": "x", "text": "y" * 200_001}, "text")
    _fail("document.draft", {"title": "x", "text": "y", "folder": "../../etc"}, "folder")


@pytest.mark.parametrize("title,expected", [
    ("Letter of advice", "Letter of advice.docx"),
    ("a/b\\c:d*e?f\"g<h>i|j", "a b c d e f g h i j.docx"),
    ("...", "Draft.docx"),
    ("x" * 300, "x" * 150 + ".docx"),
])
def test_a_draft_file_name_is_safe(title, expected):
    assert kinds.draft_filename(title) == expected


# ── the draft renderer ───────────────────────────────────────────────────────

def test_draft_text_becomes_headings_lists_and_paragraphs_and_nothing_is_dropped():
    text = "# Advice\n\nFirst line\nsame paragraph.\n\n- one\n* two\n1. first\n2) second\n### Sub\nPlain **bold** end\n\n<script>x</script>"
    assert docx_draft.blocks(text) == [
        ("heading1", "Advice"), ("paragraph", "First line same paragraph."), ("bullet", "one"), ("bullet", "two"),
        ("number", "first"), ("number", "second"), ("heading3", "Sub"), ("paragraph", "Plain **bold** end"), ("paragraph", "<script>x</script>")]


def test_the_rendered_draft_is_a_word_document_with_the_title_and_bold_text():
    from docx import Document

    doc = Document(io.BytesIO(docx_draft.render("Letter of advice", "## Summary\n\nYou **will** win.\n\n- point")))
    texts = [p.text for p in doc.paragraphs]
    assert texts[0] == "Letter of advice" and "Summary" in texts and "You will win." in texts and "point" in texts
    bold = [r.text for p in doc.paragraphs for r in p.runs if r.bold]
    assert "will" in bold


def test_an_empty_or_odd_text_still_renders():
    assert docx_draft.blocks("") == [] and docx_draft.blocks("\n\n\n") == []
    assert docx_draft.render("T", "   ")[:2] == b"PK"


# ── fingerprint, expiry, cursor ──────────────────────────────────────────────

def test_the_request_fingerprint_ignores_key_order_and_sees_every_part():
    a = proposals._request_hash("matter.note", "M1", {"text": "a", "pinned": False}, [], "s", "r", None)
    assert a == proposals._request_hash("matter.note", "M1", {"pinned": False, "text": "a"}, [], "s", "r", None)
    for changed in (("matter.note", "M2", {"text": "a", "pinned": False}, [], "s", "r", None),
                    ("matter.note", "M1", {"text": "b", "pinned": False}, [], "s", "r", None),
                    ("matter.note", "M1", {"text": "a", "pinned": False}, [{"item": "D"}], "s", "r", None),
                    ("matter.note", "M1", {"text": "a", "pinned": False}, [], "s2", "r", None),
                    ("matter.note", "M1", {"text": "a", "pinned": False}, [], "s", "r", "PROP-1")):
        assert proposals._request_hash(*changed) != a


def test_a_proposal_lasts_two_weeks_but_a_deadline_proposal_ends_before_the_due_date_and_never_too_soon():
    now = datetime(2026, 10, 27, 9, 0, tzinfo=timezone.utc)
    note = kinds.KINDS["matter.note"]
    dl = kinds.KINDS["matter.deadline"]
    assert proposals._expiry(note, {"text": "x"}, now) == (now + timedelta(days=14), [])
    far, w = proposals._expiry(dl, {"due_date": "2027-03-01"}, now)
    assert far == now + timedelta(days=14) and w == []
    soon, w = proposals._expiry(dl, {"due_date": "2026-11-01"}, now)
    assert soon == datetime(2026, 11, 1, tzinfo=timezone.utc) and [x["code"] for x in w] == ["urgent"]
    tomorrow, w = proposals._expiry(dl, {"due_date": "2026-10-27"}, now)
    assert tomorrow == now + proposals.MIN_TTL and w[0]["code"] == "urgent"
    past, w = proposals._expiry(dl, {"due_date": "2026-10-01"}, now)
    assert past == now + proposals.MIN_TTL and w[0]["code"] == "past_due"


@pytest.mark.parametrize("raw,expected", [(None, 0), ("", 0), ("0", 0), ("17", 17), (5, 5), ("now", None)])
def test_the_events_cursor(raw, expected):
    assert events._cursor(raw) == expected


@pytest.mark.parametrize("raw", ["-1", "abc", "1.5", -3, "latest"])
def test_a_bad_events_cursor_is_refused(raw):
    with pytest.raises(AgentError) as exc:
        events._cursor(raw)
    assert exc.value.code == "payload_invalid" and exc.value.field == "after"


def test_events_never_include_reading_access_or_keys():
    for private in ("document.view", "document.download", "context.search", "mcp.fetch", "access.grant", "matter.access",
                    "document.privacy.change", "document.share", "apikey.revoke", "auth.login", "matter.team.set"):
        assert private not in events.ALLOWED


# ── keys, errors, MCP ────────────────────────────────────────────────────────

def _holder(*scopes):
    return keys.Holder(key_id="KEY-ABC123", member_id="MEM-1", kind="person", scopes=scopes)


@pytest.mark.parametrize("path,allowed", [
    ("/api/context/search", True), ("/api/mcp", True), ("/api/agent/proposals", True), ("/api/agent/events", True),
    ("/api/agents", False), ("/api/agents/AGT-1/connect", False), ("/api/approvals/PROP-1/approve", False),
    ("/api/matters", False), ("/api/documents", False), ("/api/keys", False), ("/api/agentx", False),
])
def test_an_agent_key_reaches_the_context_and_agent_routes_and_nothing_else(path, allowed):
    assert keys.permits(_holder("agent"), "POST", path) is allowed
    assert keys.permits(_holder("agent"), "GET", path) is allowed


def test_an_agent_key_cannot_be_issued_by_the_operator_path():
    with pytest.raises(keys.KeyError_) as exc:
        keys.issue(None, "MEM-1", scope="agent", days=1)
    assert exc.value.status == 422


def test_an_error_body_has_a_code_a_message_and_only_the_extras_it_needs():
    assert AgentError(404, "matter_not_found", "No").body() == {"code": "matter_not_found", "message": "No"}
    assert AgentError(429, "rate_limited", "Wait", retry_after=60).body() == {"code": "rate_limited", "message": "Wait", "retry_after": 60}
    from app.agents import http

    exc = http(AgentError(429, "rate_limited", "Wait", retry_after=60))
    assert exc.status_code == 429 and exc.headers == {"Retry-After": "60"} and exc.detail["code"] == "rate_limited"


def _agent(*actions):
    return Agent(agent_id="AGT-1", name="Docketing", status="active", allowed_actions=actions, matter_ids=None, key_id="KEY-1", on_behalf_of="MEM-1")


def test_mcp_lists_one_propose_tool_per_allowed_kind_and_never_an_approve_tool():
    names = mcp_tools.names(_agent("matter.note", "matter.deadline"))
    assert {"propose_note", "propose_deadline", "get_manifest", "get_proposal", "list_events"} <= names
    assert "propose_draft" not in names and "propose_timeline_event" not in names
    assert not any("approve" in n or "reject" in n for n in names)
    deadline = next(t for t in mcp_tools.tool_defs(_agent("matter.deadline")) if t["name"] == "propose_deadline")
    assert "grounding" in deadline["inputSchema"]["required"] and deadline["inputSchema"]["properties"]["payload"]["required"] == ["title", "due_date", "basis"]
    note = next(t for t in mcp_tools.tool_defs(_agent("matter.note")) if t["name"] == "propose_note")
    assert "grounding" not in note["inputSchema"]["required"]


def test_an_agent_with_no_kinds_still_gets_the_reading_tools():
    names = mcp_tools.names(_agent())
    assert not any(n.startswith("propose_") for n in names) and "get_manifest" in names


# ── the reference agent's date reading ───────────────────────────────────────

def test_the_reference_agent_reads_real_dates_and_ignores_impossible_ones():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("chronology_agent", Path(__file__).resolve().parents[1] / "scripts" / "agents" / "chronology_agent.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    got = mod.sentences_with_dates("The claim was served on 3rd November 2026. A hearing is listed for March 5, 2027; nothing on 31 February 2026. "
                                   "Signed 2025-01-15. Until 13 Dec. 2025. Renewed on 1 Sept. 2026. In the year 1066 nothing.")
    assert ("2026-11-03", "The claim was served on 3rd November 2026.") in got
    assert any(d == "2027-03-05" for d, _ in got) and any(d == "2025-01-15" for d, _ in got)
    assert not any(d.endswith("02-31") for d, _ in got)
    assert any(d == "2025-12-13" for d, _ in got) and any(d == "2026-09-01" for d, _ in got)
    assert mod.sentences_with_dates("rsary of the adoption on 31 October 2000. Text") == []          # a fragment is not an event
    assert mod.sentences_with_dates("Adopted on 9 December 2015, recalling 31 October 2000.") == [("2015-12-09", "Adopted on 9 December 2015, recalling 31 October 2000.")]
    long_row = "Fees | " * 200 + "Closing on 31 January 2025 | " + "Tail | " * 100
    (iso, quote), = mod.sentences_with_dates(long_row)
    assert iso == "2025-01-31" and "31 January 2025" in quote and len(quote) <= 420     # the quote keeps its date
    assert mod.title_for("x" * 300).endswith("…") and len(mod.title_for("x" * 300)) == 118
