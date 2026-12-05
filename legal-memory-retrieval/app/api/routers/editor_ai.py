"""The Word editor's model calls (GenOffice's Docs editor; mounted at /api/editor).

The editor's AI agent runs in the lawyer's browser and edits the open document through its own tools; only the model
call comes here. This endpoint speaks the OpenAI chat-completions protocol, the one GenOffice's client already uses,
and passes the model's stream back untouched (tool calls included). What the firm controls happens here:

- the member must be able to read the document;
- the model is the firm's default writer model, whatever the request names; output size is capped;
- each call counts as an AI request for the member's daily limit, and the model's token report is recorded;
- text in the conversation that reads like instructions to an AI is marked (``app.agents.origin``);
- the call is audited.
"""
from __future__ import annotations

import html
import json
import logging
import re
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app import usage
from app.agents.origin import INSTRUCTION_NOTICE, instruction_like
from app.auth.deps import resolve_member
from app.db.connection import connect

log = logging.getLogger(__name__)
router = APIRouter(tags=["editor"], dependencies=[Depends(usage.ai_request_cap)])

MAX_OUTPUT_TOKENS = 8000
MAX_MESSAGES = 400
MAX_CHARS = 1_500_000
PASSED = ("messages", "tools", "tool_choice", "temperature", "top_p", "stream", "stream_options", "parallel_tool_calls")


def _text_of(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    return ""


_LIST_LINE = re.compile(r"^(\d+)\|[^|\n]*\|(.*)$", re.M)                  # the editor's block list: index|type|preview
_BLOCK_START = re.compile(r"(?=<(?:p|h[1-6]|li|table|blockquote)\b)", re.I)  # read_blocks: one tag per block
_TAGS = re.compile(r"</?[a-zA-Z][^>]*>")  # real tags only; an escaped <!-- comment --> is document text


def _flagged_blocks(text: str, start: int | None) -> list[int]:
    """Indexes of the editor blocks in ``text`` that read like instructions to an AI: lines of the block list, or the
    blocks of a read_blocks result that began at ``start``."""
    if _LIST_LINE.search(text):
        return [int(m.group(1)) for m in _LIST_LINE.finditer(text) if instruction_like(m.group(2))]
    if start is None:
        return []
    pieces = [p for p in _BLOCK_START.split(text) if p.strip()]
    return [start + i for i, p in enumerate(pieces) if instruction_like(html.unescape(_TAGS.sub(" ", p)).strip())]


def _block_starts(messages: list[Any]) -> dict[str, int]:
    """tool_call_id -> the first block a read_blocks call asked for."""
    out: dict[str, int] = {}
    for m in messages:
        for call in (m.get("tool_calls") or []) if isinstance(m, dict) else []:
            fn = call.get("function") or {}
            if fn.get("name") != "read_blocks":
                continue
            try:
                out[call.get("id")] = int(json.loads(fn.get("arguments") or "{}").get("startBlockIndex") or 0)
            except (ValueError, TypeError, AttributeError):
                continue
    return out


def _with_marker(message: dict[str, Any], blocks: list[int]) -> dict[str, Any]:
    """``message`` with the notice beside the text it is about, naming the blocks when they are known."""
    where = f" It is in block {', '.join(map(str, blocks[:10]))}." if blocks else ""
    marker = f"\n\n[{INSTRUCTION_NOTICE}{where}]"
    content = message.get("content")
    if isinstance(content, list):
        return {**message, "content": [*content, {"type": "text", "text": marker}]}
    return {**message, "content": f"{content or ''}{marker}"}


def prepare(body: dict[str, Any], model: str) -> tuple[dict[str, Any], bool]:
    """The request sent on: only known fields, the firm's model, capped output, and the notice when outside text
    (the document, tool results) reads like instructions to an AI: once at the top, and beside each flagged message,
    naming the blocks. The planted words are never repeated. Returns (request, flagged)."""
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages or len(messages) > MAX_MESSAGES:
        raise HTTPException(status_code=400, detail="The request has no messages, or too many.")
    if sum(len(_text_of(m)) for m in messages if isinstance(m, dict)) > MAX_CHARS:
        raise HTTPException(status_code=413, detail="The document context is too large for one request.")
    out = {k: body[k] for k in PASSED if k in body}
    out["model"] = model
    asked = body.get("max_completion_tokens") or body.get("max_tokens") or MAX_OUTPUT_TOKENS
    out["max_tokens"] = max(1, min(int(asked), MAX_OUTPUT_TOKENS))
    starts = _block_starts(messages)
    marked, flagged = [], False
    for m in messages:
        if isinstance(m, dict) and m.get("role") in ("user", "tool"):
            # block by block: the block list's "index|type|" prefix and read_blocks' one-line HTML hide line starts
            text = _text_of(m)
            blocks = _flagged_blocks(text, starts.get(m.get("tool_call_id")))
            if blocks or instruction_like(text):
                flagged = True
                m = _with_marker(m, blocks)
        marked.append(m)
    if flagged:
        first_user = next((i for i, m in enumerate(marked) if isinstance(m, dict) and m.get("role") != "system"), len(marked))
        out["messages"] = [*marked[:first_user], {"role": "system", "content": INSTRUCTION_NOTICE}, *marked[first_user:]]
    return out, flagged


def _firm_model(conn) -> str:
    from app.llm import approved
    from app.llm.azure_openai_client import resolve_chat_model

    return resolve_chat_model(approved.default_for(conn, "writer"))


@router.post("/documents/{document_id}/ai/v1/chat/completions")
async def editor_chat(document_id: str, request: Request, member_id: str | None = Depends(resolve_member)):
    from app import access
    from app.audit.events import record_in
    from app.llm.azure_openai_client import _auth_headers, _chat_url, azure_configured

    if not azure_configured():
        raise HTTPException(status_code=503, detail="The firm's AI model is not configured.")
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="The request is not JSON.") from exc
    doc_id = document_id.upper()
    with connect() as conn:
        found = access.document_access(conn, member_id, doc_id)
        if found.get("level") in (None, "none"):
            raise HTTPException(status_code=404, detail="Document not found.")
        upstream, flagged = prepare(body, _firm_model(conn))
        record_in(conn, "editor.ai", member_id=member_id, object_type="document", object_id=doc_id,
                  matter_id=found.get("matter_id"),
                  detail={"model": upstream["model"], "messages": len(upstream["messages"]),
                          "tools": len(upstream.get("tools") or []), "instruction_like": flagged})
        conn.commit()

    stream = bool(upstream.get("stream"))
    if stream:
        upstream["stream_options"] = {"include_usage": True}
    client = httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=15.0))
    resp = await client.send(client.build_request("POST", _chat_url(), headers=_auth_headers(), json=upstream), stream=True)
    if resp.status_code >= 400:
        text = (await resp.aread()).decode(errors="replace")[:500]
        await resp.aclose()
        await client.aclose()
        log.warning("[editor_ai] model error status=%s body=%s", resp.status_code, text)
        status = 429 if resp.status_code == 429 else 502
        raise HTTPException(status_code=status, detail="The firm's AI model is busy; try again shortly." if status == 429
                            else "The firm's AI model could not answer.")

    async def relay():
        total = None
        try:
            async for line in resp.aiter_lines():
                if line.startswith("data:") and '"usage"' in line:
                    try:
                        total = (json.loads(line[5:]).get("usage") or {}).get("total_tokens") or total
                    except ValueError:
                        pass
                yield line + "\n"
        finally:
            await resp.aclose()
            await client.aclose()
            usage.set_member(member_id)
            usage.record_tokens(total)

    if stream:
        return StreamingResponse(relay(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})
    data = json.loads(await resp.aread())
    await resp.aclose()
    await client.aclose()
    usage.set_member(member_id)
    usage.record_tokens((data.get("usage") or {}).get("total_tokens"))
    return data
