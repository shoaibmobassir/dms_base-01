"""An MCP endpoint: the firm's documents for an outside AI client (plan 23, pile 3). Mounted at /api/mcp.

A lawyer's own AI client (a desktop assistant, an agent) connects with that lawyer's API key and gets two
tools: **search** the documents the lawyer may read, and **fetch** the text of one. Nothing here knows more
than the lawyer does: both tools run the same queries the Documents page runs, under the caller's identity,
so matter access, document privacy and walls decide what comes back. A document on a view-only matter can be
found but not fetched by someone who may only read it, because text handed to another program has left the
building as surely as a download. Every fetch is in the audit trail.

The protocol is the Model Context Protocol over HTTP, without sessions: a client POSTs one JSON-RPC message
and gets one JSON answer (or 202 for a notification). Off unless ``FEATURE_MCP`` is switched on.
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from app.audit import events as audit
from app.auth.deps import resolve_member
from app.db.connection import connect

router = APIRouter(tags=["mcp"])

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER = {"name": "precentis-documents", "version": "1.0.0"}
MAX_TEXT = 60_000          # characters of a document returned by one fetch; the rest is fetched by offset
TOOLS: list[dict[str, Any]] = [
    {
        "name": "search",
        "description": ("Search the firm's documents that the signed-in person may read. Words are matched in titles and text. "
                        "Filters can be typed in the query: type:agreement, status:final, author:rao, before:2026-01-01, after:2025-06-30, "
                        "a document number such as 85423, or a quoted \"exact phrase\". Returns document numbers, titles, matters and dates."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What to look for."},
                "matter": {"type": "string", "description": "Only this matter: its number or id (optional)."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 25, "description": "How many results (default 10)."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "fetch",
        "description": ("Read the text of one document by its number (for example 85423, or 85423.2 for a version's document) or its id. "
                        "Long documents come in parts: pass the offset the previous part gave."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "document": {"type": "string", "description": "The document's number or id."},
                "offset": {"type": "integer", "minimum": 0, "description": "Character to start from (default 0)."},
            },
            "required": ["document"],
        },
    },
]


class _ToolError(Exception):
    """Something the caller can put right; reported inside the tool result, as the protocol asks."""


def _matter_id(conn, member_id: str | None, ref: str) -> str:
    from app.api.acl import ACL_CLAUSE

    row = conn.execute(
        f"""SELECT m.matter_id FROM matters m LEFT JOIN permissions p ON p.matter_id = m.matter_id
            WHERE (upper(m.matter_id) = upper(%(ref)s) OR lower(m.matter_number) = lower(%(ref)s) OR lower(m.matter_code) = lower(%(ref)s))
              AND {ACL_CLAUSE} LIMIT 1""", {"ref": ref.strip(), "member_id": member_id}).fetchone()
    if row is None:
        raise _ToolError("No matter with that number, or you cannot open it.")
    return row["matter_id"]


def _search(member_id: str | None, args: dict) -> str:
    from app.api.routers import documents_router

    query = str(args.get("query") or "").strip()
    if not query:
        raise _ToolError("Give a query.")
    limit = max(1, min(int(args.get("limit") or 10), 25))
    matter_id = None
    if args.get("matter"):
        with connect() as conn:
            matter_id = _matter_id(conn, member_id, str(args["matter"]))
    try:
        found = documents_router.documents_list(
            q=query[:500], matter_id=matter_id, client_id=None, doc_type=None, author=None, status=None, checked_out=None, mine=False,
            favourite=False, recent=False, sort=None, dir=None, homes="matter", home_kind=None, member_id=member_id, limit=limit, offset=0)
    except HTTPException as exc:
        raise _ToolError(str(exc.detail)) from exc
    audit.record("mcp.search", member_id=member_id, detail={"query": query[:500], "matter_id": matter_id, "results": len(found["items"])})
    if not found["items"]:
        return "No documents match that you can open."
    lines = [f"{found['total']} documents match; showing {len(found['items'])}."]
    for d in found["items"]:
        number = d.get("doc_number") or d["document_id"]
        where = " · ".join(str(x) for x in (d.get("matter_number") or d.get("matter_code"), d.get("matter_title")) if x)
        about = ", ".join(str(x) for x in (d.get("document_type"), d.get("status"), str(d.get("doc_date") or "")[:10], d.get("author_name")) if x)
        lines.append(f"- No. {number}: {d.get('title')}" + (f" ({about})" if about else "") + (f" — {where}" if where else ""))
    return "\n".join(lines)


def _fetch(member_id: str | None, args: dict) -> str:
    from app.api.routers import documents_router
    from app.documents import numbers

    ref = str(args.get("document") or "").strip()
    if not ref:
        raise _ToolError("Give the document's number or id.")
    offset = max(0, int(args.get("offset") or 0))
    with connect() as conn:
        found = numbers.resolve(conn, member_id, ref)
    document_id = found["document_id"] if found else ref.upper()
    try:
        documents_router._require_download(member_id, document_id)     # view-only readers may not take text away
        result = documents_router.document_text(document_id, member_id)
    except HTTPException as exc:
        audit.record("mcp.fetch", member_id=member_id, outcome="denied", object_type="document", object_id=document_id, detail={"reason": str(exc.detail)[:300]})
        if exc.status_code == 404:
            raise _ToolError("No document with that number, or you cannot open it.") from exc
        raise _ToolError(str(exc.detail)) from exc
    text = result.get("text") or result.get("full_text") or "\n\n".join(str(p.get("text") or "") for p in (result.get("pages") or []) if isinstance(p, dict))
    part = text[offset:offset + MAX_TEXT]
    audit.record("mcp.fetch", member_id=member_id, object_type="document", object_id=document_id,
                 matter_id=audit.matter_of_document(document_id), detail={"offset": offset, "characters": len(part)})
    head = f"{result.get('title') or document_id}" + (f" (No. {found['display_number']})" if found and found.get("display_number") else "")
    more = offset + len(part) < len(text)
    tail = f"\n\n[The document continues. Fetch again with offset {offset + len(part)} of {len(text)}.]" if more else ""
    return f"{head}\n\n{part}{tail}" if part else f"{head}\n\n[No readable text is stored for this document.]"


def _call(member_id: str | None, name: str, args: dict) -> dict[str, Any]:
    try:
        if name == "search":
            text = _search(member_id, args)
        elif name == "fetch":
            text = _fetch(member_id, args)
        else:
            return {"content": [{"type": "text", "text": f"There is no tool called {name}."}], "isError": True}
    except (_ToolError, ValueError, TypeError) as exc:
        return {"content": [{"type": "text", "text": str(exc) or "That could not be done."}], "isError": True}
    return {"content": [{"type": "text", "text": text}], "isError": False}


def _answer(message: Any, member_id: str | None) -> dict | None:
    """The reply to one JSON-RPC message, or None when it needs none (a notification)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return {"jsonrpc": "2.0", "id": message.get("id") if isinstance(message, dict) else None, "error": {"code": -32600, "message": "Not a JSON-RPC 2.0 request"}}
    method, params, rid = message["method"], message.get("params") or {}, message.get("id")
    if "id" not in message:
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        result: dict[str, Any] = {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0], "capabilities": {"tools": {}}, "serverInfo": SERVER,
                                  "instructions": "Search the firm's documents, then fetch the ones worth reading. Quote document numbers when you rely on a document."}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        if not isinstance(params.get("name"), str) or not isinstance(params.get("arguments") or {}, dict):
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "tools/call needs a tool name and an arguments object"}}
        result = _call(member_id, params["name"], params.get("arguments") or {})
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


@router.post("")
async def mcp(request: Request, member_id: str | None = Depends(resolve_member)):
    from starlette.concurrency import run_in_threadpool

    try:
        message = json.loads(await request.body() or b"null")
    except ValueError:
        return JSONResponse(status_code=400, content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "The body is not JSON"}})
    if isinstance(message, list):      # a batch (older protocol versions): each message answered in turn
        answers = [a for a in [await run_in_threadpool(_answer, m, member_id) for m in message[:20]] if a is not None]
        return JSONResponse(content=answers) if answers else Response(status_code=202)
    answer = await run_in_threadpool(_answer, message, member_id)
    return JSONResponse(content=answer) if answer is not None else Response(status_code=202)


@router.get("")
def mcp_stream() -> Response:
    """This server keeps no stream open: it has nothing to say unasked."""
    return Response(status_code=405, headers={"Allow": "POST"})
