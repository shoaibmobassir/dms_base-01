"""Firm tool connectors (plan 38, R7.2, doc 07 §5): private addresses refused, write tools never run without the
person's approval of that exact call, unknown tools count as write, every call recorded, results capped and marked
as coming from outside the firm."""
from __future__ import annotations

import http.server
import json
import threading

import pytest

from app.config import settings
from app.connectors import mcp_client
from app.db.connection import connect

ADMIN = "MEM-00011"
LAWYER = "MEM-00002"
H = {"X-Member-Id": ADMIN}

TOOLS = [
    {"name": "lookup_case", "description": "Find a case in the court register", "inputSchema": {"type": "object"},
     "annotations": {"readOnlyHint": True}},
    {"name": "file_document", "description": "File a document with the court", "inputSchema": {"type": "object"},
     "annotations": {"readOnlyHint": False, "destructiveHint": False}},
    {"name": "mystery", "description": "Says nothing about itself", "inputSchema": {"type": "object"}},
]


class FakeMcp(http.server.BaseHTTPRequestHandler):
    calls: list[dict] = []
    sse = False
    big = False

    def do_POST(self):  # noqa: N802
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeMcp.calls.append({"method": msg.get("method"), "auth": self.headers.get("Authorization"),
                              "session": self.headers.get("Mcp-Session-Id"), "params": msg.get("params")})
        if "id" not in msg:                       # a notification
            self.send_response(202)
            self.end_headers()
            return
        method = msg["method"]
        if method == "initialize":
            result = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "fake-court", "version": "0.1"}, "capabilities": {"tools": {}}}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            text = "x" * 70_000 if FakeMcp.big else f"called {msg['params']['name']} with {json.dumps(msg['params']['arguments'])}"
            result = {"content": [{"type": "text", "text": text}]}
        else:
            result = {}
        body = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result})
        self.send_response(200)
        self.send_header("Mcp-Session-Id", "sess-123")
        if FakeMcp.sse:
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b'event: message\ndata: {"jsonrpc":"2.0","method":"notifications/progress","params":{}}\n\n')
            self.wfile.write(f"event: message\ndata: {body}\n\n".encode())
        else:
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())

    def log_message(self, *a):
        pass


@pytest.fixture
def server(seeded, monkeypatch):
    FakeMcp.calls, FakeMcp.sse, FakeMcp.big = [], False, False
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeMcp)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(settings, "connectors_allow_private", True)
    yield f"http://127.0.0.1:{srv.server_address[1]}/mcp"
    srv.shutdown()
    with connect("system") as conn:
        conn.execute("DELETE FROM tool_connectors WHERE name LIKE 'Test %%'")
        conn.execute("DELETE FROM tool_connector_calls WHERE tool_name IN ('lookup_case', 'file_document', 'mystery')")
        conn.commit()


def _add(client, url, **extra):
    r = client.post("/api/tool-servers", json={"name": "Test court", "url": url, **extra}, headers=H)
    assert r.status_code == 201, r.text
    return r.json()


def test_discovery_reads_tools_and_unknown_counts_as_write(client, server):
    c = _add(client, server, token="court-token-1")
    kinds = {t["name"]: (t["kind"], t["enabled"]) for t in c["tools"]}
    assert kinds == {"lookup_case": ("read", False), "file_document": ("write", False), "mystery": ("write", False)}
    assert c["server_info"]["server"]["name"] == "fake-court" and c["has_secret"] and "token" not in json.dumps(c).lower().replace("has_secret", "")
    assert FakeMcp.calls[0]["auth"] == "Bearer court-token-1"
    assert any(x["session"] == "sess-123" for x in FakeMcp.calls[1:])          # the session id is sent back
    with connect("system") as conn:
        stored = conn.execute("SELECT secret_sealed FROM tool_connectors WHERE connector_id = %s", (c["connector_id"],)).fetchone()["secret_sealed"]
    assert "court-token-1" not in stored                                          # sealed at rest


def test_event_stream_answers_are_understood(client, server):
    FakeMcp.sse = True
    assert len(_add(client, server)["tools"]) == 3


def test_a_read_tool_runs_once_switched_on_and_is_recorded(client, server):
    c = _add(client, server)
    cid = c["connector_id"]
    off = client.post(f"/api/tool-servers/{cid}/tools/lookup_case/call", json={"arguments": {"q": "Smith"}}, headers={"X-Member-Id": LAWYER})
    assert off.status_code == 403
    assert client.put(f"/api/tool-servers/{cid}/tools/lookup_case", json={"enabled": True}, headers=H).status_code == 200
    r = client.post(f"/api/tool-servers/{cid}/tools/lookup_case/call", json={"arguments": {"q": "Smith"}}, headers={"X-Member-Id": LAWYER})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "ok" and out["untrusted"] is True and "outside the firm" in out["source"] and "Smith" in out["content"]
    log = client.get("/api/tool-servers/calls", headers=H).json()["items"]
    decisions = [(x["tool_name"], x["decision"]) for x in log[:2]]
    assert ("lookup_case", "ran") in decisions and ("lookup_case", "refused") in decisions
    assert all("Smith" not in json.dumps(x) for x in log)                       # arguments are hashed, not stored


def test_a_write_tool_never_runs_without_approval_of_that_exact_call(client, server):
    c = _add(client, server)
    cid = c["connector_id"]
    client.put(f"/api/tool-servers/{cid}/tools/file_document", json={"enabled": True}, headers=H)
    lawyer = {"X-Member-Id": LAWYER}
    ask = client.post(f"/api/tool-servers/{cid}/tools/file_document/call", json={"arguments": {"doc": "D-1"}}, headers=lawyer).json()
    assert ask["status"] == "needs_approval"
    assert not [x for x in FakeMcp.calls if x["method"] == "tools/call"]         # nothing ran
    # Approving different arguments, or someone else approving, does not run it.
    other_args = client.post(f"/api/tool-servers/{cid}/tools/file_document/call",
                             json={"arguments": {"doc": "D-2"}, "approve_call_id": ask["call_id"]}, headers=lawyer)
    assert other_args.status_code == 409
    someone_else = client.post(f"/api/tool-servers/{cid}/tools/file_document/call",
                               json={"arguments": {"doc": "D-1"}, "approve_call_id": ask["call_id"]}, headers={"X-Member-Id": "MEM-00003"})
    assert someone_else.status_code in (403, 409)
    assert not [x for x in FakeMcp.calls if x["method"] == "tools/call"]
    ok = client.post(f"/api/tool-servers/{cid}/tools/file_document/call",
                     json={"arguments": {"doc": "D-1"}, "approve_call_id": ask["call_id"]}, headers=lawyer)
    assert ok.status_code == 200 and ok.json()["status"] == "ok"
    assert len([x for x in FakeMcp.calls if x["method"] == "tools/call"]) == 1
    again = client.post(f"/api/tool-servers/{cid}/tools/file_document/call",
                        json={"arguments": {"doc": "D-1"}, "approve_call_id": ask["call_id"]}, headers=lawyer)
    assert again.status_code == 409                                             # an approval is used once


def test_results_are_capped(client, server):
    c = _add(client, server)
    client.put(f"/api/tool-servers/{c['connector_id']}/tools/lookup_case", json={"enabled": True}, headers=H)
    FakeMcp.big = True
    out = client.post(f"/api/tool-servers/{c['connector_id']}/tools/lookup_case/call", json={"arguments": {}}, headers=H).json()
    assert out["truncated"] is True and len(out["content"]) == mcp_client.RESULT_CHARS


def test_private_addresses_are_refused_in_production(client, seeded, monkeypatch):
    monkeypatch.setattr(settings, "connectors_allow_private", False)
    for url in ("http://127.0.0.1:9/mcp", "https://169.254.169.254/latest", "https://10.0.0.8/mcp", "ftp://tools.example/"):
        r = client.post("/api/tool-servers", json={"name": "Test bad", "url": url}, headers=H)
        assert r.status_code == 422, (url, r.text)


def test_only_administrators_manage_connectors(client, server):
    r = client.post("/api/tool-servers", json={"name": "Test court", "url": server}, headers={"X-Member-Id": LAWYER})
    assert r.status_code == 403
