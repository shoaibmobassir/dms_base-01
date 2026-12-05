"""Choose the firm's playbook for a request when the lawyer chose none (plan 40, S6).

Nothing selected a procedure automatically (S6: 15.6% of requests got the right one). One Pro call over the titles
and summaries of the playbooks the lawyer may use picks at most one, or none for a request that needs no procedure
(a direct question, a small edit). S6 holdout: 95.6% right, 0 wrong skills; lexical or embedding selection was worse
(58–64%, 6–9 wrong). The choice is shown with the answer as chosen automatically, and the lawyer can turn it off.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.config import settings

log = logging.getLogger(__name__)

PROMPT = """You choose which of the firm's playbooks (written procedures) the Assistant should follow for a lawyer's request.
Playbooks:
{listing}

Rules:
- Choose a playbook only when the request asks for the task it describes. A direct question about a document or the firm, a small edit, a translation or a thank-you needs none: return an empty list.
- Return at most one id, exactly as listed.
Reply with JSON only: {{"skills": ["id"]}}"""

MAX_LISTED = 80


def choose(conn, member_id: str | None, request: str) -> dict[str, Any] | None:
    """{"playbook_id", "version", "title", "auto": True}, or None."""
    from app.llm.chat_gateway import chat_complete
    from app.playbooks import list_playbooks

    try:
        books = [b for b in list_playbooks(conn, member_id) if b.get("kind") in (None, "instructions")][:MAX_LISTED]
    except Exception:  # noqa: BLE001 - selection is optional
        log.exception("playbook listing failed")
        return None
    if not books:
        return None
    listing = "\n".join(f"- {b['playbook_id']}: {b['title']} — {(b.get('summary') or '')[:240]}" for b in books)
    try:
        r = chat_complete([{"role": "system", "content": PROMPT.format(listing=listing)},
                           {"role": "user", "content": request[:4000]}],
                          model=settings.skill_router_model, max_tokens=200, json_mode=True, temperature=0.0,
                          timeout=settings.skill_router_timeout)
        m = re.search(r"\{.*\}", r.get("content") or "", re.S)
        ids = json.loads(m.group(0)).get("skills", []) if m else []
    except Exception:  # noqa: BLE001
        log.warning("playbook router failed; answering without a procedure", exc_info=True)
        return None
    by_id = {b["playbook_id"]: b for b in books}
    pick = next((by_id[i] for i in ids if i in by_id), None)
    if pick is None:
        return None
    return {"playbook_id": pick["playbook_id"], "version": pick.get("version"), "title": pick["title"], "auto": True}
