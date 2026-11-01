"""An MCP endpoint: the firm's documents for an outside AI client (plan 23, pile 3). Mounted at /api/mcp.

A lawyer's own AI client (a desktop assistant, an agent) connects with that lawyer's API key and gets two
tools: **search** the documents the lawyer may read, and **fetch** the text of one. Nothing here knows more
than the lawyer does: both tools run the same queries the Documents page runs, under the caller's identity,
so matter access, document privacy and walls decide what comes back. A document on a view-only matter can be
found but not fetched by someone who may only read it, because text handed to another program has left the
building as surely as a download. Every fetch is in the audit trail.

Plan 32 adds the agent tools, which return structured data as well as text: **search_context** (hybrid search with
filters read from plain words, and for each item its evidence, version, authority, source, why the person may use it
and what to be careful of), **get_item**, **explain_access**, **list_matters** and **get_matter_summary**. The plain
``search`` and ``fetch`` stay for clients that expect those names. Both sets run under the key holder's access.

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

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05", "2025-11-25")   # the first is the answer to a version we do not know
TASKS_FROM = "2025-11-25"   # proposals as tasks (plan 35 C4)
SERVER = {"name": "precentis-documents", "version": "2.0.0"}
MAX_TEXT = 60_000          # characters of a document returned by one fetch; the rest is fetched by offset
_MATTER_ARG = {"type": "string", "description": "A matter's number or id (optional): only that matter."}
AGENT_TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_context",
        "annotations": {"title": "Search the firm's context", "readOnlyHint": True, "openWorldHint": False},
        "description": ("Find the firm's documents that bear on a question, with the evidence and the reasons to trust or doubt it. Write the request in "
                        "plain words: \"final share purchase agreements for Northbridge from 2023\" is read as filters (type, status, client, year) plus "
                        "what is left to search for. Each item says: its source and version, its authority (executed, final, draft, superseded, "
                        "reference), the passages that matched with page and section where known, why the signed-in person may use it, and cautions "
                        "(a draft, an earlier version, an old document). Prefer executed or final items; say so when you rely on a draft."),
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string", "description": "What to find, in plain words."},
            "matter": _MATTER_ARG,
            "limit": {"type": "integer", "minimum": 1, "maximum": 25, "description": "How many items (default 8)."},
            "per_doc": {"type": "integer", "minimum": 1, "maximum": 6, "description": "Passages per item (default 3)."}}, "required": ["query"]},
    },
    {
        "name": "get_item",
        "annotations": {"title": "Read one item", "readOnlyHint": True, "openWorldHint": False},
        "description": "One item's card (source, version, authority, why you may use it). Pass text=true to read its text in parts.",
        "inputSchema": {"type": "object", "properties": {
            "item": {"type": "string", "description": "The item's id or document number."},
            "text": {"type": "boolean", "description": "Also return a part of the text (default false)."},
            "offset": {"type": "integer", "minimum": 0}}, "required": ["item"]},
    },
    {
        "name": "explain_access",
        "annotations": {"title": "Why I may use an item", "readOnlyHint": True, "openWorldHint": False},
        "description": "Why the signed-in person may use an item, what its authority means, and what to be careful of. An item they cannot open is reported as not found.",
        "inputSchema": {"type": "object", "properties": {"item": {"type": "string", "description": "The item's id or document number."}}, "required": ["item"]},
    },
    {
        "name": "list_matters",
        "annotations": {"title": "Matters I can open", "readOnlyHint": True, "openWorldHint": False},
        "description": "The matters the signed-in person can open. Filters can be typed: status:open client:acme practice:disputes.",
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string"}, "status": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 50}}},
    },
    {
        "name": "get_matter_summary",
        "annotations": {"title": "A matter's record", "readOnlyHint": True, "openWorldHint": False},
        "description": "A matter's record: parties, court, issues, team, open deadlines, and its documents counted by authority.",
        "inputSchema": {"type": "object", "properties": {"matter": {"type": "string", "description": "A matter's number or id."}}, "required": ["matter"]},
    },
]
TOOLS: list[dict[str, Any]] = AGENT_TOOLS + [
    {
        "name": "search",
        "annotations": {"title": "Search documents", "readOnlyHint": True, "openWorldHint": False},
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
        "annotations": {"title": "Read a document", "readOnlyHint": True, "openWorldHint": False},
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


def _lines_search(data: dict) -> str:
    out = []
    if data.get("interpreted"):
        out.append("Read as: " + ", ".join(f"{a['operator']}={a['value']}" for a in data["interpreted"]["applied"]) + (f"; searching for “{data['words']}”" if data.get("words") else ""))
    for p in data.get("problems") or []:
        out.append(f"Note: {p}")
    if not data["items"]:
        out.append("Nothing you can open matches.")
    for it in data["items"]:
        ver = it["version"]["number"]
        head = f"{it['relevance']['rank']}. {it['title']} [{it['item_id']}] — {it['authority']}" + (f", v{ver}" if ver else "") + \
            f" — {it['matter'].get('number') or ''} {it['matter'].get('title') or ''}".rstrip()
        out.append(head)
        out.append("   may use because: " + "; ".join(r["text"] for r in it["permitted_because"]))
        for c in it["cautions"]:
            out.append(f"   caution: {c['text']}")
        for ev in it["evidence"][:2]:
            where = ", ".join(x for x in (f"p.{ev['page']}" if ev.get("page") else "", ev.get("section") or "") if x)
            out.append(f"   > {' '.join(ev['text'].split())[:300]}" + (f" ({where})" if where else ""))
    return "\n".join(out)


def _agent_tool(member_id: str | None, name: str, args: dict, key_id: str | None) -> dict:
    """The five agent tools: data for the program, a readable summary for the model."""
    from app.context import tools

    with connect() as conn:
        try:
            if name == "search_context":
                data = tools.search(conn, member_id, args)
                audit.record("mcp.search_context", member_id=member_id, detail={"query": str(args.get("query"))[:500], "results": len(data["items"]),
                                                                                  "item_ids": [i["item_id"] for i in data["items"]], "key_id": key_id})
                return {"data": data, "text": _lines_search(data)}
            if name == "get_item":
                data = tools.get_item(conn, member_id, str(args.get("item") or ""), text=bool(args.get("text")), offset=int(args.get("offset") or 0))
                if args.get("text"):
                    audit.record("mcp.fetch", member_id=member_id, object_type="document", object_id=data["item_id"],
                                 matter_id=audit.matter_of_document(data["item_id"]), detail={"offset": data["text"]["offset"], "characters": data["text"]["characters"], "key_id": key_id})
                body = data.get("text")
                text = f"{data['title']} [{data['item_id']}] — {data['authority']}: {data['authority_meaning']}" + \
                    ("\n\n" + body["part"] + (f"\n\n[Continues. Ask again with offset {body['next_offset']} of {body['total']}.]" if body["next_offset"] else "") if body else "")
                return {"data": data, "text": text}
            if name == "explain_access":
                data = tools.explain(conn, member_id, str(args.get("item") or ""))
                audit.record("mcp.explain_access", member_id=member_id, object_type="document", object_id=data["item_id"], detail={"key_id": key_id})
                return {"data": data, "text": "You may use it because: " + "; ".join(r["text"] for r in data["permitted_because"]) +
                        f"\nAuthority: {data['authority']} — {data['authority_meaning']}" + (f"\nFull text: {'allowed' if data['may_read_full_text'] else 'view only, it cannot be taken away'}")}
            if name == "list_matters":
                data = tools.list_matters(conn, member_id, args)
                return {"data": data, "text": "\n".join(f"- {m['matter_number'] or m['matter_id']}: {m['title']} ({m['client_name']}, {m['status']})" for m in data["matters"]) or "No matters."}
            data = tools.matter_summary(conn, member_id, str(args.get("matter") or ""))
            m = data["matter"]
            return {"data": data, "text": f"{m['title']} — {m['client_name']}, {m['status']}. Documents: {data['documents']['total']} ({data['documents']['by_authority']}). "
                                           f"Team: {', '.join(t['name'] for t in data['team'][:6])}."}
        except tools.ContextError as exc:
            raise _ToolError(exc.detail) from exc


def _protocol_call(agent, name: str, args: dict) -> dict[str, Any]:
    from app.agents import AgentError, mcp_tools

    try:
        with connect() as conn:
            done = mcp_tools.call(conn, agent, name, args)
    except AgentError as exc:
        return {"content": [{"type": "text", "text": exc.message}], "structuredContent": {"error": exc.body()}, "isError": True}
    except (ValueError, TypeError) as exc:
        return {"content": [{"type": "text", "text": str(exc) or "That could not be done."}], "isError": True}
    from fastapi.encoders import jsonable_encoder

    return {"content": [{"type": "text", "text": done["text"]}], "structuredContent": jsonable_encoder(done["data"]), "isError": False}


def _call(member_id: str | None, name: str, args: dict, key_id: str | None = None) -> dict[str, Any]:
    from app.agents import mcp_tools, runtime as agent_runtime

    agent = agent_runtime.current_agent()
    if agent is not None:
        if name in mcp_tools.names(agent):
            return _protocol_call(agent, name, args)
        if name in ("search", "fetch"):
            # Clients built around the two plain names (ChatGPT-style connectors) get them, answered by the bounded agent
            # tools, so a matter closed to agents or outside the agent's limits stays invisible (plan 36).
            if name == "search":
                name, args = "search_context", {"query": args.get("query"), "matter": args.get("matter"), "limit": args.get("limit")}
            else:
                name, args = "get_item", {"item": args.get("document") or args.get("id"), "text": True, "offset": args.get("offset")}
            args = {k: v for k, v in args.items() if v is not None}
    try:
        if name in ("search_context", "get_item", "explain_access", "list_matters", "get_matter_summary"):
            done = _agent_tool(member_id, name, args, key_id)
            return {"content": [{"type": "text", "text": done["text"]}], "structuredContent": done["data"], "isError": False}
        if name == "search":
            text = _search(member_id, args)
        elif name == "fetch":
            text = _fetch(member_id, args)
        else:
            return {"content": [{"type": "text", "text": f"There is no tool called {name}."}], "isError": True}
    except (_ToolError, ValueError, TypeError) as exc:
        return {"content": [{"type": "text", "text": str(exc) or "That could not be done."}], "isError": True}
    return {"content": [{"type": "text", "text": text}], "isError": False}


def _tasks_on(version: str | None) -> bool:
    return bool(version) and version in PROTOCOL_VERSIONS and version >= TASKS_FROM


def _task_method(method: str, params: dict) -> dict:
    from app.agents import mcp_tasks, runtime as agent_runtime

    agent = agent_runtime.current_agent()
    handler = {"tasks/get": mcp_tasks.get, "tasks/list": mcp_tasks.list_tasks, "tasks/cancel": mcp_tasks.cancel, "tasks/result": mcp_tasks.result}[method]
    with connect() as conn:
        return handler(conn, agent, params)


def _task_call(name: str, args: dict) -> dict:
    """A propose_* tool run as a task: the proposal is made (or replayed) and its task returned at once."""
    from app.agents import AgentError, mcp_tasks, mcp_tools, runtime as agent_runtime

    agent = agent_runtime.current_agent()
    with connect() as conn:
        done = mcp_tools.call(conn, agent, name, args)
        return mcp_tasks.create(conn, done["data"])


def _answer(message: Any, member_id: str | None, key_id: str | None = None, version: str | None = None) -> dict | None:
    """The reply to one JSON-RPC message, or None when it needs none (a notification). ``version`` is the protocol
    version the client named in the MCP-Protocol-Version header (stateless: nothing is remembered between requests)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return {"jsonrpc": "2.0", "id": message.get("id") if isinstance(message, dict) else None, "error": {"code": -32600, "message": "Not a JSON-RPC 2.0 request"}}
    method, params, rid = message["method"], message.get("params") or {}, message.get("id")
    if "id" not in message:
        return None
    if method == "initialize":
        from app.agents import runtime as agent_runtime

        asked = params.get("protocolVersion")
        agreed = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        capabilities: dict[str, Any] = {"tools": {}}
        if _tasks_on(agreed) and agent_runtime.current_agent() is not None:
            capabilities["tasks"] = {"list": {}, "cancel": {}, "requests": {"tools": {"call": {}}}}
        result: dict[str, Any] = {"protocolVersion": agreed, "capabilities": capabilities, "serverInfo": SERVER,
                                  "instructions": "Use search_context to find what bears on a question; it says why each item is trusted or doubted. Prefer executed or final documents, say when you rely on a draft, and quote document numbers."}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        from app.agents import mcp_tools, runtime as agent_runtime

        agent = agent_runtime.current_agent()
        # An agent's key: the context tools and the protocol's; not the plain search and fetch, which know nothing of its bounds.
        tasks_on = _tasks_on(version)
        context_tools = [{**t, "execution": {"taskSupport": "forbidden"}} for t in AGENT_TOOLS] if tasks_on else AGENT_TOOLS
        plain = [{**t, "description": t["description"] + " (Answered within this agent's limits.)",
                  **({"execution": {"taskSupport": "forbidden"}} if tasks_on else {})} for t in TOOLS if t["name"] in ("search", "fetch")]
        result = {"tools": context_tools + plain + mcp_tools.tool_defs(agent, tasks=tasks_on)} if agent else {"tools": TOOLS}
    elif method == "tools/call":
        if not isinstance(params.get("name"), str) or not isinstance(params.get("arguments") or {}, dict):
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "tools/call needs a tool name and an arguments object"}}
        from app.agents import AgentError, mcp_tools, runtime as agent_runtime, telemetry

        agent = agent_runtime.current_agent()
        with telemetry.tool_call(params["name"], version, rid) as sp:
            if "task" in params and agent is not None and _tasks_on(version):
                if not mcp_tools.supports_task(agent, params["name"]):
                    telemetry.fail(sp, "task_not_supported")
                    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"{params['name']} cannot run as a task"}}
                try:
                    result = _task_call(params["name"], params.get("arguments") or {})
                except AgentError as exc:
                    result = {"content": [{"type": "text", "text": exc.message}], "structuredContent": {"error": exc.body()}, "isError": True}
            else:
                result = _call(member_id, params["name"], params.get("arguments") or {}, key_id)
            if result.get("isError"):
                err = (result.get("structuredContent") or {}).get("error") if isinstance(result.get("structuredContent"), dict) else None
                telemetry.fail(sp, (err or {}).get("code") or "tool_error")
    elif method in ("tasks/get", "tasks/list", "tasks/cancel", "tasks/result"):
        from app.agents import mcp_tasks, runtime as agent_runtime

        if agent_runtime.current_agent() is None or not isinstance(params, dict):
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
        try:
            result = _task_method(method, params)
        except mcp_tasks.TaskError as exc:
            error: dict[str, Any] = {"code": exc.code, "message": exc.message}
            if exc.data is not None:
                error["data"] = exc.data
            return {"jsonrpc": "2.0", "id": rid, "error": error}
        from fastapi.encoders import jsonable_encoder

        result = jsonable_encoder(result)
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


@router.post("")
async def mcp(request: Request, member_id: str | None = Depends(resolve_member)):
    from starlette.concurrency import run_in_threadpool

    key_id = getattr(request.state, "key_id", None)
    version = request.headers.get("mcp-protocol-version")
    try:
        message = json.loads(await request.body() or b"null")
    except ValueError:
        return JSONResponse(status_code=400, content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "The body is not JSON"}})
    if isinstance(message, list):      # a batch (older protocol versions): each message answered in turn
        answers = [a for a in [await run_in_threadpool(_answer, m, member_id, key_id, version) for m in message[:20]] if a is not None]
        return JSONResponse(content=answers) if answers else Response(status_code=202)
    answer = await run_in_threadpool(_answer, message, member_id, key_id, version)
    return JSONResponse(content=answer) if answer is not None else Response(status_code=202)


@router.get("")
def mcp_stream() -> Response:
    """This server keeps no stream open: it has nothing to say unasked."""
    return Response(status_code=405, headers={"Allow": "POST"})
