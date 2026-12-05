"""A small client for remote tool servers that speak the Model Context Protocol over Streamable HTTP (plan 38, R7.2).

Written from the protocol's public specification: JSON-RPC 2.0 messages POSTed to one endpoint; the server answers
with JSON or with a short event stream whose ``data:`` lines carry the JSON-RPC response; a session id may come
back in ``Mcp-Session-Id`` and is sent on later requests. Only what Precentis needs: ``initialize``,
``tools/list`` and ``tools/call``.

Every request goes through ``app.integrations.outbound`` (public addresses only, checked once, no redirects,
timeout, size cap).
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.integrations import outbound

PROTOCOL_VERSION = "2025-06-18"
CLIENT_INFO = {"name": "Precentis", "version": "1"}
TIMEOUT = 30.0
MAX_BYTES = 2_000_000          # read at most this much of an answer
RESULT_CHARS = 60_000          # and hand at most this much text to the Assistant


class ConnectorError(Exception):
    def __init__(self, detail: str, *, status: int = 502):
        super().__init__(detail)
        self.detail = detail
        self.status = status


@dataclass
class Tool:
    name: str
    title: str
    description: str
    input_schema: dict
    kind: str          # read | write


@dataclass
class Session:
    url: str
    token: str | None = None
    allow_private: bool = False
    session_id: str | None = None
    server_info: dict = field(default_factory=dict)

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
             "MCP-Protocol-Version": PROTOCOL_VERSION, "User-Agent": "Precentis-Connectors/1"}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        return h

    def _send(self, payload: dict, *, expect_reply: bool = True) -> dict | None:
        try:
            reply = outbound.request("POST", self.url, headers=self._headers(), body=json.dumps(payload).encode(),
                                     timeout=TIMEOUT, max_bytes=MAX_BYTES, allow_private=self.allow_private)
        except outbound.OutboundRefused as exc:
            raise ConnectorError(exc.detail, status=422) from exc
        except OSError as exc:
            raise ConnectorError(f"The tool server could not be reached: {exc}") from exc
        if reply.redirect:
            raise ConnectorError("The tool server tried to redirect; redirects are not followed")
        if reply.status in (401, 403):
            raise ConnectorError("The tool server refused the credentials", status=502)
        if not expect_reply:
            return None
        if reply.status >= 400:
            raise ConnectorError(f"The tool server answered {reply.status}")
        if reply.truncated:
            raise ConnectorError("The tool server's answer was too large")
        sid = reply.headers.get("mcp-session-id")
        if sid:
            self.session_id = sid
        message = _parse(reply.body, reply.headers.get("content-type", ""), payload.get("id"))
        if "error" in message:
            err = message["error"] or {}
            raise ConnectorError(f"The tool server reported an error: {str(err.get('message') or err)[:300]}")
        return message.get("result") or {}

    def request(self, method: str, params: dict | None = None) -> dict:
        return self._send({"jsonrpc": "2.0", "id": uuid.uuid4().hex, "method": method, "params": params or {}}) or {}

    def notify(self, method: str) -> None:
        self._send({"jsonrpc": "2.0", "method": method}, expect_reply=False)

    def initialize(self) -> dict:
        result = self.request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": CLIENT_INFO})
        self.server_info = {"server": result.get("serverInfo") or {}, "protocol": result.get("protocolVersion")}
        self.notify("notifications/initialized")
        return self.server_info

    def list_tools(self) -> list[Tool]:
        tools: list[Tool] = []
        cursor = None
        for _ in range(20):                       # pages; a server cannot make us loop for ever
            result = self.request("tools/list", {"cursor": cursor} if cursor else {})
            for t in result.get("tools") or []:
                if not isinstance(t, dict) or not t.get("name"):
                    continue
                tools.append(Tool(name=str(t["name"])[:120], title=str(t.get("title") or (t.get("annotations") or {}).get("title") or "")[:200],
                                  description=str(t.get("description") or "")[:2000],
                                  input_schema=t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {},
                                  kind=kind_of(t)))
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return tools

    def call(self, name: str, arguments: dict) -> tuple[str, bool, bool]:
        """(text, truncated, is_error) — the tool's text content, capped for the Assistant."""
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        parts: list[str] = []
        for c in result.get("content") or []:
            if isinstance(c, dict) and c.get("type") == "text":
                parts.append(str(c.get("text") or ""))
            elif isinstance(c, dict):
                parts.append(f"[{c.get('type', 'content')} not shown]")
        if not parts and result.get("structuredContent") is not None:
            parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
        text = "\n".join(parts)
        return text[:RESULT_CHARS], len(text) > RESULT_CHARS, bool(result.get("isError"))


def kind_of(tool: dict) -> str:
    """read only when the server says the tool only reads (``readOnlyHint``); anything else may change something."""
    ann = tool.get("annotations") if isinstance(tool.get("annotations"), dict) else {}
    return "read" if ann.get("readOnlyHint") is True else "write"


def _parse(body: bytes, content_type: str, want_id: Any) -> dict:
    text = body.decode("utf-8", errors="replace")
    if "text/event-stream" in content_type:
        found: dict | None = None
        for block in text.replace("\r\n", "\n").split("\n\n"):
            data = "\n".join(line[5:].lstrip() for line in block.split("\n") if line.startswith("data:"))
            if not data:
                continue
            try:
                msg = json.loads(data)
            except ValueError:
                continue
            if isinstance(msg, dict) and msg.get("id") == want_id and ("result" in msg or "error" in msg):
                found = msg
        if found is None:
            raise ConnectorError("The tool server's event stream held no answer")
        return found
    try:
        msg = json.loads(text)
    except ValueError as exc:
        raise ConnectorError("The tool server did not answer in JSON") from exc
    if isinstance(msg, list):
        msg = next((m for m in msg if isinstance(m, dict) and m.get("id") == want_id), {})
    if not isinstance(msg, dict):
        raise ConnectorError("The tool server's answer was not understood")
    return msg
