"""The agent protocol through the HTTP API against the real database (plan 34; design docs/designs/agent-protocol.md).

On the matter made by ``space`` (test_mcp.py): a partner who leads it, a fee earner on its team, an outsider and a
read-only colleague, plus a non-lawyer given edit access here. A registered agent is connected for several of them.
Agents call with their key and sign-in on; people decide through the development sign-in (or are refused with a key).

What matters most: an agent is never more than its person, nothing changes without a person's approval, a person
who cannot see the matter learns nothing, and every step is on the record.
"""
from __future__ import annotations

import contextlib
import uuid

import pytest
from fastapi.testclient import TestClient

from app.agents import kinds, proposals
from app.api.main import app
from app.config import settings
from app.db.connection import connect
from tests.conftest import as_member
from tests.test_firms_rls import other_firm, rls_only  # noqa: F401  (fixtures)
from tests.test_mcp import space  # noqa: F401  (fixture)

ADMIN = "MEM-00011"


@contextlib.contextmanager
def _signed_in():
    before = settings.auth_enabled
    settings.auth_enabled = True
    try:
        yield TestClient(app)
    finally:
        settings.auth_enabled = before


def _as_agent(secret: str, method: str, path: str, **kw):
    with _signed_in() as web:
        return web.request(method, path, headers={"X-Api-Key": secret}, **kw)


def _code(r) -> str:
    detail = r.json().get("detail")
    return detail.get("code") if isinstance(detail, dict) else str(detail)


@pytest.fixture(scope="module")
def ag(space, client):
    mid = space["matter"]["matter_id"]
    made_agents: list[str] = []

    def register(name, **extra):
        r = client.post("/api/agents", json={"name": f"{name} {uuid.uuid4().hex[:6]}", **extra}, headers=as_member(ADMIN))
        assert r.status_code == 201, r.text
        made_agents.append(r.json()["agent_id"])
        return r.json()

    def connect_for(agent_id, who):
        r = client.post(f"/api/agents/{agent_id}/connect", json={}, headers=as_member(who))
        assert r.status_code == 201, r.text
        return r.json()

    agent = register("Docketing", allowed_actions=list(kinds.KINDS))
    secrets = {who: connect_for(agent["agent_id"], space[who])["secret"] for who in ("member", "lead", "reader", "outsider")}
    with connect() as conn:
        staff = conn.execute("""SELECT m.member_id FROM members m JOIN member_roles r USING (member_id)
                                 WHERE r.role_key = 'staff' AND m.active AND NOT m.is_lawyer ORDER BY 1 LIMIT 1""").fetchone()
    staff_id = staff["member_id"] if staff else None
    if staff_id:
        g = client.post(f"/api/access/matters/{mid}/grants", headers=as_member(space["lead"]),
                        json={"principal_type": "member", "principal_id": staff_id, "level": "edit", "reason": "agent tests"})
        assert g.status_code == 201, g.text
    yield {"agent": agent, "secrets": secrets, "matter_id": mid, "mref": mid, "staff": staff_id,
           "register": register, "connect_for": connect_for, **space}
    with connect() as conn:
        conn.execute("UPDATE matters SET agents_allowed = true WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM agent_proposals WHERE agent_id = ANY(%s) AND revises IS NOT NULL", (made_agents,))
        conn.execute("DELETE FROM agent_proposals WHERE agent_id = ANY(%s)", (made_agents,))
        conn.execute("DELETE FROM matter_notes WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM api_keys WHERE agent_id = ANY(%s)", (made_agents,))
        conn.execute("DELETE FROM agents WHERE agent_id = ANY(%s)", (made_agents,))
        conn.commit()


def _note(ag, text=None, **extra):
    return {"kind": "matter.note", "matter": ag["mref"], "payload": {"text": text or f"Note {uuid.uuid4().hex}"}, "summary": "Add a note", **extra}


def _deadline_body(ag, **extra):
    return {"kind": "matter.deadline", "matter": ag["mref"], "summary": "Defence due",
            "payload": {"title": f"Defence due {uuid.uuid4().hex[:6]}", "due_date": "2027-06-01", "kind": "filing",
                        "basis": {"trigger_event": "Claim served", "trigger_date": "2027-05-04", "rule": "CPR 15.4", "calculation": "28 days after service"}},
            "grounding": [{"item": ag["document_id"], "quote": "The quarrymaster", "supports": "trigger_date"}], **extra}


def _propose(ag, body, who="member"):
    return _as_agent(ag["secrets"][who], "POST", "/api/agent/proposals", json=body)


def _made(ag, body=None, who="member") -> dict:
    r = _propose(ag, body or _note(ag), who)
    assert r.status_code == 201, r.text
    return r.json()


def _view(client, pid, who):
    return client.get(f"/api/approvals/{pid}", headers=as_member(who))


def _decide(client, pid, who, action="approve", **body):
    version = body.pop("row_version", None)
    if version is None:
        got = _view(client, pid, who)
        version = got.json()["row_version"] if got.status_code == 200 else 1
    if action == "approve":
        body.setdefault("attest", True)
    return client.post(f"/api/approvals/{pid}/{action}", json={"row_version": version, **body}, headers=as_member(who))


# ── identity: who the agent is, and how far it reaches ──────────────────────

def test_the_manifest_says_who_the_agent_acts_for_and_what_it_may_propose(ag):
    r = _as_agent(ag["secrets"]["member"], "GET", "/api/agent/manifest")
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["protocol"] == "precentis.agent/1" and m["acting_as"]["member_id"] == ag["member"]
    assert {a["kind"] for a in m["actions"]} == set(kinds.KINDS)
    deadline = next(a for a in m["actions"] if a["kind"] == "matter.deadline")
    assert deadline["grounding_required"] and deadline["approved_by"].startswith("a lawyer") and not deadline["bulk_approvable"]
    assert m["vocabularies"]["deadline_kinds"] and "approve its own proposals" in m["never"]


def test_an_agent_key_reaches_only_the_context_and_agent_routes(ag):
    s = ag["secrets"]["member"]
    assert _as_agent(s, "POST", "/api/context/search", json={"query": f"quarrymaster {ag['tag']}"}).status_code == 200
    for method, path in (("GET", "/api/matters"), ("GET", "/api/documents"), ("GET", "/api/agents"), ("GET", "/api/approvals"),
                         ("POST", f"/api/agents/{ag['agent']['agent_id']}/connect"), ("GET", "/api/keys")):
        assert _as_agent(s, method, path).status_code == 403, path


def test_a_persons_own_session_and_other_keys_are_not_an_agent(ag, client):
    r = client.get("/api/agent/manifest", headers=as_member(ag["member"]))
    assert r.status_code == 403 and _code(r) == "not_an_agent_key"
    ctx = client.post("/api/keys", json={"label": "Plain context key", "scopes": ["context"]}, headers=as_member(ag["member"])).json()
    try:
        assert _as_agent(ctx["secret"], "GET", "/api/agent/manifest").status_code == 403
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM api_keys WHERE key_id = %s", (ctx["key_id"],))
            conn.commit()


def test_a_suspended_agent_stops_at_once_and_comes_back_when_resumed(ag, client):
    a = client.get("/api/agents", headers=as_member(ADMIN)).json()["agents"]
    row = next(x for x in a if x["agent_id"] == ag["agent"]["agent_id"])
    r = client.patch(f"/api/agents/{row['agent_id']}", json={"status": "suspended", "row_version": row["row_version"]}, headers=as_member(ADMIN))
    assert r.status_code == 422 and _code(r) == "reason_required"
    r = client.patch(f"/api/agents/{row['agent_id']}", json={"status": "suspended", "reason": "review", "row_version": row["row_version"]},
                     headers=as_member(ADMIN))
    assert r.status_code == 200, r.text
    try:
        s = ag["secrets"]["member"]
        assert _code(_as_agent(s, "GET", "/api/agent/manifest")) == "agent_suspended"
        assert _as_agent(s, "POST", "/api/context/search", json={"query": "quarrymaster"}).status_code == 403
        assert client.post(f"/api/agents/{row['agent_id']}/connect", json={}, headers=as_member(ag["lead"])).status_code == 409
    finally:
        r = client.patch(f"/api/agents/{row['agent_id']}", json={"status": "active", "row_version": r.json()["row_version"]}, headers=as_member(ADMIN))
        assert r.status_code == 200, r.text
    assert _as_agent(ag["secrets"]["member"], "GET", "/api/agent/manifest").status_code == 200


def test_only_an_agent_manager_registers_or_switches_off_agents(ag, client):
    r = client.post("/api/agents", json={"name": "Rogue"}, headers=as_member(ag["member"]))
    assert r.status_code == 403
    r = client.patch(f"/api/agents/{ag['agent']['agent_id']}", json={"status": "suspended", "reason": "x", "row_version": 1}, headers=as_member(ag["lead"]))
    assert r.status_code == 403
    dup = client.post("/api/agents", json={"name": ag["agent"]["name"]}, headers=as_member(ADMIN))
    assert dup.status_code == 409


def test_people_see_active_agents_but_not_which_matters_one_is_limited_to(ag, client):
    mine = client.get("/api/agents", headers=as_member(ag["member"])).json()["agents"]
    row = next(x for x in mine if x["agent_id"] == ag["agent"]["agent_id"])
    assert row["connected"] is True and "matter_ids" not in row
    assert "matter_ids" in next(x for x in client.get("/api/agents", headers=as_member(ADMIN)).json()["agents"] if x["agent_id"] == row["agent_id"])


# ── proposing ───────────────────────────────────────────────────────────────

def test_a_note_proposal_waits_for_the_person_it_acts_for_and_is_on_the_record(ag):
    p = _made(ag)
    assert p["status"] == "pending" and p["kind"] == "matter.note" and p["replayed"] is False
    assert p["reviewer"]["member_id"] == ag["member"] and p["matter"]["matter_id"] == ag["matter_id"]
    with connect() as conn:
        row = conn.execute("""SELECT member_id, detail FROM audit_events WHERE action = 'agent.proposal.create' AND object_id = %s""",
                           (p["proposal_id"],)).fetchone()
        assert conn.execute("SELECT count(*) AS n FROM matter_notes WHERE matter_id = %s AND text = %s",
                            (ag["matter_id"], p["payload"]["text"])).fetchone()["n"] == 0      # nothing changed yet
    assert row["member_id"] == ag["member"] and row["detail"]["agent_id"] == ag["agent"]["agent_id"] and row["detail"]["via_key"]


def test_unknown_and_unallowed_kinds_are_refused(ag):
    r = _propose(ag, {**_note(ag), "kind": "matter.delete"})
    assert r.status_code == 422 and _code(r) == "kind_unknown"
    narrow = ag["register"]("Notes only", allowed_actions=["matter.note"])
    key = ag["connect_for"](narrow["agent_id"], ag["member"])["secret"]
    r = _as_agent(key, "POST", "/api/agent/proposals", json=_deadline_body(ag))
    assert r.status_code == 403 and _code(r) == "kind_not_allowed"
    assert _as_agent(key, "POST", "/api/agent/proposals", json=_note(ag)).status_code == 201


def test_a_matter_the_person_cannot_see_is_answered_exactly_like_one_that_does_not_exist(ag):
    hidden = _propose(ag, _note(ag), who="outsider")
    missing = _propose(ag, {**_note(ag), "matter": "NO-SUCH-0000"}, who="outsider")
    assert hidden.status_code == missing.status_code == 404
    assert hidden.json() == missing.json() and _code(hidden) == "matter_not_found"


def test_a_read_only_person_cannot_have_their_agent_propose(ag):
    r = _propose(ag, _note(ag), who="reader")
    assert r.status_code == 403 and _code(r) == "matter_read_only"


def test_a_bad_payload_names_the_field(ag):
    r = _propose(ag, {**_note(ag), "payload": {"text": ""}})
    assert r.status_code == 422 and r.json()["detail"]["field"] == "payload.text"
    r = _propose(ag, {**_note(ag), "summary": ""})
    assert r.status_code == 422 and r.json()["detail"]["field"] == "summary"


def _unreadable_document(member: str) -> str | None:
    from app.context import permits

    with connect() as conn:
        rows = conn.execute("SELECT document_id FROM documents WHERE archived_at IS NULL AND home_kind = 'matter' ORDER BY document_id LIMIT 400").fetchall()
        for r in rows:
            if not permits.may_read(conn, member, r["document_id"]):
                return r["document_id"]
    return None


def test_a_cited_item_that_is_missing_or_forbidden_gets_the_same_answer(ag):
    hidden = _unreadable_document(ag["member"])
    if not hidden:
        pytest.skip("every document is readable by the test member")
    a = _propose(ag, {**_note(ag, "same words"), "grounding": [{"item": hidden}]})
    b = _propose(ag, {**_note(ag, "same words"), "grounding": [{"item": "DOC-NOSUCHTHING"}]})
    assert a.status_code == b.status_code == 422 and a.json() == b.json() and _code(a) == "grounding_unresolvable"


def test_grounding_is_resolved_to_a_version_and_its_quote_is_checked(ag):
    p = _made(ag, {**_note(ag), "grounding": [{"item": ag["document_id"], "quote": "the  QUARRYMASTER", "supports": "text"},
                                              {"item": ag["mref"] and ag["document_id"], "quote": "words that are not there"}]})
    g = p["grounding"]
    assert g[0]["item_id"] == ag["document_id"] and g[0]["version_number"] and g[0]["quote_found"] is True
    assert g[1]["quote_found"] is False and "quote_not_found" in [w["code"] for w in p["warnings"]]
    bad = _propose(ag, {**_note(ag), "grounding": [{"item": ag["document_id"], "chunk_id": "999999999"}]})
    assert bad.status_code == 422 and bad.json()["detail"]["field"] == "grounding[0].chunk_id"
    bad = _propose(ag, {**_note(ag), "grounding": [{"item": ag["document_id"], "version": "99"}]})
    assert bad.status_code == 422 and bad.json()["detail"]["field"] == "grounding[0].version"
    too_many = _propose(ag, {**_note(ag), "grounding": [{"item": ag["document_id"]}] * 51})
    assert too_many.status_code == 422


def test_a_deadline_or_a_draft_must_cite_its_sources(ag):
    r = _propose(ag, {**_deadline_body(ag), "grounding": []})
    assert r.status_code == 422 and _code(r) == "grounding_required"


def test_the_same_idempotency_key_gives_the_same_proposal_and_a_different_request_is_refused(ag):
    key = f"run-{uuid.uuid4().hex}"
    body = _note(ag, idempotency_key=key)
    first = _made(ag, body)
    again = _propose(ag, body)
    assert again.status_code == 200 and again.json()["proposal_id"] == first["proposal_id"] and again.json()["replayed"] is True
    other = _propose(ag, {**_note(ag), "idempotency_key": key})
    assert other.status_code == 409 and _code(other) == "idempotency_conflict"
    # the same key for another person is theirs alone: no clash, no hint
    theirs = _propose(ag, {**_note(ag), "idempotency_key": key}, who="lead")
    assert theirs.status_code == 201 and theirs.json()["proposal_id"] != first["proposal_id"]


def test_too_many_waiting_proposals_are_refused_with_a_retry_time(ag, monkeypatch):
    monkeypatch.setattr(proposals, "MAX_PENDING_PER_MATTER", 0)
    r = _propose(ag, _note(ag))
    assert r.status_code == 429 and _code(r) == "rate_limited" and r.headers.get("Retry-After") == "3600"


def test_validate_runs_every_check_and_stores_nothing(ag):
    with connect() as conn:
        before = conn.execute("SELECT count(*) AS n FROM agent_proposals").fetchone()["n"]
    r = _as_agent(ag["secrets"]["member"], "POST", "/api/agent/proposals/validate", json=_note(ag))
    assert r.status_code == 200 and r.json()["valid"] is True and r.json()["reviewer"]["member_id"] == ag["member"]
    bad = _as_agent(ag["secrets"]["member"], "POST", "/api/agent/proposals/validate", json={**_note(ag), "payload": {}})
    assert bad.status_code == 422
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM agent_proposals").fetchone()["n"] == before


def test_a_likely_duplicate_is_flagged(ag):
    text = f"Duplicate me {uuid.uuid4().hex}"
    _made(ag, _note(ag, text))
    second = _made(ag, _note(ag, text))
    dup = next(w for w in second["warnings"] if w["code"] == "possible_duplicate")
    assert dup["existing"][0]["kind"] == "proposal"


def test_a_closed_matter_takes_no_proposals(ag):
    with connect() as conn:
        status = conn.execute("SELECT status FROM matters WHERE matter_id = %s", (ag["matter_id"],)).fetchone()["status"]
        conn.execute("UPDATE matters SET status = 'Closed' WHERE matter_id = %s", (ag["matter_id"],))
        conn.commit()
    try:
        from app import access

        with connect() as conn:
            frozen = access.matter_frozen(conn, ag["matter_id"])
        r = _propose(ag, _note(ag))
        if frozen:
            assert r.status_code == 409 and _code(r) == "matter_closed"
        else:
            assert r.status_code == 201            # the firm lets closed matters be changed
    finally:
        with connect() as conn:
            conn.execute("UPDATE matters SET status = %s WHERE matter_id = %s", (status, ag["matter_id"]))
            conn.commit()


# ── bounds: matters an agent may not touch, read or write ───────────────────

def test_a_matter_closed_to_agents_is_invisible_to_every_key_but_not_to_the_person(ag, client):
    s = ag["secrets"]["member"]
    q = {"query": f"quarrymaster {ag['tag']}"}
    assert _as_agent(s, "POST", "/api/context/search", json=q).json()["items"]
    with connect() as conn:
        conn.execute("UPDATE matters SET agents_allowed = false WHERE matter_id = %s", (ag["matter_id"],))
        conn.commit()
    try:
        assert _as_agent(s, "POST", "/api/context/search", json=q).json()["items"] == []
        assert _as_agent(s, "GET", f"/api/context/items/{ag['document_id']}").status_code == 404
        assert _as_agent(s, "GET", f"/api/context/matters/{ag['matter_id']}/summary").status_code == 404
        assert ag["matter_id"] not in [m["matter_id"] for m in _as_agent(s, "GET", "/api/context/matters", params={"limit": 50}).json()["matters"]]
        r = _propose(ag, _note(ag))
        assert r.status_code == 404 and _code(r) == "matter_not_found"
        assert client.post("/api/context/search", json=q, headers=as_member(ag["member"])).json()["items"]      # the person still sees it
    finally:
        with connect() as conn:
            conn.execute("UPDATE matters SET agents_allowed = true WHERE matter_id = %s", (ag["matter_id"],))
            conn.commit()


def test_an_agent_limited_to_other_matters_cannot_read_or_propose_here(ag, client):
    with connect() as conn:
        other = conn.execute("SELECT matter_id FROM matters WHERE matter_id <> %s AND firm_id = current_firm_id() LIMIT 1", (ag["matter_id"],)).fetchone()
    limited = ag["register"]("Limited", allowed_actions=["matter.note"], matter_ids=[other["matter_id"]])
    key = ag["connect_for"](limited["agent_id"], ag["member"])["secret"]
    assert _as_agent(key, "POST", "/api/context/search", json={"query": f"quarrymaster {ag['tag']}"}).json()["items"] == []
    assert _as_agent(key, "GET", f"/api/context/items/{ag['document_id']}").status_code == 404
    assert _as_agent(key, "POST", "/api/agent/proposals", json=_note(ag)).status_code == 404
    assert _as_agent(key, "GET", "/api/agent/manifest").json()["agent"]["limited_to_matters"] is True


# ── deciding ────────────────────────────────────────────────────────────────

def test_the_reviewer_sees_it_and_nobody_outside_the_matter_learns_it_exists(ag, client):
    p = _made(ag)
    mine = client.get("/api/approvals", headers=as_member(ag["member"])).json()
    row = next(x for x in mine["proposals"] if x["proposal_id"] == p["proposal_id"])
    assert row["assigned_to_me"] and row["may_decide"] and row["agent"]["agent_id"] == ag["agent"]["agent_id"]
    assert row["on_behalf_of"]["member_id"] == ag["member"] and mine["waiting_for_me"] >= 1
    assert client.get("/api/approvals/count", headers=as_member(ag["member"])).json()["waiting_for_me"] >= 1
    theirs = client.get("/api/approvals", headers=as_member(ag["outsider"])).json()["proposals"]
    assert p["proposal_id"] not in [x["proposal_id"] for x in theirs]
    hidden, missing = _view(client, p["proposal_id"], ag["outsider"]), _view(client, "PROP-000000000000", ag["outsider"])
    assert hidden.status_code == missing.status_code == 404 and hidden.json() == missing.json()
    assert _decide(client, p["proposal_id"], ag["outsider"], row_version=1).json() == missing.json()


def test_a_read_only_colleague_may_look_but_not_decide(ag, client):
    p = _made(ag)
    v = _view(client, p["proposal_id"], ag["reader"])
    assert v.status_code == 200 and v.json()["may_decide"] is False
    r = _decide(client, p["proposal_id"], ag["reader"])
    assert r.status_code == 403 and _code(r) == "not_a_reviewer"


def test_approving_needs_an_attestation_and_a_person_not_a_key(ag, client):
    p = _made(ag)
    r = _decide(client, p["proposal_id"], ag["member"], attest=False)
    assert r.status_code == 422 and _code(r) == "attest_required"
    full = client.post("/api/keys", json={"label": "Everything key", "scopes": ["full"]}, headers=as_member(ag["member"])).json()
    try:
        with _signed_in() as web:
            r = web.post(f"/api/approvals/{p['proposal_id']}/approve", json={"row_version": p["row_version"], "attest": True},
                         headers={"X-Api-Key": full["secret"]})
        assert r.status_code == 403 and _code(r) == "key_not_allowed"
        assert _as_agent(ag["secrets"]["member"], "POST", f"/api/approvals/{p['proposal_id']}/approve",
                         json={"row_version": p["row_version"], "attest": True}).status_code == 403
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM api_keys WHERE key_id = %s", (full["key_id"],))
            conn.commit()


def test_approval_makes_the_change_as_the_approver_and_the_record_says_it_came_from_the_agent(ag, client):
    p = _made(ag)
    r = _decide(client, p["proposal_id"], ag["member"], sources_opened=["DOC-NOT-CITED"])
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "applied" and done["result"]["note_id"] and done["decision"]["by"]["member_id"] == ag["member"]
    with connect() as conn:
        note = conn.execute("SELECT author_member_id, via_proposal, text FROM matter_notes WHERE note_id = %s", (done["result"]["note_id"],)).fetchone()
        trail = conn.execute("""SELECT action, member_id, detail FROM audit_events WHERE object_id IN (%s, %s) ORDER BY seq""",
                             (p["proposal_id"], ag["matter_id"])).fetchall()
        stored = conn.execute("SELECT sources_opened, attested FROM agent_proposals WHERE proposal_id = %s", (p["proposal_id"],)).fetchone()
    assert note["author_member_id"] == ag["member"] and note["via_proposal"] == p["proposal_id"] and note["text"] == p["payload"]["text"]
    approve = [t for t in trail if t["action"] == "agent.proposal.approve"][-1]
    assert approve["detail"]["agent_id"] == ag["agent"]["agent_id"] and approve["detail"]["on_behalf_of"] == ag["member"]
    assert any(t["action"] == "matter.note.add" and t["member_id"] == ag["member"] for t in trail)
    assert stored["attested"] is True and stored["sources_opened"] == []          # only cited items are kept
    seen = _as_agent(ag["secrets"]["member"], "GET", f"/api/agent/proposals/{p['proposal_id']}").json()
    assert seen["status"] == "applied" and seen["decision"]["by"]["member_id"] == ag["member"]


def test_the_approver_may_edit_before_approving_and_both_versions_are_kept(ag, client):
    p = _made(ag)
    r = _decide(client, p["proposal_id"], ag["member"], changes={"text": "Edited by the reviewer", "pinned": True})
    assert r.status_code == 200, r.text
    d = r.json()["decision"]
    assert d["applied_payload"] == {"text": "Edited by the reviewer", "pinned": True} and d["edited_fields"] == ["pinned", "text"]
    assert r.json()["payload"]["text"] == p["payload"]["text"]
    bad = _made(ag)
    r = _decide(client, bad["proposal_id"], ag["member"], changes={"text": ""})
    assert r.status_code == 422 and _view(client, bad["proposal_id"], ag["member"]).json()["status"] == "pending"


def test_nobody_decides_twice_and_a_stale_page_is_refused(ag, client):
    p = _made(ag)
    stale = _decide(client, p["proposal_id"], ag["member"], row_version=p["row_version"] + 5)
    assert stale.status_code == 409 and _code(stale) == "stale_version"
    assert _decide(client, p["proposal_id"], ag["member"]).status_code == 200
    again = _decide(client, p["proposal_id"], ag["lead"], row_version=p["row_version"])
    assert again.status_code == 409 and _code(again) == "not_pending"


def test_rejecting_and_sending_back_need_a_reason_and_the_agent_can_revise(ag, client):
    p = _made(ag)
    r = _decide(client, p["proposal_id"], ag["member"], "reject")
    assert r.status_code == 422 and _code(r) == "reason_required"
    r = _decide(client, p["proposal_id"], ag["member"], "reject", reason_code="other")
    assert r.status_code == 422                                                  # "other" needs words
    r = _decide(client, p["proposal_id"], ag["member"], "reject", reason_code="not_needed")
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["decision"]["reason_code"] == "not_needed"
    assert _decide(client, p["proposal_id"], ag["member"], row_version=r.json()["row_version"]).status_code == 409
    q = _made(ag)
    assert _decide(client, q["proposal_id"], ag["member"], "send-back", reason_code="wrong_facts").status_code == 422
    r = _decide(client, q["proposal_id"], ag["member"], "send-back", reason_code="wrong_facts", note="The hearing moved to May")
    assert r.status_code == 200 and r.json()["status"] == "changes_requested"
    seen = _as_agent(ag["secrets"]["member"], "GET", f"/api/agent/proposals/{q['proposal_id']}").json()
    assert seen["decision"]["note"] == "The hearing moved to May"
    revised = _propose(ag, _note(ag, revises=q["proposal_id"]))
    assert revised.status_code == 201 and revised.json()["revises"] == q["proposal_id"]
    assert _propose(ag, _note(ag, revises=revised.json()["proposal_id"])).status_code == 422     # only a sent-back or rejected one


def test_the_agent_can_withdraw_a_waiting_proposal_only(ag, client):
    p = _made(ag)
    w = _as_agent(ag["secrets"]["member"], "POST", f"/api/agent/proposals/{p['proposal_id']}/withdraw")
    assert w.status_code == 200 and w.json()["status"] == "withdrawn"
    assert _as_agent(ag["secrets"]["member"], "POST", f"/api/agent/proposals/{p['proposal_id']}/withdraw").status_code == 409
    assert _decide(client, p["proposal_id"], ag["member"]).status_code == 409
    other = _made(ag, who="lead")
    assert _as_agent(ag["secrets"]["member"], "POST", f"/api/agent/proposals/{other['proposal_id']}/withdraw").status_code == 404


def test_an_expired_proposal_cannot_be_approved(ag, client):
    p = _made(ag)
    with connect() as conn:
        conn.execute("UPDATE agent_proposals SET expires_at = now() - interval '1 minute' WHERE proposal_id = %s", (p["proposal_id"],))
        conn.commit()
    r = _decide(client, p["proposal_id"], ag["member"], row_version=p["row_version"])
    assert r.status_code == 409 and _code(r) == "expired"
    assert _as_agent(ag["secrets"]["member"], "GET", f"/api/agent/proposals/{p['proposal_id']}").json()["status"] == "expired"


def test_a_suspended_agents_proposal_cannot_be_approved_but_can_be_rejected(ag, client):
    p, q = _made(ag), _made(ag)
    row = next(x for x in client.get("/api/agents", headers=as_member(ADMIN)).json()["agents"] if x["agent_id"] == ag["agent"]["agent_id"])
    s = client.patch(f"/api/agents/{row['agent_id']}", json={"status": "suspended", "reason": "audit", "row_version": row["row_version"]}, headers=as_member(ADMIN))
    try:
        r = _decide(client, p["proposal_id"], ag["member"])
        assert r.status_code == 409 and _code(r) == "agent_suspended"
        assert _decide(client, q["proposal_id"], ag["member"], "reject", reason_code="out_of_scope").status_code == 200
    finally:
        client.patch(f"/api/agents/{row['agent_id']}", json={"status": "active", "row_version": s.json()["row_version"]}, headers=as_member(ADMIN))


def test_when_the_person_loses_the_matter_their_agents_proposal_cannot_be_approved_and_the_agent_loses_it_too(ag, client):
    p = _made(ag)
    mid = ag["matter_id"]
    with connect() as conn:
        risk = conn.execute("""SELECT DISTINCT mr.member_id FROM member_roles mr JOIN role_permissions rp USING (firm_id, role_key)
                                JOIN members m USING (member_id) WHERE rp.permission = 'walls.manage' AND m.active ORDER BY 1 LIMIT 1""").fetchone()
    if not risk:
        pytest.skip("nobody may screen people off matters")
    screened = client.post(f"/api/access/matters/{mid}/screens", json={"member_id": ag["member"], "reason": "agent test"}, headers=as_member(risk["member_id"]))
    assert screened.status_code == 201, screened.text
    try:
        r = _decide(client, p["proposal_id"], ag["lead"])
        assert r.status_code == 409 and _code(r) == "proposer_lost_access"
        assert _as_agent(ag["secrets"]["member"], "GET", f"/api/agent/proposals/{p['proposal_id']}").status_code == 404
    finally:
        lifted = client.delete(f"/api/access/matters/{mid}/screens/{ag['member']}", headers=as_member(risk["member_id"]))
        assert lifted.status_code in (202, 204), lifted.text
        if lifted.status_code == 202:
            with connect() as conn:
                conn.execute("DELETE FROM matter_screens WHERE matter_id = %s AND member_id = %s", (mid, ag["member"]))
                conn.commit()


def test_a_deadline_is_approved_by_a_lawyer_and_still_needs_a_second_lawyer_to_confirm_it(ag, client):
    p = _made(ag, _deadline_body(ag))
    assert p["reviewer"]["member_id"] == ag["member"]                       # a fee earner is a lawyer here
    if ag["staff"]:
        r = _decide(client, p["proposal_id"], ag["staff"])
        assert r.status_code == 403 and _code(r) == "not_a_reviewer"
    r = _decide(client, p["proposal_id"], ag["lead"])                         # the lead manages the matter
    assert r.status_code == 200 and r.json()["status"] == "applied", r.text
    assert r.json()["result"]["needs_confirmation"] is True
    with connect() as conn:
        d = conn.execute("SELECT created_by_member_id, via_proposal, notes, confirmed_at FROM court_deadlines WHERE deadline_id = %s",
                         (r.json()["result"]["deadline_id"],)).fetchone()
    assert d["created_by_member_id"] == ag["lead"] and d["via_proposal"] == p["proposal_id"] and d["confirmed_at"] is None
    assert "CPR 15.4" in d["notes"] and "28 days after service" in d["notes"]
    own = client.post(f"/api/calendar/deadlines/{r.json()['result']['deadline_id']}/confirm", headers=as_member(ag["lead"]))
    assert own.status_code in (403, 404)                                      # not by the lawyer who approved it


def test_a_deadline_proposal_expires_before_its_due_date(ag):
    p = _made(ag, {**_deadline_body(ag), "payload": {**_deadline_body(ag)["payload"], "due_date": "2026-01-02"}})
    assert "past_due" in [w["code"] for w in p["warnings"]]


def test_a_draft_is_filed_as_a_new_draft_word_document_by_the_approver(ag, client):
    title = f"Advice on slate supply {uuid.uuid4().hex[:6]}"
    body = {"kind": "document.draft", "matter": ag["mref"], "summary": "First draft of advice",
            "payload": {"title": title, "text": "# Advice\n\nThe **quarrymaster** must deliver before the spring tides.\n\n- point one"},
            "grounding": [{"item": ag["document_id"]}]}
    nowhere = _propose(ag, {**body, "payload": {**body["payload"], "folder": "No/Such/Folder"}})
    assert nowhere.status_code == 422 and nowhere.json()["detail"]["field"] == "payload.folder"
    p = _made(ag, body)
    r = _decide(client, p["proposal_id"], ag["lead"])
    assert r.status_code == 200 and r.json()["status"] == "applied", r.text
    doc_id = r.json()["result"]["document_id"]
    with connect() as conn:
        d = conn.execute("SELECT title, status, via_proposal, mime_type, body FROM documents WHERE document_id = %s", (doc_id,)).fetchone()
    assert d["status"] == "Draft" and d["via_proposal"] == p["proposal_id"] and "quarrymaster" in (d["body"] or "").lower()
    assert d["title"].startswith("Advice on slate supply")


def test_an_approver_who_cannot_read_a_cited_item_cannot_approve(ag, client):
    from app.context import permits

    with connect() as conn:
        rows = conn.execute("SELECT document_id FROM documents WHERE archived_at IS NULL AND home_kind = 'matter' ORDER BY document_id LIMIT 600").fetchall()
        doc = next((r["document_id"] for r in rows if permits.may_read(conn, ag["member"], r["document_id"])
                    and not permits.may_read(conn, ag["lead"], r["document_id"])), None)
    if not doc:
        pytest.skip("no document the member can read and the lead cannot")
    p = _made(ag, {**_note(ag), "grounding": [{"item": doc}]})
    v = _view(client, p["proposal_id"], ag["lead"]).json()
    assert v["grounding_complete"] is False and v["grounding"] == []
    r = _decide(client, p["proposal_id"], ag["lead"])
    assert r.status_code == 409 and _code(r) == "grounding_unreadable"
    assert _decide(client, p["proposal_id"], ag["member"]).status_code == 200


def test_cited_items_show_their_authority_and_whether_they_are_stale_or_from_another_matter(ag, client):
    p = _made(ag, {**_note(ag), "grounding": [{"item": ag["document_id"]}]})
    g = _view(client, p["proposal_id"], ag["member"]).json()["grounding"][0]
    assert g["stale"] is False and g["other_matter"] is False and g["other_client"] is False and "authority" in g


def test_low_risk_proposals_can_be_approved_together_but_not_deadlines(ag, client):
    a, b, c = _made(ag), _made(ag), _made(ag, _deadline_body(ag))
    items = [{"proposal_id": x["proposal_id"], "row_version": x["row_version"]} for x in (a, b, c)]
    r = client.post("/api/approvals/bulk-approve", json={"items": items}, headers=as_member(ag["member"]))
    assert r.status_code == 422 and _code(r) == "attest_required"
    r = client.post("/api/approvals/bulk-approve", json={"items": items, "attest": True}, headers=as_member(ag["member"]))
    got = {x["proposal_id"]: x for x in r.json()["results"]}
    assert got[a["proposal_id"]]["status"] == got[b["proposal_id"]]["status"] == "applied"
    assert got[c["proposal_id"]]["status"] == "refused" and got[c["proposal_id"]]["error"]["code"] == "bulk_kind_not_allowed"


def test_the_agent_learns_how_its_proposals_were_decided(ag):
    fb = _as_agent(ag["secrets"]["member"], "GET", "/api/agent/feedback").json()
    assert fb["total"] >= 5 and fb["by_status"].get("applied") and fb["by_reason"].get("not_needed")
    assert fb["edited_fields"].get("text") and 0 < fb["approval_rate"] <= 1


def test_a_change_is_never_made_by_nobody(ag):
    p = _made(ag)
    with connect() as conn:
        row = conn.execute("SELECT * FROM agent_proposals WHERE proposal_id = %s", (p["proposal_id"],)).fetchone()
        with pytest.raises(Exception) as exc:
            proposals._apply(conn, None, row, row["payload"])
    assert getattr(exc.value, "code", "") == "apply_failed"


def test_the_matter_workspace_tells_the_agent_what_is_already_there(ag):
    w = _as_agent(ag["secrets"]["member"], "GET", f"/api/agent/matters/{ag['mref']}/workspace").json()
    assert w["may_propose"] is True and isinstance(w["folders"], list) and w["your_pending_proposals"]
    r = _as_agent(ag["secrets"]["reader"], "GET", f"/api/agent/matters/{ag['mref']}/workspace").json()
    assert r["may_propose"] is False and r["why_not"]
    assert _as_agent(ag["secrets"]["outsider"], "GET", f"/api/agent/matters/{ag['mref']}/workspace").status_code == 404


# ── events ──────────────────────────────────────────────────────────────────

def test_events_show_changes_on_the_persons_matters_and_never_reading_or_other_peoples_proposals(ag, client):
    s = ag["secrets"]["member"]
    start = _as_agent(s, "GET", "/api/agent/events", params={"after": "now"}).json()
    assert start["events"] == [] and start["next_after"] >= 0
    mine = _made(ag)
    _made(ag, who="lead")                                                   # the lead's own proposal: not mine to see
    _decide(client, mine["proposal_id"], ag["member"])
    client.get(f"/api/documents/{ag['document_id']}", headers=as_member(ag["member"]))   # a read: never an event
    got = _as_agent(s, "GET", "/api/agent/events", params={"after": start["next_after"]}).json()
    actions = [e["action"] for e in got["events"]]
    assert "agent.proposal.create" in actions and "agent.proposal.approve" in actions and "matter.note.add" in actions
    assert not any(a.startswith(("document.view", "context.", "mcp.", "access.")) for a in actions)
    assert all(e["matter_id"] for e in got["events"])
    created = [e for e in got["events"] if e["action"] == "agent.proposal.create"]
    assert [e["object_id"] for e in created] == [mine["proposal_id"]]
    seqs = [e["seq"] for e in got["events"]]
    assert seqs == sorted(seqs) and got["next_after"] >= seqs[-1]
    again = _as_agent(s, "GET", "/api/agent/events", params={"after": got["next_after"]}).json()
    assert not set(seqs) & {e["seq"] for e in again["events"]}


def test_events_page_by_cursor_without_repeats(ag):
    s = ag["secrets"]["member"]
    page = _as_agent(s, "GET", "/api/agent/events", params={"after": 0, "limit": 3}).json()
    assert len(page["events"]) <= 3
    if page["has_more"]:
        nxt = _as_agent(s, "GET", "/api/agent/events", params={"after": page["next_after"], "limit": 3}).json()
        assert min(e["seq"] for e in nxt["events"]) > max(e["seq"] for e in page["events"])
    assert _as_agent(s, "GET", "/api/agent/events", params={"after": "-1"}).status_code == 422


def test_the_outsiders_agent_sees_no_events_from_this_matter(ag):
    got = _as_agent(ag["secrets"]["outsider"], "GET", "/api/agent/events", params={"after": 0, "matter": ag["mref"]})
    assert got.status_code == 404                                            # the matter does not exist for them
    every = _as_agent(ag["secrets"]["outsider"], "GET", "/api/agent/events", params={"after": 0, "limit": 200}).json()
    assert ag["matter_id"] not in {e["matter_id"] for e in every["events"]}


# ── MCP ─────────────────────────────────────────────────────────────────────

def _rpc(secret, method, params=None):
    return _as_agent(secret, "POST", "/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, **({"params": params} if params else {})})


def test_mcp_offers_the_agent_its_tools_and_proposes_through_them(ag):
    s = ag["secrets"]["member"]
    listed = _rpc(s, "tools/list")
    if listed.status_code == 404:
        pytest.skip("MCP is switched off")
    names = {t["name"] for t in listed.json()["result"]["tools"]}
    assert {"search_context", "propose_note", "propose_deadline", "get_manifest", "list_events"} <= names
    assert "search" in names and "fetch" in names            # the plain names, answered within the agent's bounds (plan 36)
    r = _rpc(s, "tools/call", {"name": "propose_note", "arguments": {"matter": ag["mref"], "summary": "Via MCP", "payload": {"text": "From MCP"}}})
    res = r.json()["result"]
    assert res["isError"] is False and res["structuredContent"]["status"] == "pending"
    pid = res["structuredContent"]["proposal_id"]
    got = _rpc(s, "tools/call", {"name": "get_proposal", "arguments": {"proposal_id": pid}}).json()["result"]
    assert got["structuredContent"]["proposal_id"] == pid
    found = _rpc(s, "tools/call", {"name": "search", "arguments": {"query": f"quarrymaster {ag['tag']}"}}).json()["result"]
    assert found["isError"] is False and found["structuredContent"]["items"]
    read = _rpc(s, "tools/call", {"name": "fetch", "arguments": {"document": ag["document_id"]}}).json()["result"]
    assert read["isError"] is False and "quarrymaster" in read["content"][0]["text"].lower()
    bad = _rpc(s, "tools/call", {"name": "propose_note", "arguments": {"matter": "NO-SUCH-1", "summary": "x", "payload": {"text": "y"}}}).json()["result"]
    assert bad["isError"] is True and bad["structuredContent"]["error"]["code"] == "matter_not_found"


# ── retiring, and other firms ───────────────────────────────────────────────

def test_retiring_an_agent_withdraws_its_waiting_proposals_and_revokes_its_keys(ag, client):
    a = ag["register"]("Retiring", allowed_actions=["matter.note"])
    key = ag["connect_for"](a["agent_id"], ag["member"])["secret"]
    p = _as_agent(key, "POST", "/api/agent/proposals", json=_note(ag)).json()
    r = client.patch(f"/api/agents/{a['agent_id']}", json={"status": "retired", "reason": "replaced", "row_version": a["row_version"]}, headers=as_member(ADMIN))
    assert r.status_code == 200
    assert _as_agent(key, "GET", "/api/agent/manifest").status_code == 401
    assert _view(client, p["proposal_id"], ag["member"]).json()["status"] == "withdrawn"
    again = client.patch(f"/api/agents/{a['agent_id']}", json={"status": "active", "row_version": r.json()["row_version"]}, headers=as_member(ADMIN))
    assert again.status_code == 409


@rls_only
def test_another_firms_proposals_and_agents_do_not_exist_here(ag, client, other_firm):  # noqa: F811
    from app.db.firm_context import use_firm

    fid = other_firm["firm_id"]
    with use_firm(fid), connect("system", fallback_firm=fid) as conn:
        conn.execute("""INSERT INTO agents (agent_id, firm_id, name, allowed_actions) VALUES (%s, %s, %s, ARRAY['matter.note'])""",
                     (f"AGT-ISO{other_firm['tag'].upper()}", fid, f"Iso agent {other_firm['tag']}"))
        conn.execute("""INSERT INTO agent_proposals (proposal_id, firm_id, agent_id, on_behalf_of, matter_id, kind, payload, summary, request_hash, expires_at)
                        VALUES (%s, %s, %s, %s, %s, 'matter.note', '{"text": "iso"}', 'iso', 'x', now() + interval '1 day')""",
                     (f"PROP-ISO{other_firm['tag'].upper()}", fid, f"AGT-ISO{other_firm['tag'].upper()}", other_firm["admin"], other_firm["matter"]))
        conn.commit()
    try:
        pid = f"PROP-ISO{other_firm['tag'].upper()}"
        assert _view(client, pid, ADMIN).status_code == 404
        assert pid not in [x["proposal_id"] for x in client.get("/api/approvals", params={"status": "all"}, headers=as_member(ADMIN)).json()["proposals"]]
        assert f"AGT-ISO{other_firm['tag'].upper()}" not in [a["agent_id"] for a in client.get("/api/agents", headers=as_member(ADMIN)).json()["agents"]]
        r = _propose(ag, {**_note(ag), "matter": other_firm["matter"]})
        assert r.status_code == 404 and _code(r) == "matter_not_found"
        assert _as_agent(ag["secrets"]["member"], "GET", f"/api/agent/proposals/{pid}").status_code == 404
    finally:
        with use_firm(fid), connect("system", fallback_firm=fid) as conn:
            conn.execute("DELETE FROM agent_proposals WHERE firm_id = %s", (fid,))
            conn.execute("DELETE FROM agents WHERE firm_id = %s", (fid,))
            conn.commit()


def test_a_matter_manager_closes_the_matter_to_agents_with_a_reason_and_waiting_proposals_are_withdrawn(ag, client):
    mid = ag["matter_id"]
    p = _made(ag)
    got = client.get(f"/api/agents/matters/{mid}", headers=as_member(ag["lead"])).json()
    assert got["agents_allowed"] is True and got["may_change"] is True and got["pending_proposals"] >= 1
    assert client.get(f"/api/agents/matters/{mid}", headers=as_member(ag["member"])).json()["may_change"] is False
    hidden, missing = (client.get(f"/api/agents/matters/{x}", headers=as_member(ag["outsider"])) for x in (mid, "MTR-NOPE-0000"))
    assert hidden.status_code == missing.status_code == 404 and hidden.json() == missing.json()
    assert client.put(f"/api/agents/matters/{mid}", json={"allowed": False, "reason": "x"}, headers=as_member(ag["member"])).status_code == 403
    r = client.put(f"/api/agents/matters/{mid}", json={"allowed": False}, headers=as_member(ag["lead"]))
    assert r.status_code == 422 and _code(r) == "reason_required"
    r = client.put(f"/api/agents/matters/{mid}", json={"allowed": False, "reason": "Client guidelines forbid AI"}, headers=as_member(ag["lead"]))
    try:
        assert r.status_code == 200 and r.json()["agents_allowed"] is False and r.json()["pending_proposals"] == 0
        assert _view(client, p["proposal_id"], ag["member"]).json()["status"] == "withdrawn"
        assert _propose(ag, _note(ag)).status_code == 404
        with connect() as conn:
            row = conn.execute("SELECT detail FROM audit_events WHERE action = 'matter.agents_allowed' AND object_id = %s ORDER BY seq DESC LIMIT 1", (mid,)).fetchone()
        assert row["detail"]["reason"] == "Client guidelines forbid AI" and row["detail"]["proposals_withdrawn"] >= 1
    finally:
        r = client.put(f"/api/agents/matters/{mid}", json={"allowed": True}, headers=as_member(ag["lead"]))
        assert r.status_code == 200 and r.json()["agents_allowed"] is True


# ── plan 35: development sign-in reads a key that is sent; no agent routes on the owner login ──────────────

def test_with_sign_in_off_a_sent_key_is_checked_exactly_as_in_production(ag, client):
    assert settings.auth_enabled is False
    plain = TestClient(app)                                                       # no X-Member-Id at all
    key = ag["secrets"]["member"]
    m = plain.get("/api/agent/manifest", headers={"X-Api-Key": key})
    assert m.status_code == 200 and m.json()["acting_as"]["member_id"] == ag["member"]
    assert plain.get("/api/matters", headers={"X-Api-Key": key}).status_code == 403          # scope still applies
    assert plain.get("/api/agent/manifest", headers={"Authorization": f"Bearer {key}"}).status_code == 200
    same = plain.get("/api/agent/manifest", headers={"X-Api-Key": key, "X-Member-Id": ag["member"]})
    assert same.status_code == 200
    other = plain.get("/api/agent/manifest", headers={"X-Api-Key": key, "X-Member-Id": ag["lead"]})
    assert other.status_code == 403                                                          # two different people
    assert plain.get("/api/agent/manifest", headers={"X-Api-Key": "prc_not_a_real_key"}).status_code == 401
    # no key: the development header works as before
    assert client.get("/api/agents", headers=as_member(ag["member"])).status_code == 200


def test_with_sign_in_off_a_revoked_agent_key_stops(ag, client):
    made = ag["connect_for"](ag["agent"]["agent_id"], ag["reader"])
    plain = TestClient(app)
    assert plain.get("/api/agent/manifest", headers={"X-Api-Key": made["secret"]}).status_code == 200
    assert client.delete(f"/api/keys/{made['key_id']}", headers=as_member(ag["reader"])).status_code in (200, 204)
    assert plain.get("/api/agent/manifest", headers={"X-Api-Key": made["secret"]}).status_code == 401


def test_agent_routes_refuse_a_server_on_the_owner_login(ag, client, monkeypatch):
    from app.agents import runtime

    monkeypatch.setattr(runtime, "_ISOLATED", False)
    for r in (_as_agent(ag["secrets"]["member"], "GET", "/api/agent/manifest"),
              client.get("/api/approvals", headers=as_member(ag["member"])),
              client.get("/api/agents", headers=as_member(ADMIN)),
              _as_agent(ag["secrets"]["member"], "POST", "/api/context/search", json={"query": "quarrymaster"})):
        assert r.status_code == 503 and _code(r) == "owner_login", r.text
    # a person's own search is not an agent's and still works
    assert client.post("/api/context/search", json={"query": "quarrymaster"}, headers=as_member(ag["member"])).status_code == 200


def test_the_request_login_used_by_the_tests_is_held_to_row_level_security():
    from app.agents import runtime

    runtime._ISOLATED = None
    assert runtime.request_login_isolated() is (bool(settings.app_database_url))


def test_a_quote_taken_from_the_cited_passage_counts_even_when_the_stored_body_differs(ag):
    """PDF and spreadsheet text can differ from the stored body (bullets, spacing): plan 35 B4 found one such quote."""
    with connect() as conn:
        chunk = conn.execute("SELECT chunk_id::text AS id FROM chunks WHERE document_id = %s ORDER BY chunk_index LIMIT 1", (ag["document_id"],)).fetchone()
        conn.execute("UPDATE chunks SET text = text || ' • Bullet only in the passage •' WHERE chunk_id::text = %s", (chunk["id"],))
        conn.commit()
    try:
        p = _made(ag, {**_note(ag), "grounding": [{"item": ag["document_id"], "chunk_id": chunk["id"], "quote": "• Bullet only in the passage •"}]})
        assert p["grounding"][0]["quote_found"] is True
        q = _made(ag, {**_note(ag), "grounding": [{"item": ag["document_id"], "quote": "• Bullet only in the passage •"}]})
        assert q["grounding"][0]["quote_found"] is False                                 # without the passage, only the body counts
    finally:
        with connect() as conn:
            conn.execute("UPDATE chunks SET text = replace(text, ' • Bullet only in the passage •', '') WHERE chunk_id::text = %s", (chunk["id"],))
            conn.commit()


def test_plain_search_and_fetch_respect_a_matter_closed_to_agents(ag, client):
    s = ag["secrets"]["member"]
    if _rpc(s, "tools/list").status_code == 404:
        pytest.skip("MCP is switched off")
    r = client.put(f"/api/agents/matters/{ag['matter_id']}", json={"allowed": False, "reason": "client guidelines"}, headers=as_member(ag["lead"]))
    assert r.status_code == 200, r.text
    try:
        found = _rpc(s, "tools/call", {"name": "search", "arguments": {"query": f"quarrymaster {ag['tag']}"}}).json()["result"]
        assert not any(i["matter"]["matter_id"] == ag["matter_id"] for i in (found.get("structuredContent") or {}).get("items", []))
        read = _rpc(s, "tools/call", {"name": "fetch", "arguments": {"document": ag["document_id"]}}).json()["result"]
        assert read["isError"] is True
    finally:
        client.put(f"/api/agents/matters/{ag['matter_id']}", json={"allowed": True}, headers=as_member(ag["lead"]))
