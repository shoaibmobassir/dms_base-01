"""Plan 23 pile 3: an outside AI client searches and reads the firm's documents as the person whose key it holds.

Through the HTTP API against the real database. Everything created is removed.
"""
from __future__ import annotations

import io
import uuid

import pytest

from app import access
from app.db.connection import connect
from tests.conftest import as_member

CLIENT = "CLI-00901"  # Acme Technologies (active)
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")


@pytest.fixture(scope="module")
def space(seeded, client):
    from app.documents.editing import wait_for_indexing
    from app.ingest.purge import purge_documents

    with connect() as conn:
        def only(role):
            return [r["member_id"] for r in conn.execute(
                "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = %s AND m.active ORDER BY 1", (role,))
                if access.member_roles(conn, r["member_id"]) == [role]]
        partners, earners = only("partner"), only("fee_earner")
    if not partners or len(earners) < 3:
        pytest.skip("needs a partner and three fee earners")
    tag = uuid.uuid4().hex[:8]
    r = client.post("/api/matters", headers=as_member(partners[0]), json={
        "title": f"MCP test {tag}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": "team",
        "lead_member_id": partners[0], "team": [{"member_id": earners[0], "role": "Associate"}]})
    assert r.status_code == 201, r.text
    matter = r.json()
    wait_for_indexing()
    words = f"The quarrymaster {tag} shall deliver slate to the wharf at Penhallow before the spring tides. " * 40
    up = client.post("/api/uploads/batches", data={"matter_id": matter["matter_id"]}, headers=as_member(earners[0]),
                     files=[("files", (f"Slate supply agreement {tag}.txt", io.BytesIO(words.encode()), "text/plain"))])
    assert up.status_code == 200, up.text
    assert client.post(f"/api/uploads/batches/{up.json()['batch_id']}/run", headers=as_member(earners[0])).status_code == 200
    wait_for_indexing()
    with connect() as conn:
        doc = conn.execute("""SELECT d.document_id, d.doc_number FROM upload_batch_files f JOIN documents d USING (document_id)
                              WHERE f.batch_id = %s""", (up.json()["batch_id"],)).fetchone()
    # A colleague who may only read the matter.
    grant = client.post(f"/api/access/matters/{matter['matter_id']}/grants", headers=as_member(partners[0]),
                        json={"principal_type": "member", "principal_id": earners[2], "level": "read", "reason": "second opinion"})
    assert grant.status_code == 201, grant.text
    yield {"lead": partners[0], "member": earners[0], "outsider": earners[1], "reader": earners[2], "matter": matter, "tag": tag,
           "document_id": doc["document_id"], "number": str(doc["doc_number"]), "text": words}
    wait_for_indexing()
    mid = matter["matter_id"]
    with connect() as conn:
        docs = [r["document_id"] for r in conn.execute("SELECT document_id FROM documents WHERE matter_id = %s", (mid,)).fetchall()]
        if docs:
            with conn.transaction():
                purge_documents(conn, docs)
        conn.execute("DELETE FROM source_file_permissions WHERE source_file_id IN (SELECT source_file_id FROM source_files WHERE matter_id = %s)", (mid,))
        conn.execute("DELETE FROM source_files WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
        conn.execute("DELETE FROM upload_batches WHERE matter_id = %s", (mid,))
        for t in _MATTER_TABLES:
            conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        conn.commit()


def _rpc(client, who, method, params=None, rid=1):
    body = {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {}), **({"id": rid} if rid is not None else {})}
    return client.post("/api/mcp", json=body, headers=as_member(who))


def _tool(client, who, name, **arguments) -> tuple[str, bool]:
    r = _rpc(client, who, "tools/call", {"name": name, "arguments": arguments})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    return result["content"][0]["text"], result["isError"]


def test_a_client_connects_and_learns_the_tools(client, space):
    hello = _rpc(client, space["member"], "initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}})
    assert hello.status_code == 200, hello.text
    result = hello.json()["result"]
    assert result["protocolVersion"] == "2025-03-26" and "tools" in result["capabilities"] and result["serverInfo"]["name"] == "precentis-documents"
    assert _rpc(client, space["member"], "initialize", {"protocolVersion": "1999-01-01"}).json()["result"]["protocolVersion"] == "2025-06-18"
    assert _rpc(client, space["member"], "notifications/initialized", rid=None).status_code == 202        # a notification gets no answer
    assert _rpc(client, space["member"], "ping").json() == {"jsonrpc": "2.0", "id": 1, "result": {}}
    tools = _rpc(client, space["member"], "tools/list").json()["result"]["tools"]
    assert [t["name"] for t in tools] == ["search_context", "get_item", "explain_access", "list_matters", "get_matter_summary", "search", "fetch"] and all(t["inputSchema"]["type"] == "object" and t["description"] for t in tools)
    assert _rpc(client, space["member"], "resources/list").json()["error"]["code"] == -32601
    assert client.post("/api/mcp", content=b"{not json", headers=as_member(space["member"])).status_code == 400
    assert client.post("/api/mcp", json={"method": "ping", "id": 1}, headers=as_member(space["member"])).json()["error"]["code"] == -32600
    assert client.get("/api/mcp", headers=as_member(space["member"])).status_code == 405
    both = client.post("/api/mcp", json=[{"jsonrpc": "2.0", "method": "ping", "id": "a"}, {"jsonrpc": "2.0", "method": "notifications/initialized"}],
                       headers=as_member(space["member"])).json()
    assert both == [{"jsonrpc": "2.0", "id": "a", "result": {}}]


def test_search_and_fetch_show_what_the_person_may_read_and_nothing_else(client, space, monkeypatch):
    from app.api.routers import mcp

    tag, number = space["tag"], space["number"]
    found, failed = _tool(client, space["member"], "search", query=f"quarrymaster {tag}")
    assert not failed and f"No. {number}: Slate supply agreement {tag}" in found and space["matter"]["matter_number"] in found
    scoped, failed = _tool(client, space["member"], "search", query=f"quarrymaster {tag}", matter=space["matter"]["matter_number"], limit=3)
    assert not failed and f"No. {number}" in scoped
    # Someone with no place on the matter finds nothing, cannot name the matter, and cannot fetch by number or by id.
    assert _tool(client, space["outsider"], "search", query=f"quarrymaster {tag}") == ("No documents match that you can open.", False)
    assert _tool(client, space["outsider"], "search", query="slate", matter=space["matter"]["matter_number"])[1] is True
    for ref in (number, space["document_id"]):
        text, failed = _tool(client, space["outsider"], "fetch", document=ref)
        assert failed and "cannot open it" in text and "quarrymaster" not in text

    # The member reads it, in parts when it is long.
    monkeypatch.setattr(mcp, "MAX_TEXT", 500)
    first, failed = _tool(client, space["member"], "fetch", document=number)
    assert not failed and first.startswith(f"Slate supply agreement {tag}") and f"quarrymaster {tag}" in first and "Fetch again with offset 500" in first
    second, failed = _tool(client, space["member"], "fetch", document=number, offset=500)
    assert not failed and "Penhallow" in second and "offset 1000" in second
    monkeypatch.setattr(mcp, "MAX_TEXT", 60_000)
    whole, _ = _tool(client, space["member"], "fetch", document=space["document_id"])
    assert "The document continues" not in whole and whole.count("Penhallow") == 40

    # Mistakes come back as tool errors the client can read, not as protocol failures.
    assert _tool(client, space["member"], "search", query="  ")[1] is True
    assert _tool(client, space["member"], "fetch", document="999999999")[1] is True
    assert _tool(client, space["member"], "delete", document=number) == ("There is no tool called delete.", True)
    assert _rpc(client, space["member"], "tools/call", {"arguments": {}}).json()["error"]["code"] == -32602
    with connect() as conn:
        rows = conn.execute("""SELECT action, outcome, member_id FROM audit_events WHERE action = 'mcp.fetch' AND object_id = %s ORDER BY seq""",
                            (space["document_id"],)).fetchall()
    assert [(r["outcome"], r["member_id"]) for r in rows] == [("denied", space["outsider"])] + [("success", space["member"])] * 3


def test_a_view_only_matter_can_be_searched_but_its_text_is_not_handed_over(client, space):
    mid, number = space["matter"]["matter_id"], space["number"]
    assert _tool(client, space["reader"], "fetch", document=number)[1] is False       # a reader reads, until the matter is view-only
    assert client.put(f"/api/access/matters/{mid}/view-only", json={"on": True}, headers=as_member(space["lead"])).status_code == 200
    try:
        found, failed = _tool(client, space["reader"], "search", query=f"quarrymaster {space['tag']}")
        assert not failed and f"No. {number}" in found
        text, failed = _tool(client, space["reader"], "fetch", document=number)
        assert failed and "view-only" in text and "quarrymaster" not in text
        assert _tool(client, space["member"], "fetch", document=number)[1] is False   # the team still can
    finally:
        assert client.put(f"/api/access/matters/{mid}/view-only", json={"on": False}, headers=as_member(space["lead"])).status_code == 200


def test_the_endpoint_exists_only_when_the_firm_switches_it_on():
    from fastapi import FastAPI

    from app.api.surface import register_routers
    from app.config import Settings

    def paths(on: bool) -> set[str]:
        app = FastAPI()
        register_routers(app, Settings(feature_mcp=on))
        return set(app.openapi()["paths"])

    assert "/api/mcp" in paths(True) and "/api/mcp" not in paths(False)
    assert Settings(_env_file=None).feature_mcp in (True, False) and Settings.model_fields["feature_mcp"].default is False     # off unless switched on
