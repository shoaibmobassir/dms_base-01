"""What an agent may do here, in one reply (plan 34 §7, G23).

Who the agent acts for, which kinds it may propose (with JSON schemas, who approves them, whether they must cite
sources), the firm's own vocabularies it will need to fill a payload, the limits, and the never-list.
"""
from __future__ import annotations

from app.agents import PROTOCOL, kinds, proposals
from app.agents import runtime as agent_runtime
from app.agents.runtime import Agent

NEVER = ("delete anything", "change who can see a matter or a document, or any wall", "send anything outside the firm",
         "change a matter's status or team", "change a document that already exists", "approve its own proposals")


def _document_types(conn) -> list[str]:
    rows = conn.execute("""SELECT v.label FROM lookup_values v JOIN lookup_lists l ON l.list_key = v.list_key AND l.firm_id = v.firm_id
                            WHERE l.list_key = 'document_class' AND v.firm_id = current_firm_id() AND coalesce(v.active, true)
                            ORDER BY v.sort_order NULLS LAST, v.label""").fetchall()
    return [r["label"] for r in rows]


def build(conn, agent: Agent) -> dict:
    me = conn.execute("SELECT member_id, name FROM members WHERE member_id = %s", (agent.on_behalf_of,)).fetchone()
    try:
        doc_types = _document_types(conn)
    except Exception:  # noqa: BLE001 — a firm without the list still gets a manifest
        conn.rollback()
        doc_types = []
    allowed = [kinds.KINDS[k] for k in agent.allowed_actions if k in kinds.KINDS]
    return {
        "protocol": PROTOCOL,
        "agent": {"agent_id": agent.agent_id, "name": agent.name, "status": agent.status, "limited_to_matters": agent.matter_ids is not None},
        "acting_as": {"member_id": me["member_id"], "name": me["name"]} if me else None,
        "actions": [{"kind": k.name, "description": k.description, "risk": k.risk, "approved_by": "a lawyer with edit access" if k.lawyer_approves
                     else "a person with edit access", "grounding_required": k.grounding_required, "bulk_approvable": k.risk == "low",
                     "payload_schema": k.schema, "mcp_tool": "propose_" + k.name.split(".")[1]} for k in allowed],
        "vocabularies": {"document_types": doc_types, "deadline_kinds": list(kinds.DEADLINE_KINDS), "timeline_kinds": list(kinds.EVENT_KINDS),
                         "reason_codes": list(proposals.REASON_CODES)},
        "grounding_item": {"item": "document id or number (required)", "version": "version id or number (default: current)",
                           "chunk_id": "a passage id from search evidence", "page": "page number", "quote": f"at most {proposals.MAX_QUOTE} characters, checked against the text",
                           "supports": "which payload field this source supports, e.g. due_date"},
        "limits": {"pending_per_matter": proposals.MAX_PENDING_PER_MATTER, "pending_total": proposals.MAX_PENDING, "grounding_items": proposals.MAX_GROUNDING,
                   "expires_after_days": proposals.TTL_DAYS, "daily_calls": agent.daily_calls, "daily_proposals": agent.daily_proposals,
                   "daily_proposals_per_person": agent.daily_proposals_per_person, "day_resets": "00:00 UTC"},
        "usage_today": agent_runtime.usage_today(conn, agent),
        "conventions": {"errors": "precentis.agent/1 body {detail: {code, message, field?, retry_after?}}; send Accept: application/problem+json "
                                  "for RFC 9457 problem documents (codes: GET /api/agent/problems)",
                        "idempotency": "idempotency_key in the body, or the Idempotency-Key header (draft-ietf-httpapi-idempotency-key-header)",
                        "provenance": "a person reads GET /api/approvals/{id}/provenance (W3C PROV-JSON, or format=html)"},
        "never": list(NEVER),
        "endpoints": {"read": "/api/context/*", "propose": "POST /api/agent/proposals", "validate": "POST /api/agent/proposals/validate",
                      "proposals": "GET /api/agent/proposals[/{id}]", "withdraw": "POST /api/agent/proposals/{id}/withdraw",
                      "events": "GET /api/agent/events?after=", "workspace": "GET /api/agent/matters/{matter}/workspace", "feedback": "GET /api/agent/feedback",
                      "problems": "GET /api/agent/problems"},
    }


def workspace(conn, agent: Agent, matter_ref: str) -> dict:
    """What an agent needs before proposing on a matter: may it propose, the folders, what is already there."""
    from app import access

    matter_id = proposals._resolve_matter(conn, agent.on_behalf_of, matter_ref)
    level = access.matter_level(conn, agent.on_behalf_of, matter_id, frozen_ok=True)
    frozen = access.matter_frozen(conn, matter_id)
    folders = [r["path"] for r in conn.execute("""SELECT path FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s
                                                  ORDER BY path""", (matter_id,)).fetchall()]
    deadlines = conn.execute("""SELECT deadline_id, title, kind, due_date, status, confirmed_at IS NOT NULL AS confirmed FROM court_deadlines
                                 WHERE matter_id = %s AND status = 'open' ORDER BY due_date LIMIT 100""", (matter_id,)).fetchall()
    notes = conn.execute("""SELECT note_id, left(text, 500) AS text, pinned, created_at FROM matter_notes WHERE matter_id = %s
                             ORDER BY created_at DESC LIMIT 30""", (matter_id,)).fetchall()
    events = conn.execute("""SELECT event_id, occurred_on, title, kind FROM matter_events WHERE matter_id = %s
                              ORDER BY occurred_on DESC LIMIT 100""", (matter_id,)).fetchall()
    pending = conn.execute("""SELECT proposal_id, kind, summary FROM agent_proposals WHERE matter_id = %s AND status = 'pending' AND agent_id = %s
                               AND on_behalf_of = %s ORDER BY created_at DESC LIMIT 50""", (matter_id, agent.agent_id, agent.on_behalf_of)).fetchall()
    may = level in ("edit", "manage") and not frozen
    return {
        "matter": proposals._matter(conn, matter_id),
        "may_propose": may,
        "why_not": None if may else (f"The matter is {frozen.lower()}." if frozen else "You can read this matter but not change it."),
        "folders": folders,
        "open_deadlines": [{**dict(d), "due_date": d["due_date"].isoformat()} for d in deadlines],
        "recent_notes": [dict(n) for n in notes],
        "timeline": [{**dict(e), "occurred_on": e["occurred_on"].isoformat() if e["occurred_on"] else None} for e in events],
        "your_pending_proposals": [dict(p) for p in pending],
    }
