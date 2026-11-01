"""What changed that an agent's person may know about, read by cursor (plan 34 §7, G2).

The source is the audit trail: one order, nothing missed, nothing twice. Its sequence number is assigned under a lock
held until the writing transaction commits, so an entry can never appear behind a cursor that has passed it.

Only an **allow-list** of changes to the record is shown — notes, the chronology, deadlines, documents, a matter's own
life cycle — and only where the person can see the matter (and, for a document, read the document) inside the agent's
bounds. Proposal events are shown only for this agent's proposals for this person. Never shown: reading (views,
searches, questions), access and walls, keys, sign-in, anything firm-wide with no matter.

Each entry is thin; the agent reads the record itself through the context API. ``next_after`` moves past entries it
was not shown, and gaps in ``seq`` are normal (other firms share the sequence), so a gap says nothing.
"""
from __future__ import annotations

from typing import Any

from app import access
from app.agents import AgentError
from app.agents import runtime as agent_runtime
from app.agents.runtime import Agent
from app.context import permits

ALLOWED = (
    "matter.create", "matter.update", "matter.close", "matter.reopen", "matter.status_changed",
    "matter.note.add", "matter.note.edit", "matter.note.delete",
    "matter.event.add", "matter.event.update", "matter.event.delete",
    "matter.argument.add", "matter.argument.update", "matter.argument.delete",
    "deadline.create", "deadline.update", "deadline.confirm",
    "upload.process", "document.version.upload", "document.edit", "document.rename", "document.profile_changed",
    "document.folder.move", "document.archive", "document.restore", "document.checkin", "document.tag.add", "document.tag.remove",
    "document.file_into", "document.copy",
)
PROPOSAL_PREFIX = "agent.proposal."
SCAN = 500
MAX_SCANS = 6


def _cursor(after: Any) -> int | None:
    if after in (None, ""):
        return 0
    if after == "now":
        return None
    try:
        n = int(after)
    except (TypeError, ValueError):
        raise AgentError(422, "payload_invalid", "after is a sequence number from a previous reply, 0, or 'now'", field="after") from None
    if n < 0:
        raise AgentError(422, "payload_invalid", "after is 0 or more", field="after")
    return n


def feed(conn, agent: Agent, *, after: Any = 0, limit: int = 100, matter: str | None = None) -> dict:
    me = agent.on_behalf_of
    start = _cursor(after)
    if start is None:
        top = conn.execute("SELECT coalesce(max(seq), 0) AS s FROM audit_events WHERE firm_id = current_firm_id()").fetchone()["s"]
        return {"events": [], "next_after": top, "has_more": False}
    limit = max(1, min(int(limit), 200))
    only_matter = None
    if matter:
        from app.agents.proposals import _resolve_matter

        only_matter = _resolve_matter(conn, me, matter)
    seen_matter: dict[str, bool] = {}
    seen_doc: dict[str, bool] = {}

    def matter_ok(mid: str) -> bool:
        if mid not in seen_matter:
            seen_matter[mid] = access.can_see_matter(conn, me, mid) and access.matter_level(conn, me, mid, frozen_ok=True) != "none" \
                and agent_runtime.allows_matter(conn, mid)
        return seen_matter[mid]

    def doc_ok(did: str) -> bool:
        if did not in seen_doc:
            seen_doc[did] = permits.may_read(conn, me, did)
        return seen_doc[did]

    out: list[dict] = []
    cursor, full, exhausted = start, False, False
    for _ in range(MAX_SCANS):
        rows = conn.execute(
            """SELECT seq, occurred_at, member_id, action, object_type, object_id, matter_id, detail FROM audit_events
                WHERE firm_id = current_firm_id() AND seq > %(after)s AND outcome = 'success'
                  AND (action = ANY(%(allowed)s) OR action LIKE 'agent.proposal.%%')
                  AND (%(m)s::text IS NULL OR matter_id = %(m)s)
                ORDER BY seq LIMIT %(scan)s""",
            {"after": cursor, "allowed": list(ALLOWED), "m": only_matter, "scan": SCAN}).fetchall()
        for r in rows:
            if len(out) >= limit:
                full = True
                break
            cursor = r["seq"]
            detail = r["detail"] or {}
            if not r["matter_id"] or not matter_ok(r["matter_id"]):
                continue
            if r["action"].startswith(PROPOSAL_PREFIX):
                if detail.get("agent_id") != agent.agent_id or (detail.get("on_behalf_of") or r["member_id"]) != me:
                    continue
            elif r["object_type"] == "document" and r["object_id"] and not doc_ok(r["object_id"]):
                continue
            out.append({"seq": r["seq"], "at": r["occurred_at"], "action": r["action"], "object_type": r["object_type"], "object_id": r["object_id"],
                        "matter_id": r["matter_id"], "by": r["member_id"], "by_you": r["member_id"] == me,
                        "via_agent": detail.get("agent_id") if r["action"].startswith(PROPOSAL_PREFIX) else None})
        if full:
            break
        if len(rows) < SCAN:
            exhausted = True
            break
    more = full or not exhausted
    return {"events": out, "next_after": cursor, "has_more": more}
