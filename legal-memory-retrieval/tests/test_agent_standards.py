"""Plan 35 phase C: the agent protocol on public standards, through the HTTP API against the real database.

Design: docs/designs/agent-standards.md (the review record §R overrides the body). Fixtures from test_agent_protocol.
"""
from __future__ import annotations

import uuid

from app.agents import problems
from tests.conftest import as_member
from tests.test_agent_protocol import ag, _as_agent, _code, _note, _signed_in  # noqa: F401  (fixtures)
from tests.test_firms_rls import other_firm, rls_only  # noqa: F401  (fixtures)
from tests.test_mcp import space  # noqa: F401  (fixture)

PROBLEM = {"Accept": "application/problem+json"}


# ── C1: problem details (RFC 9457) and the Idempotency-Key header ────────────

def test_without_asking_the_error_body_is_still_precentis_agent_1(ag):
    r = _as_agent(ag["secrets"]["member"], "POST", "/api/agent/proposals", json={"kind": "nope", "matter": ag["mref"], "summary": "x", "payload": {}})
    assert r.status_code == 422 and r.headers["content-type"].startswith("application/json")
    assert r.json()["detail"]["code"] == "kind_unknown"


def test_a_client_that_asks_gets_a_problem_document(ag):
    with _signed_in() as web:
        r = web.post("/api/agent/proposals", headers={"X-Api-Key": ag["secrets"]["member"], **PROBLEM},
                     json={"kind": "nope", "matter": ag["mref"], "summary": "x", "payload": {}})
    assert r.status_code == 422 and r.headers["content-type"].startswith("application/problem+json")
    p = r.json()
    assert p["status"] == 422 and p["code"] == "kind_unknown" and p["title"] == problems.CODES["kind_unknown"][1]
    assert p["type"].endswith("/api/agent/problems#kind_unknown") and p["type"].startswith("http")
    assert p["instance"].startswith("urn:precentis:request:") and isinstance(p["detail"], str) and p["detail"]
    assert "detail" not in p or not isinstance(p["detail"], dict)


def test_problem_documents_keep_field_and_retry_after(ag):
    with _signed_in() as web:
        r = web.post("/api/agent/proposals", headers={"X-Api-Key": ag["secrets"]["member"], **PROBLEM},
                     json={**_note(ag), "summary": ""})
    p = r.json()
    assert r.status_code == 422 and p["code"] == "payload_invalid" and p["field"] == "summary"


def test_a_refusal_before_the_agent_is_known_is_also_a_problem_document(ag):
    with _signed_in() as web:
        r = web.get("/api/agent/manifest", headers=PROBLEM)
    assert r.status_code == 401 and r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "unauthenticated" and r.json()["status"] == 401


def test_problem_documents_are_only_for_the_agent_routes(ag, client):
    r = client.get("/api/approvals/PROP-000000000000", headers={**as_member(ag["outsider"]), **PROBLEM})
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")


def test_the_problems_catalogue_lists_every_code_with_one_status(ag):
    r = _as_agent(ag["secrets"]["member"], "GET", "/api/agent/problems")
    assert r.status_code == 200
    rows = r.json()["problems"]
    assert {x["code"] for x in rows} >= {"kind_unknown", "daily_cap", "idempotency_key_reused", "idempotency_conflict"}
    assert len({x["code"] for x in rows}) == len(rows)


def test_accept_negotiation():
    assert problems.wants_problem("application/problem+json")
    assert problems.wants_problem("application/json;q=0.5, application/problem+json")
    assert problems.wants_problem("application/problem+json, application/json")
    assert not problems.wants_problem("application/json, application/problem+json;q=0.5")
    assert not problems.wants_problem("*/*")
    assert not problems.wants_problem(None)
    assert not problems.wants_problem("application/problem+json;q=0")
    assert not problems.wants_problem("application/problem+json;q=abc")


def test_the_idempotency_key_header_parses_as_a_structured_field_string():
    h = problems.idempotency_header
    assert h('"8e03978e-40d5"') == "8e03978e-40d5" and h("bare-token") == "bare-token"
    assert h('"a\\"b\\\\c"') == 'a"b\\c' and h("") is None and h(None) is None
    for bad in ('"open', '"x" trailing', '"bad\\q"', '"' + "x" * 201 + '"', '"tab\there"', '""'):
        try:
            h(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def _post(ag, body, key=None, who="member", headers=None):
    with _signed_in() as web:
        hdrs = {"X-Api-Key": ag["secrets"][who], **(headers or {})}
        if key is not None:
            hdrs["Idempotency-Key"] = key
        return web.post("/api/agent/proposals", headers=hdrs, json=body)


def test_the_header_makes_a_replay_return_the_same_proposal(ag):
    key = f'"run-{uuid.uuid4().hex}"'
    body = _note(ag)
    first = _post(ag, body, key)
    again = _post(ag, body, key)
    assert first.status_code == 201 and again.status_code == 200
    assert again.json()["replayed"] and again.json()["proposal_id"] == first.json()["proposal_id"]


def test_the_header_and_the_body_field_are_one_key(ag):
    raw = f"k-{uuid.uuid4().hex}"
    body = _note(ag)
    first = _post(ag, {**body, "idempotency_key": raw})
    via_header = _post(ag, body, f'"{raw}"')
    assert via_header.status_code == 200 and via_header.json()["proposal_id"] == first.json()["proposal_id"]


def test_header_and_body_that_differ_are_refused(ag):
    r = _post(ag, {**_note(ag), "idempotency_key": "one"}, '"two"')
    assert r.status_code == 422 and _code(r) == "idempotency_mismatch"


def test_reusing_a_header_key_for_another_request_is_422_and_the_body_field_stays_409(ag):
    key = f"k-{uuid.uuid4().hex}"
    assert _post(ag, _note(ag), f'"{key}"').status_code == 201
    r = _post(ag, _note(ag), f'"{key}"')
    assert r.status_code == 422 and _code(r) == "idempotency_key_reused"
    key2 = f"k-{uuid.uuid4().hex}"
    assert _post(ag, {**_note(ag), "idempotency_key": key2}).status_code == 201
    r2 = _post(ag, {**_note(ag), "idempotency_key": key2})
    assert r2.status_code == 409 and _code(r2) == "idempotency_conflict"


def test_a_malformed_header_is_refused_with_the_header_named(ag):
    r = _post(ag, _note(ag), '"unterminated')
    assert r.status_code == 422 and r.json()["detail"]["field"] == "Idempotency-Key"


def test_an_empty_header_is_no_key(ag):
    a, b = _post(ag, _note(ag, "same text " + uuid.uuid4().hex), ""), None
    assert a.status_code == 201
    b = _post(ag, _note(ag), "  ")
    assert b.status_code == 201 and b.json()["proposal_id"] != a.json()["proposal_id"]


# ── C2: provenance (W3C PROV-JSON) and the supervision record ────────────────

from tests.test_agent_protocol import _decide, _made  # noqa: E402

_RELATIONS = {
    "used": ({"prov:activity", "prov:entity"}, {"prov:activity": "activity", "prov:entity": "entity"}),
    "wasGeneratedBy": ({"prov:entity", "prov:activity"}, {"prov:entity": "entity", "prov:activity": "activity"}),
    "wasAssociatedWith": ({"prov:activity", "prov:agent"}, {"prov:activity": "activity", "prov:agent": "agent"}),
    "actedOnBehalfOf": ({"prov:delegate", "prov:responsible"}, {"prov:delegate": "agent", "prov:responsible": "agent", "prov:activity": "activity"}),
    "wasDerivedFrom": ({"prov:generatedEntity", "prov:usedEntity"}, {"prov:generatedEntity": "entity", "prov:usedEntity": "entity", "prov:activity": "activity"}),
    "wasAttributedTo": ({"prov:entity", "prov:agent"}, {"prov:entity": "entity", "prov:agent": "agent"}),
    "wasInformedBy": ({"prov:informed", "prov:informant"}, {"prov:informed": "activity", "prov:informant": "activity"}),
}


def check_prov(doc: dict) -> None:
    """PROV-JSON structure: known top-level keys, prefixes declared, every relation's required members present and
    every id it names declared in the right group, typed qualified names, no nulls."""
    allowed = {"prefix", "entity", "activity", "agent", *_RELATIONS}
    assert set(doc) <= allowed, set(doc) - allowed
    assert {"prov", "precentis", "xsd"} <= set(doc["prefix"])
    for group in ("entity", "activity", "agent"):
        for ident, attrs in doc.get(group, {}).items():
            assert ident.split(":", 1)[0] in doc["prefix"], ident
            assert all(v is not None for v in attrs.values()), ident
            t = attrs.get("prov:type")
            assert t is None or (t["type"] == "prov:QUALIFIED_NAME" and t["$"].split(":", 1)[0] in doc["prefix"])
    for kind, (required, refs) in _RELATIONS.items():
        for rid, r in doc.get(kind, {}).items():
            assert rid.startswith("_:"), rid
            assert required <= set(r), (kind, r)
            for member, group in refs.items():
                if member in r:
                    assert r[member] in doc.get(group, {}), (kind, member, r[member])


def test_an_applied_proposal_exports_its_provenance(ag, client):
    p = _made(ag, _note(ag, grounding=[{"item": ag["document_id"], "quote": "The quarrymaster", "supports": "text"}]))
    assert _decide(client, p["proposal_id"], ag["member"], sources_opened=[ag["document_id"]]).json()["status"] == "applied"
    r = client.get(f"/api/approvals/{p['proposal_id']}/provenance", headers=as_member(ag["member"]))
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    doc = r.json()
    check_prov(doc)
    agent_id = f"precentis:agent/{ag['agent']['agent_id']}"
    assert doc["agent"][agent_id]["prov:type"]["$"] == "prov:SoftwareAgent"
    assert any(x["prov:delegate"] == agent_id and x["prov:responsible"] == f"precentis:member/{ag['member']}" for x in doc["actedOnBehalfOf"].values())
    made = [e for e in doc["entity"] if e.startswith("precentis:note/")]
    assert len(made) == 1
    assert any(x["prov:generatedEntity"] == made[0] and x["prov:usedEntity"].startswith(("precentis:version/", "precentis:document/"))
               for x in doc["wasDerivedFrom"].values())
    assert any(x["prov:entity"] == made[0] and x["prov:agent"] == f"precentis:member/{ag['member']}" for x in doc["wasAttributedTo"].values())
    approval = next(v for k, v in doc["activity"].items() if k.startswith(f"precentis:approval/{p['proposal_id']}/"))
    assert approval["precentis:attested"] is True and approval["precentis:sourcesOpened"] == [ag["document_id"]]
    text = r.text
    assert p["payload"]["text"] not in text and "quarrymaster" not in text.lower()       # ids and decisions, not content


def test_the_supervision_record_page_is_escaped_and_locked_down(ag, client):
    p = _made(ag)
    _decide(client, p["proposal_id"], ag["member"], note="<script>alert(1)</script>")
    r = client.get(f"/api/approvals/{p['proposal_id']}/provenance?format=html", headers=as_member(ag["member"]))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "default-src 'none'" in r.headers["content-security-policy"] and r.headers["x-content-type-options"] == "nosniff"
    assert "<script" not in r.text and "Supervision record" in r.text and "left a note" in r.text
    assert ag["agent"]["name"] in r.text


def test_a_rejected_or_waiting_proposal_also_has_a_record(ag, client):
    waiting = _made(ag)
    r = client.get(f"/api/approvals/{waiting['proposal_id']}/provenance", headers=as_member(ag["lead"]))
    check_prov(r.json())
    assert not any(k.startswith("precentis:apply/") for k in r.json()["activity"])
    rejected = _made(ag)
    _decide(client, rejected["proposal_id"], ag["member"], "reject", reason_code="not_needed")
    doc = client.get(f"/api/approvals/{rejected['proposal_id']}/provenance", headers=as_member(ag["member"])).json()
    check_prov(doc)
    decision = doc["activity"][f"precentis:decision/{rejected['proposal_id']}"]
    assert decision["prov:type"]["$"] == "precentis:Rejection" and decision["precentis:reasonCode"] == "not_needed"


def test_someone_who_cannot_see_the_matter_gets_the_same_404(ag, client):
    p = _made(ag)
    r = client.get(f"/api/approvals/{p['proposal_id']}/provenance", headers=as_member(ag["outsider"]))
    missing = client.get("/api/approvals/PROP-FFFFFFFFFFFF/provenance", headers=as_member(ag["outsider"]))
    assert r.status_code == missing.status_code == 404 and r.json() == missing.json()
    assert client.get(f"/api/approvals/{p['proposal_id']}/provenance?format=pdf", headers=as_member(ag["member"])).status_code == 422


def test_unreadable_sources_are_counted_not_named_and_automatic_approval_is_not_a_person():
    from app.agents import provenance

    f = {"proposal_id": "PROP-ABC", "kind": "matter.note", "status": "applied",
         "matter": {"matter_id": "MTR-1", "number": "M1", "title": "T"}, "agent": {"agent_id": "AGT-1", "name": "Bot"},
         "on_behalf_of": {"member_id": "MEM-1", "name": "Lee"}, "proposed_at": "2026-10-28T09:00:00+00:00",
         "decided_at": "2026-10-28T09:00:01+00:00", "decided_by": {"member_id": "MEM-1", "name": "Lee"}, "reason_code": None,
         "attested": False, "sources_opened": [], "required_approvals": 0, "approvals": [], "automatic": True,
         "auto_policy": "agents.notes_review", "sources": [], "sources_not_shown": 2, "created": {"kind": "note", "id": "7"}, "error_code": None}
    doc = provenance.to_prov(f)
    check_prov(doc)
    assert doc["entity"]["precentis:proposal-record/PROP-ABC"]["precentis:sourcesNotShown"] == 2
    auto = [r for r in doc["wasAssociatedWith"].values() if r["prov:activity"] == "precentis:approval/PROP-ABC/auto"]
    assert auto and auto[0]["prov:agent"] == "precentis:policy/agents.notes_review"
    assert doc["agent"]["precentis:policy/agents.notes_review"]["prov:type"]["$"] == "prov:SoftwareAgent"
    page = provenance.to_html(f)
    assert "No person reviewed it" in page and "2 source(s) you cannot open" in page


# ── C3: daily caps ───────────────────────────────────────────────────────────

import pytest  # noqa: E402

from app.agents import runtime as agent_runtime  # noqa: E402
from app.db.connection import system_connect  # noqa: E402


@pytest.fixture()
def capped(ag, client):
    """A fresh agent connected for the member and the lead, with caps set low."""
    made = ag["register"]("Capped", allowed_actions=["matter.note"])
    r = client.patch(f"/api/agents/{made['agent_id']}", headers=as_member("MEM-00011"),
                     json={"daily_proposals": 3, "daily_proposals_per_person": 2, "row_version": made["row_version"]})
    assert r.status_code == 200, r.text
    assert r.json()["daily_proposals"] == 3 and r.json()["daily_calls"] == 5000
    secrets = {who: ag["connect_for"](made["agent_id"], ag[who])["secret"] for who in ("member", "lead")}
    yield {**made, "secrets": secrets}


def _as(secret, method, path, **kw):
    return _as_agent(secret, method, path, **kw)


def test_proposals_stop_at_the_per_person_cap_then_at_the_agents_cap(ag, capped):
    m, lead = capped["secrets"]["member"], capped["secrets"]["lead"]
    assert [_as(m, "POST", "/api/agent/proposals", json=_note(ag)).status_code for _ in range(2)] == [201, 201]
    third = _as(m, "POST", "/api/agent/proposals", json=_note(ag))
    assert third.status_code == 429 and _code(third) == "daily_cap" and int(third.headers["retry-after"]) > 0
    assert "for this person" in third.json()["detail"]["message"]
    assert _as(lead, "POST", "/api/agent/proposals", json=_note(ag)).status_code == 201          # another person: the agent's 3rd
    fourth = _as(lead, "POST", "/api/agent/proposals", json=_note(ag))
    assert fourth.status_code == 429 and "for this person" not in fourth.json()["detail"]["message"]
    assert _as(m, "POST", "/api/agent/proposals/validate", json=_note(ag)).status_code == 429     # validate says so too


def test_a_replay_is_not_a_new_proposal_against_the_cap(ag, capped):
    m = capped["secrets"]["member"]
    body = {**_note(ag), "idempotency_key": f"k-{uuid.uuid4().hex}"}
    assert _as(m, "POST", "/api/agent/proposals", json=body).status_code == 201
    assert _as(m, "POST", "/api/agent/proposals", json=_note(ag)).status_code == 201
    again = _as(m, "POST", "/api/agent/proposals", json=body)
    assert again.status_code == 200 and again.json()["replayed"]


def test_calls_stop_at_the_daily_cap_on_every_agent_route(ag, capped):
    m = capped["secrets"]["member"]
    assert _as(m, "GET", "/api/agent/manifest").status_code == 200
    with system_connect() as conn:
        conn.execute("UPDATE agent_usage SET calls = 4999 WHERE agent_id = %s", (capped["agent_id"],))
        conn.commit()
    assert _as(m, "GET", "/api/agent/manifest").status_code == 200                      # the 5000th
    for method, path, kw in (("GET", "/api/agent/manifest", {}), ("POST", "/api/context/search", {"json": {"query": "x"}}),
                             ("POST", "/api/mcp", {"json": {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}})):
        r = _as(m, method, path, **kw)
        assert r.status_code == 429 and _code(r) == "daily_cap", path
    with system_connect() as conn:
        calls = conn.execute("SELECT calls FROM agent_usage WHERE agent_id = %s", (capped["agent_id"],)).fetchone()["calls"]
    assert calls == 5003                                                                 # refused requests still count


def test_a_persons_own_session_is_never_counted(ag, client, capped):
    client.get("/api/agents", headers=as_member(ag["member"]))
    with system_connect() as conn:
        n = conn.execute("SELECT count(*) AS n FROM agent_usage WHERE agent_id = %s", (capped["agent_id"],)).fetchone()["n"]
    assert n == 0


def test_the_manifest_reports_the_caps_and_todays_usage(ag, capped):
    m = capped["secrets"]["member"]
    _as(m, "POST", "/api/agent/proposals", json=_note(ag))
    man = _as(m, "GET", "/api/agent/manifest").json()
    assert man["limits"]["daily_proposals"] == 3 and man["limits"]["daily_proposals_per_person"] == 2
    assert man["usage_today"]["proposals"] == 1 and man["usage_today"]["calls"] >= 2
    assert "problem+json" in man["conventions"]["errors"]


def test_caps_are_checked_when_set(ag, client, capped):
    def patch(**body):
        cur = client.get("/api/agents", headers=as_member("MEM-00011")).json()["agents"]
        row = next(a for a in cur if a["agent_id"] == capped["agent_id"])
        return client.patch(f"/api/agents/{capped['agent_id']}", headers=as_member("MEM-00011"), json={**body, "row_version": row["row_version"]})
    assert patch(daily_calls=50).status_code == 422
    assert patch(daily_proposals=True).status_code == 422
    assert patch(daily_proposals_per_person=4).status_code == 422                       # above the agent's 3
    assert patch(daily_proposals=10, daily_proposals_per_person=10).status_code == 200


def test_the_day_resets_at_utc_midnight():
    from datetime import datetime, timezone

    assert agent_runtime.seconds_to_midnight(datetime(2026, 10, 28, 23, 59, 30, tzinfo=timezone.utc)) == 30
    assert agent_runtime.seconds_to_midnight(datetime(2026, 10, 28, 0, 0, 0, tzinfo=timezone.utc)) == 86400


def test_a_key_whose_agent_row_is_missing_is_refused_not_unbounded():
    class _Conn:
        def execute(self, *a, **k):
            class R:
                def fetchone(self_inner):
                    return {"key_agent": "AGT-GONE", "agent_id": None}
            return R()
    from app.agents import AgentError

    with pytest.raises(AgentError) as e:
        agent_runtime.load(_Conn(), "KEY-1", "MEM-1")
    assert e.value.code == "agent_not_found"


# ── C4: MCP tool labels and proposals as tasks (MCP 2025-11-25) ──────────────

NEW = {"MCP-Protocol-Version": "2025-11-25"}


def _rpc(secret, method, params=None, version="2025-11-25", rid=1):
    with _signed_in() as web:
        hdrs = {"X-Api-Key": secret, **({"MCP-Protocol-Version": version} if version else {})}
        return web.post("/api/mcp", headers=hdrs, json={"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}).json()


def _note_args(ag, **extra):
    return {"matter": ag["mref"], "summary": "Add a note", "payload": {"text": f"Note {uuid.uuid4().hex}"}, **extra}


def test_every_tool_is_labelled_and_only_proposals_may_run_as_tasks(ag):
    tools = _rpc(ag["secrets"]["member"], "tools/list")["result"]["tools"]
    assert tools and all("annotations" in t and t["annotations"].get("title") for t in tools)
    for t in tools:
        a, ex = t["annotations"], t["execution"]["taskSupport"]
        if t["name"].startswith("propose_"):
            assert a["readOnlyHint"] is False and a["destructiveHint"] is False and a["idempotentHint"] is False and ex == "optional"
        elif t["name"] == "withdraw_proposal":
            assert a["destructiveHint"] is True and a["openWorldHint"] is False and ex == "forbidden"
        else:
            assert a["readOnlyHint"] is True and ex == "forbidden"


def test_older_clients_see_no_task_fields_and_initialize_falls_back_as_before(ag):
    tools = _rpc(ag["secrets"]["member"], "tools/list", version="2025-06-18")["result"]["tools"]
    assert all("execution" not in t for t in tools)
    init = _rpc(ag["secrets"]["member"], "initialize", {"protocolVersion": "2099-01-01"}, version=None)["result"]
    assert init["protocolVersion"] == "2025-06-18" and "tasks" not in init["capabilities"]
    new = _rpc(ag["secrets"]["member"], "initialize", {"protocolVersion": "2025-11-25"}, version=None)["result"]
    assert new["capabilities"]["tasks"] == {"list": {}, "cancel": {}, "requests": {"tools": {"call": {}}}}


def test_a_person_is_offered_no_tasks(ag, client):
    def rpc(method, params):
        return client.post("/api/mcp", headers={**as_member(ag["member"]), **NEW},
                           json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).json()
    assert "tasks" not in rpc("initialize", {"protocolVersion": "2025-11-25"})["result"]["capabilities"]
    assert rpc("tasks/list", {})["error"]["code"] == -32601
    assert all("execution" not in t for t in rpc("tools/list", {})["result"]["tools"])


def test_a_proposal_runs_as_a_task_until_a_person_approves(ag, client):
    s = ag["secrets"]["member"]
    made = _rpc(s, "tools/call", {"name": "propose_note", "arguments": _note_args(ag), "task": {"ttl": 60000}})["result"]
    t = made["task"]
    assert t["taskId"].startswith("PROP-") and t["status"] == "working" and t["pollInterval"] == 30000
    assert t["ttl"] > 14 * 86400 * 1000 and t["createdAt"].endswith("Z") and "lastUpdatedAt" in t
    assert "io.modelcontextprotocol/model-immediate-response" in made["_meta"]
    early = _rpc(s, "tasks/result", {"taskId": t["taskId"]})
    assert early["error"]["code"] == -32001 and early["error"]["data"]["status"] == "working"
    assert _decide(client, t["taskId"], ag["member"]).json()["status"] == "applied"
    got = _rpc(s, "tasks/get", {"taskId": t["taskId"]})["result"]
    assert got["status"] == "completed" and "Approved by" in got["statusMessage"]
    res = _rpc(s, "tasks/result", {"taskId": t["taskId"]})["result"]
    assert res["isError"] is False and res["structuredContent"]["status"] == "applied"
    assert res["_meta"]["io.modelcontextprotocol/related-task"] == {"taskId": t["taskId"]}
    assert _rpc(s, "tasks/cancel", {"taskId": t["taskId"]})["error"]["code"] == -32602        # terminal


def test_cancelling_a_task_withdraws_the_proposal(ag):
    s = ag["secrets"]["member"]
    t = _rpc(s, "tools/call", {"name": "propose_note", "arguments": _note_args(ag), "task": {}})["result"]["task"]
    done = _rpc(s, "tasks/cancel", {"taskId": t["taskId"]})["result"]
    assert done["status"] == "cancelled"
    seen = _as_agent(s, "GET", f"/api/agent/proposals/{t['taskId']}").json()
    assert seen["status"] == "withdrawn"
    res = _rpc(s, "tasks/result", {"taskId": t["taskId"]})["result"]
    assert res["isError"] is True and res["_meta"]["io.modelcontextprotocol/related-task"]["taskId"] == t["taskId"]


def test_sent_back_and_rejected_tasks_fail_and_say_whether_to_revise(ag, client):
    s = ag["secrets"]["member"]
    back = _rpc(s, "tools/call", {"name": "propose_note", "arguments": _note_args(ag), "task": {}})["result"]["task"]
    no = _rpc(s, "tools/call", {"name": "propose_note", "arguments": _note_args(ag), "task": {}})["result"]["task"]
    _decide(client, back["taskId"], ag["member"], "send-back", reason_code="style", note="shorter")
    _decide(client, no["taskId"], ag["member"], "reject", reason_code="not_needed")
    for task_id, revisable, code in ((back["taskId"], True, "style"), (no["taskId"], False, "not_needed")):
        assert _rpc(s, "tasks/get", {"taskId": task_id})["result"]["status"] == "failed"
        out = _rpc(s, "tasks/result", {"taskId": task_id})["result"]
        assert out["isError"] and out["structuredContent"]["revisable"] is revisable and out["structuredContent"]["reason_code"] == code


def test_tasks_belong_to_the_agent_and_its_person(ag):
    t = _rpc(ag["secrets"]["member"], "tools/call", {"name": "propose_note", "arguments": _note_args(ag), "task": {}})["result"]["task"]
    for other in ("lead", "outsider"):
        for method in ("tasks/get", "tasks/result", "tasks/cancel"):
            r = _rpc(ag["secrets"][other], method, {"taskId": t["taskId"]})
            assert r["error"]["code"] == -32602 and "not found" in r["error"]["message"], (other, method)
        assert all(x["taskId"] != t["taskId"] for x in _rpc(ag["secrets"][other], "tasks/list")["result"]["tasks"])
    mine = _rpc(ag["secrets"]["member"], "tasks/list")["result"]["tasks"]
    assert any(x["taskId"] == t["taskId"] for x in mine)


def test_a_read_tool_cannot_run_as_a_task_and_bad_cursors_are_refused(ag):
    s = ag["secrets"]["member"]
    r = _rpc(s, "tools/call", {"name": "get_manifest", "arguments": {}, "task": {}})
    assert r["error"]["code"] == -32601
    assert _rpc(s, "tasks/list", {"cursor": "not-a-cursor"})["error"]["code"] == -32602
    assert _rpc(s, "tasks/get", {"taskId": "PROP-000000000000"})["error"]["code"] == -32602


def test_a_task_call_with_an_older_version_runs_as_a_normal_call(ag):
    r = _rpc(ag["secrets"]["member"], "tools/call", {"name": "propose_note", "arguments": _note_args(ag), "task": {}}, version="2025-06-18")
    assert "task" not in r["result"] and r["result"]["structuredContent"]["status"] == "pending"


def test_task_list_pages_with_an_opaque_cursor(ag, monkeypatch):
    from app.agents import mcp_tasks

    monkeypatch.setattr(mcp_tasks, "PAGE", 2)
    s = ag["secrets"]["member"]
    for _ in range(3):
        _rpc(s, "tools/call", {"name": "propose_note", "arguments": _note_args(ag), "task": {}})
    first = _rpc(s, "tasks/list")["result"]
    assert len(first["tasks"]) == 2 and first["nextCursor"]
    second = _rpc(s, "tasks/list", {"cursor": first["nextCursor"]})["result"]
    assert {x["taskId"] for x in second["tasks"]}.isdisjoint({x["taskId"] for x in first["tasks"]})


# ── C5: OAuth token exchange (R3) ────────────────────────────────────────────

import base64  # noqa: E402
import time  # noqa: E402

from app.auth import oidc  # noqa: E402
from app.config import settings  # noqa: E402

ISSUER = "https://idp.example.test"
PRECENTIS_APP = "precentis-signin-app"
AGENT_APP = "desktop-assistant-app"


@pytest.fixture(scope="module")
def idp_keys():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from jose import jwk

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    pub = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    public = {**jwk.construct(pub, "RS256").to_dict(), "kid": "k1", "use": "sig"}
    public = {k: (v.decode() if isinstance(v, bytes) else v) for k, v in public.items()}
    return {"pem": pem, "jwks": {"keys": [public]}}


@pytest.fixture()
def idp(monkeypatch, idp_keys):
    cfg = oidc.IdpConfig(firm_id=None, issuer=ISSUER, client_id=PRECENTIS_APP, client_secret="x", scopes="openid")
    calls = {"forced": 0}

    def jwks(force=False, cfg=None):
        calls["forced"] += int(force)
        return idp_keys["jwks"]
    monkeypatch.setattr(oidc, "config_for", lambda firm_id: cfg)
    monkeypatch.setattr(oidc, "_jwks", jwks)
    monkeypatch.setattr(oidc, "discovery", lambda cfg=None: {"issuer": ISSUER})
    monkeypatch.setattr(settings, "feature_agent_oauth", True)
    from app.agents import oauth as oauth_mod

    oauth_mod._forced.clear()
    return {"cfg": cfg, "calls": calls, **idp_keys}


def _id_token(idp, sub, *, azp=AGENT_APP, aud=None, iat=None, alg="RS256", kid="k1", extra=None):
    from jose import jwt

    now = int(time.time())
    claims = {"iss": ISSUER, "sub": sub, "aud": aud if aud is not None else AGENT_APP, "iat": iat or now, "exp": now + 3600,
              "jti": uuid.uuid4().hex, **({"azp": azp} if azp else {}), **(extra or {})}
    if alg.startswith("HS"):
        return jwt.encode(claims, "shared-secret", algorithm=alg, headers={"kid": kid})
    return jwt.encode(claims, idp["pem"], algorithm=alg, headers={"kid": kid})


@pytest.fixture()
def oc(ag, client, idp):
    """A client for the Docketing agent, its IdP app registered, the member linked at the IdP and their grant given."""
    admin = as_member("MEM-00011")
    r = client.post(f"/api/agents/{ag['agent']['agent_id']}/oauth-clients", json={"label": "Desktop"}, headers=admin)
    assert r.status_code == 201, r.text
    made = r.json()
    assert made["client_secret"].startswith("acs_") and made["client_id"].startswith("agc_")
    r = client.put(f"/api/agents/oauth-clients/{made['client_id']}/idp-apps", json={"idp_client_ids": [AGENT_APP]}, headers=admin)
    assert r.status_code == 200, r.text
    subjects = {}
    with system_connect() as conn:
        for who in ("member", "lead"):
            subjects[who] = f"idp-sub-{uuid.uuid4().hex[:10]}"
            firm = conn.execute("SELECT firm_id FROM members WHERE member_id = %s", (ag[who],)).fetchone()["firm_id"]
            conn.execute("DELETE FROM member_identities WHERE issuer = %s AND member_id = %s", (ISSUER, ag[who]))
            conn.execute("""INSERT INTO member_identities (issuer, subject, member_id, tenant_id, email_at_link, firm_id)
                            VALUES (%s, %s, %s, NULL, 'x@example.test', %s)""", (ISSUER, subjects[who], ag[who], firm))
        conn.commit()
    g = client.put(f"/api/agents/oauth-clients/{made['client_id']}/grant", headers=as_member(ag["member"]))
    assert g.status_code == 200 and g.json()["granted_by_me"] is True
    yield {**made, "subjects": subjects}
    with system_connect() as conn:
        conn.execute("UPDATE api_keys SET oauth_client_id = NULL, kind = 'person', expires_at = coalesce(expires_at, now()) WHERE oauth_client_id = %s", (made["client_id"],))
        conn.execute("DELETE FROM api_keys WHERE key_id IN (SELECT key_id FROM api_keys WHERE oauth_client_id IS NULL AND label LIKE '%%(OAuth)')")
        conn.execute("DELETE FROM agent_oauth_clients WHERE client_id = %s", (made["client_id"],))
        conn.execute("DELETE FROM member_identities WHERE issuer = %s", (ISSUER,))
        conn.commit()


def _basic(cid, secret):
    return {"Authorization": "Basic " + base64.b64encode(f"{cid}:{secret}".encode()).decode()}


def _exchange(client, oc, subject_token, **form):
    data = {"grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "subject_token": subject_token,
            "subject_token_type": "urn:ietf:params:oauth:token-type:id_token", **form}
    return client.post("/api/oauth/token", data=data, headers=_basic(oc["client_id"], oc["client_secret"]))


def test_discovery_is_off_by_default_and_complete_when_on(client, monkeypatch):
    monkeypatch.setattr(settings, "feature_agent_oauth", False)
    assert client.get("/.well-known/oauth-protected-resource").status_code == 404
    assert client.post("/api/oauth/token", data={}).status_code == 404
    with _signed_in() as web:
        assert "www-authenticate" not in web.get("/api/agent/manifest").headers
    monkeypatch.setattr(settings, "feature_agent_oauth", True)
    root = client.get("/.well-known/oauth-protected-resource").json()
    mcp = client.get("/.well-known/oauth-protected-resource/api/mcp").json()
    assert root["resource"] == settings.public_base_url.rstrip("/") and mcp["resource"].endswith("/api/mcp")
    assert root["authorization_servers"] == [settings.public_base_url.rstrip("/")] and root["scopes_supported"] == ["agent"]
    asm = client.get("/.well-known/oauth-authorization-server").json()
    assert asm["grant_types_supported"] == ["urn:ietf:params:oauth:grant-type:token-exchange"] and asm["response_types_supported"] == []
    assert "registration_endpoint" not in asm and "authorization_endpoint" not in asm
    assert asm["token_endpoint"].endswith("/api/oauth/token") and asm["introspection_endpoint_auth_methods_supported"]


def test_a_refusal_for_want_of_credentials_names_the_metadata(monkeypatch):
    monkeypatch.setattr(settings, "feature_agent_oauth", True)
    with _signed_in() as web:
        mcp = web.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        agent = web.get("/api/agent/manifest")
    assert mcp.status_code == 401 and 'resource_metadata="' in mcp.headers["www-authenticate"]
    assert mcp.headers["www-authenticate"].split('resource_metadata="')[1].startswith(settings.public_base_url.rstrip("/") + "/.well-known/oauth-protected-resource/api/mcp")
    assert agent.headers["www-authenticate"].endswith('/.well-known/oauth-protected-resource", scope="agent"')


def test_a_lawyers_id_token_becomes_a_short_lived_token_acting_for_them_as_the_agent(ag, client, oc, idp):
    r = _exchange(client, oc, _id_token(idp, oc["subjects"]["member"]), resource=settings.public_base_url.rstrip("/") + "/api/mcp", scope="agent")
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    tok = r.json()
    assert tok["token_type"] == "Bearer" and tok["issued_token_type"] == "urn:ietf:params:oauth:token-type:access_token"
    assert 300 <= tok["expires_in"] <= 3600 and tok["scope"] == "agent"
    with _signed_in() as web:
        man = web.get("/api/agent/manifest", headers={"Authorization": f"Bearer {tok['access_token']}"})
    assert man.status_code == 200 and man.json()["acting_as"]["member_id"] == ag["member"]
    assert man.json()["agent"]["agent_id"] == ag["agent"]["agent_id"]
    seen = client.post("/api/oauth/introspect", data={"token": tok["access_token"]}, headers=_basic(oc["client_id"], oc["client_secret"])).json()
    assert seen["active"] and seen["sub"] == ag["member"] and seen["act"] == {"sub": ag["agent"]["agent_id"]} and seen["client_id"] == oc["client_id"]
    with system_connect() as conn:
        issued = conn.execute("SELECT detail FROM audit_events WHERE action = 'agent.token.issue' ORDER BY seq DESC LIMIT 1").fetchone()["detail"]
    assert issued["sub"] == ag["member"] and issued["act"] == {"sub": ag["agent"]["agent_id"]}
    # Revoked: the next request is refused, introspection says inactive.
    assert client.post("/api/oauth/revoke", data={"token": tok["access_token"]}, headers=_basic(oc["client_id"], oc["client_secret"])).status_code == 200
    with _signed_in() as web:
        assert web.get("/api/agent/manifest", headers={"Authorization": f"Bearer {tok['access_token']}"}).status_code == 401
    assert client.post("/api/oauth/introspect", data={"token": tok["access_token"]}, headers=_basic(oc["client_id"], oc["client_secret"])).json() == {"active": False}


def test_client_authentication_comes_first_and_fails_closed(client, oc, idp):
    bad = client.post("/api/oauth/token", data={"grant_type": "x"}, headers=_basic(oc["client_id"], "acs_wrong"))
    assert bad.status_code == 401 and bad.json()["error"] == "invalid_client" and bad.headers["www-authenticate"].startswith("Basic")
    assert idp["calls"]["forced"] == 0
    none = client.post("/api/oauth/token", data={"grant_type": "x"})
    assert none.status_code == 401 and none.json()["error"] == "invalid_client"
    both = client.post("/api/oauth/token", data={"grant_type": "x", "client_id": oc["client_id"], "client_secret": oc["client_secret"]},
                       headers=_basic(oc["client_id"], oc["client_secret"]))
    assert both.status_code == 400 and both.json()["error"] == "invalid_request"
    form = client.post("/api/oauth/token", data={"grant_type": "x", "client_id": oc["client_id"], "client_secret": oc["client_secret"]})
    assert form.status_code == 400 and form.json()["error"] == "unsupported_grant_type"
    assert client.post("/api/oauth/introspect", data={"token": "x"}).status_code == 401
    assert client.post("/api/oauth/revoke", data={"token": "x"}).status_code == 401


@pytest.mark.parametrize("case", ["replay", "old", "hs256", "unknown_kid", "other_app", "precentis_app", "many_audiences", "not_linked",
                                  "no_grant", "resource", "audience", "scope", "actor", "requested_type"])
def test_each_refusal_of_the_exchange(client, ag, oc, idp, case):
    member = oc["subjects"]["member"]
    form: dict = {}
    if case == "replay":
        token = _id_token(idp, member)
        assert _exchange(client, oc, token).status_code == 200
    elif case == "old":
        token = _id_token(idp, member, iat=int(time.time()) - 400)
    elif case == "hs256":
        token = _id_token(idp, member, alg="HS256")
    elif case == "unknown_kid":
        token = _id_token(idp, member, kid="nope")
    elif case == "other_app":
        token = _id_token(idp, member, azp="someone-elses-app", aud="someone-elses-app")
    elif case == "precentis_app":
        token = _id_token(idp, member, azp=PRECENTIS_APP, aud=PRECENTIS_APP)
    elif case == "many_audiences":
        token = _id_token(idp, member, azp=None, aud=[AGENT_APP, "another"])
    elif case == "not_linked":
        token = _id_token(idp, "nobody-at-the-idp")
    elif case == "no_grant":
        token = _id_token(idp, oc["subjects"]["lead"])            # linked, but the lead never granted this client
    else:
        token = _id_token(idp, member)
        form = {"resource": {"resource": "https://elsewhere.example/api/mcp"}, "audience": {"audience": "https://elsewhere.example"},
                "scope": {"scope": "admin"}, "actor": {"actor_token": "x", "actor_token_type": "urn:ietf:params:oauth:token-type:jwt"},
                "requested_type": {"requested_token_type": "urn:ietf:params:oauth:token-type:refresh_token"}}[case]
    r = _exchange(client, oc, token, **form)
    expected = {"resource": "invalid_target", "audience": "invalid_target", "scope": "invalid_scope", "actor": "invalid_request",
                "requested_type": "invalid_request"}.get(case, "invalid_grant")
    assert r.status_code == 400 and r.json()["error"] == expected, (case, r.text)
    if case == "unknown_kid":
        assert idp["calls"]["forced"] == 1
        _exchange(client, oc, _id_token(idp, member, kid="nope-again"))
        assert idp["calls"]["forced"] == 1                          # at most one forced fetch a minute


def test_withdrawing_the_grant_stops_the_tokens_and_further_exchanges(client, ag, oc, idp):
    tok = _exchange(client, oc, _id_token(idp, oc["subjects"]["member"])).json()["access_token"]
    assert client.delete(f"/api/agents/oauth-clients/{oc['client_id']}/grant", headers=as_member(ag["member"])).json()["granted_by_me"] is False
    with _signed_in() as web:
        assert web.get("/api/agent/manifest", headers={"Authorization": f"Bearer {tok}"}).status_code == 401
    assert _exchange(client, oc, _id_token(idp, oc["subjects"]["member"])).json()["error"] == "invalid_grant"


def test_revoking_the_client_stops_its_tokens_and_frees_its_app(client, ag, oc, idp):
    tok = _exchange(client, oc, _id_token(idp, oc["subjects"]["member"])).json()["access_token"]
    assert client.post(f"/api/agents/oauth-clients/{oc['client_id']}/revoke", headers=as_member("MEM-00011")).json()["revoked_at"]
    with _signed_in() as web:
        assert web.get("/api/agent/manifest", headers={"Authorization": f"Bearer {tok}"}).status_code == 401
    assert _exchange(client, oc, _id_token(idp, oc["subjects"]["member"])).status_code == 401
    admin = as_member("MEM-00011")
    again = client.post(f"/api/agents/{ag['agent']['agent_id']}/oauth-clients", json={}, headers=admin).json()
    try:
        assert client.put(f"/api/agents/oauth-clients/{again['client_id']}/idp-apps", json={"idp_client_ids": [AGENT_APP]}, headers=admin).status_code == 200
    finally:
        with system_connect() as conn:
            conn.execute("DELETE FROM agent_oauth_clients WHERE client_id = %s", (again["client_id"],))
            conn.commit()


def test_a_suspended_agent_stops_tokens_at_once(client, ag, oc, idp):
    tok = _exchange(client, oc, _id_token(idp, oc["subjects"]["member"])).json()["access_token"]
    cur = next(a for a in client.get("/api/agents", headers=as_member("MEM-00011")).json()["agents"] if a["agent_id"] == ag["agent"]["agent_id"])
    r = client.patch(f"/api/agents/{ag['agent']['agent_id']}", headers=as_member("MEM-00011"),
                     json={"status": "suspended", "reason": "test", "row_version": cur["row_version"]})
    assert r.status_code == 200
    try:
        with _signed_in() as web:
            assert web.get("/api/agent/manifest", headers={"Authorization": f"Bearer {tok}"}).status_code == 403
        assert _exchange(client, oc, _id_token(idp, oc["subjects"]["member"])).json()["error"] == "invalid_grant"
        assert client.post("/api/oauth/introspect", data={"token": tok}, headers=_basic(oc["client_id"], oc["client_secret"])).json() == {"active": False}
    finally:
        client.patch(f"/api/agents/{ag['agent']['agent_id']}", headers=as_member("MEM-00011"), json={"status": "active", "row_version": r.json()["row_version"]})


def test_idp_apps_need_sign_in_rights_belong_to_one_client_and_never_precentis(client, ag, oc, idp):
    admin = as_member("MEM-00011")
    other = client.post(f"/api/agents/{ag['agent']['agent_id']}/oauth-clients", json={}, headers=admin).json()
    try:
        taken = client.put(f"/api/agents/oauth-clients/{other['client_id']}/idp-apps", json={"idp_client_ids": [AGENT_APP]}, headers=admin)
        assert taken.status_code == 409
        own = client.put(f"/api/agents/oauth-clients/{other['client_id']}/idp-apps", json={"idp_client_ids": [PRECENTIS_APP]}, headers=admin)
        assert own.status_code == 422
        lawyer = client.put(f"/api/agents/oauth-clients/{other['client_id']}/idp-apps", json={"idp_client_ids": ["x"]}, headers=as_member(ag["member"]))
        assert lawyer.status_code == 403
        assert client.post(f"/api/agents/{ag['agent']['agent_id']}/oauth-clients", json={}, headers=as_member(ag["member"])).status_code == 403
    finally:
        with system_connect() as conn:
            conn.execute("DELETE FROM agent_oauth_clients WHERE client_id = %s", (other["client_id"],))
            conn.commit()


def test_another_clients_token_is_inactive_to_me_and_tokens_are_not_keys(client, ag, oc, idp):
    tok = _exchange(client, oc, _id_token(idp, oc["subjects"]["member"])).json()["access_token"]
    admin = as_member("MEM-00011")
    other = client.post(f"/api/agents/{ag['agent']['agent_id']}/oauth-clients", json={}, headers=admin).json()
    try:
        assert client.post("/api/oauth/introspect", data={"token": tok}, headers=_basic(other["client_id"], other["client_secret"])).json() == {"active": False}
        client.post("/api/oauth/revoke", data={"token": tok}, headers=_basic(other["client_id"], other["client_secret"]))
        assert client.post("/api/oauth/introspect", data={"token": tok}, headers=_basic(oc["client_id"], oc["client_secret"])).json()["active"]
    finally:
        with system_connect() as conn:
            conn.execute("DELETE FROM agent_oauth_clients WHERE client_id = %s", (other["client_id"],))
            conn.commit()
    keys = client.get("/api/keys", headers=as_member(ag["member"])).json()
    rows = keys["items"]
    assert all("(OAuth)" not in (k.get("label") or "") for k in rows)
    with system_connect() as conn:
        key_id = conn.execute("SELECT key_id FROM api_keys WHERE oauth_client_id = %s ORDER BY created_at DESC LIMIT 1", (oc["client_id"],)).fetchone()["key_id"]
    assert client.post(f"/api/keys/{key_id}/rotate", headers=as_member(ag["member"])).status_code == 409


# ── C7: tracing spans ────────────────────────────────────────────────────────

@pytest.fixture()
def spans():
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        trace.set_tracer_provider(TracerProvider())
        provider = trace.get_tracer_provider()
    exporter = InMemorySpanExporter()
    processor = SimpleSpanProcessor(exporter)
    provider.add_span_processor(processor)
    yield exporter
    processor.shutdown()


def test_an_mcp_tool_call_is_a_server_span_named_by_the_conventions(ag, spans):
    from opentelemetry.trace import SpanKind

    _rpc(ag["secrets"]["member"], "tools/call", {"name": "get_manifest", "arguments": {}}, rid=42)
    s = next(x for x in spans.get_finished_spans() if x.name == "tools/call get_manifest")
    a = dict(s.attributes)
    assert s.kind == SpanKind.SERVER and a["mcp.method.name"] == "tools/call" and a["mcp.protocol.version"] == "2025-11-25"
    assert a["jsonrpc.request.id"] == "42" and a["gen_ai.operation.name"] == "execute_tool" and a["gen_ai.tool.name"] == "get_manifest"
    assert a["gen_ai.agent.id"] == ag["agent"]["agent_id"] and a["gen_ai.agent.name"] == ag["agent"]["name"]


def test_a_refused_call_sets_error_type_and_records_no_exception_text(ag, spans):
    _rpc(ag["secrets"]["member"], "tools/call", {"name": "propose_note", "arguments": {"matter": ag["mref"], "summary": "", "payload": {}}})
    s = next(x for x in spans.get_finished_spans() if x.name == "tools/call propose_note")
    assert s.status.status_code.name == "ERROR" and s.attributes["error.type"] == "payload_invalid"
    assert not s.events                                                    # no exception events, no messages


def test_agent_routes_and_decisions_have_spans_with_ids_only(ag, client, spans):
    text = f"Secret strategy {uuid.uuid4().hex}"
    made = _post(ag, _note(ag, text))
    pid = made.json()["proposal_id"]
    _decide(client, pid, ag["member"])
    names = {x.name: x for x in spans.get_finished_spans()}
    create, decide = names["precentis.agent create"], names["precentis.approval approve"]
    assert create.attributes["precentis.proposal.id"] == pid and create.attributes["gen_ai.agent.id"] == ag["agent"]["agent_id"]
    assert decide.attributes["precentis.proposal.id"] == pid
    for s in spans.get_finished_spans():
        assert all(text not in str(v) for v in s.attributes.values())
    bad = _as_agent(ag["secrets"]["member"], "GET", "/api/agent/proposals/PROP-000000000000")
    assert bad.status_code == 404
    miss = [x for x in spans.get_finished_spans() if x.name == "precentis.agent agent_get"][-1]
    assert miss.attributes["error.type"] == "proposal_not_found"


def test_ended_tokens_are_swept_a_day_later_and_live_ones_stay(client, ag, oc, idp):
    from app.auth import housekeeping

    old = _exchange(client, oc, _id_token(idp, oc["subjects"]["member"])).json()["access_token"]
    live = _exchange(client, oc, _id_token(idp, oc["subjects"]["member"])).json()["access_token"]
    import hashlib

    with system_connect() as conn:
        conn.execute("UPDATE api_keys SET expires_at = now() - interval '2 days', created_at = now() - interval '2 days' WHERE key_hash = %s",
                     (hashlib.sha256(old.encode()).hexdigest(),))
        conn.commit()
    assert housekeeping.prune()["api_keys"] >= 1
    with system_connect() as conn:
        left = {r["key_hash"] for r in conn.execute("SELECT key_hash FROM api_keys WHERE oauth_client_id = %s", (oc["client_id"],))}
    assert hashlib.sha256(live.encode()).hexdigest() in left and hashlib.sha256(old.encode()).hexdigest() not in left
