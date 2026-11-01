"""The agent protocol as MCP tools (plan 34 §10, G23): the same checks and JSON as the HTTP routes.

Listed only for a key bound to an agent. One ``propose_<kind>`` tool per kind the agent may propose, so a model fills a
fixed schema instead of a payload whose shape depends on another field. Approving is never a tool.
"""
from __future__ import annotations

from typing import Any

from app.agents import AgentError, events, kinds, manifest, proposals
from app.agents.runtime import Agent

_COMMON = {
    "matter": {"type": "string", "description": "The matter's number or id"},
    "summary": {"type": "string", "maxLength": 300, "description": "One line the reviewer reads first"},
    "rationale": {"type": "string", "maxLength": 5000, "description": "Why, what you checked, what you are unsure of"},
    "grounding": {"type": "array", "maxItems": proposals.MAX_GROUNDING, "description": "The items you relied on",
                  "items": {"type": "object", "properties": {"item": {"type": "string"}, "version": {"type": "string"}, "chunk_id": {"type": "string"},
                                                              "page": {"type": "integer"}, "quote": {"type": "string"}, "supports": {"type": "string"}},
                            "required": ["item"]}},
    "idempotency_key": {"type": "string", "maxLength": 200, "description": "Send the same key again to get the same proposal back, never a second one"},
    "run_id": {"type": "string", "maxLength": 100, "description": "Groups proposals of one run, so they are reviewed together"},
    "revises": {"type": "string", "description": "The proposal this one replaces after it was sent back"},
    "reviewer": {"type": "string", "description": "Member id of the person who should decide (optional)"},
}
_SIMPLE = {
    "get_manifest": ("What you may do here: who you act for, the kinds you may propose with their schemas, the firm's vocabularies, limits.", {}, []),
    "get_matter_workspace": ("Before proposing on a matter: whether you may, its folders, open deadlines, recent notes, timeline, your waiting proposals.",
                             {"matter": _COMMON["matter"]}, ["matter"]),
    "get_proposal": ("A proposal you made: its status and, once decided, who decided, the reason, and what was changed before approval.",
                     {"proposal_id": {"type": "string"}}, ["proposal_id"]),
    "list_proposals": ("Your proposals, newest first.", {"status": {"type": "string"}, "matter": _COMMON["matter"], "run_id": _COMMON["run_id"],
                                                         "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, []),
    "withdraw_proposal": ("Withdraw one of your proposals that is still waiting.", {"proposal_id": {"type": "string"}}, ["proposal_id"]),
    "list_events": ("What changed on matters you can see, oldest first, from a cursor (0 for everything, 'now' to start from here).",
                    {"after": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 200}, "matter": _COMMON["matter"]}, []),
}


# Tool annotations (MCP 2025-03-26 onwards): hints for the client, not security — the server enforces everything itself.
READ = {"readOnlyHint": True, "openWorldHint": False}
_TITLES = {"get_manifest": "What this agent may do", "get_matter_workspace": "A matter, before proposing", "get_proposal": "One of my proposals",
           "list_proposals": "My proposals", "withdraw_proposal": "Withdraw a proposal", "list_events": "What changed"}


def _annotations(name: str) -> dict[str, Any]:
    if name == "withdraw_proposal":
        return {"title": _TITLES[name], "readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False}
    return {"title": _TITLES[name], **READ}


def tool_defs(agent: Agent, *, tasks: bool = False) -> list[dict[str, Any]]:
    """The protocol's tools for this agent. ``tasks``: the client negotiated MCP 2025-11-25, so each tool says whether it
    may run as a task (``execution.taskSupport``): proposals may, nothing else."""
    out = [{"name": n, "description": d, "inputSchema": {"type": "object", "properties": p, "required": r}, "annotations": _annotations(n),
            **({"execution": {"taskSupport": "forbidden"}} if tasks else {})} for n, (d, p, r) in _SIMPLE.items()]
    for name in agent.allowed_actions:
        k = kinds.KINDS.get(name)
        if not k:
            continue
        props = {"payload": k.schema, **_COMMON}
        required = ["matter", "summary", "payload"] + (["grounding"] if k.grounding_required else [])
        out.append({"name": "propose_" + name.split(".")[1],
                    "description": f"Propose: {k.description} A person decides; nothing changes until then. Send an idempotency_key so a retry "
                                   "returns the same proposal." + (" May run as a task: poll tasks/get until a person decides." if tasks else ""),
                    "inputSchema": {"type": "object", "properties": props, "required": required},
                    # Not idempotent unless the caller sends a key, so the hint says false (plan 35 §R D6).
                    "annotations": {"title": f"Propose {k.name.split('.')[1].replace('_', ' ')}", "readOnlyHint": False, "destructiveHint": False,
                                    "idempotentHint": False, "openWorldHint": False},
                    **({"execution": {"taskSupport": "optional"}} if tasks else {})})
    return out


def supports_task(agent: Agent, name: str) -> bool:
    return name.startswith("propose_") and name in names(agent)


def names(agent: Agent) -> set[str]:
    return {t["name"] for t in tool_defs(agent)}


def _kind_for(tool: str) -> str | None:
    for k in kinds.KINDS:
        if tool == "propose_" + k.split(".")[1]:
            return k
    return None


def call(conn, agent: Agent, name: str, args: dict) -> dict:
    """Returns {"data", "text"}; raises AgentError for something the agent can put right."""
    if name == "get_manifest":
        data = manifest.build(conn, agent)
        return {"data": data, "text": f"Acting for {data['acting_as']['name'] if data['acting_as'] else '?'}; may propose: "
                                      + (", ".join(a["kind"] for a in data["actions"]) or "nothing")}
    if name == "get_matter_workspace":
        data = manifest.workspace(conn, agent, str(args.get("matter") or ""))
        return {"data": data, "text": f"{data['matter']['title']}: " + ("you may propose." if data["may_propose"] else data["why_not"])}
    if name == "get_proposal":
        data = proposals.agent_get(conn, agent, str(args.get("proposal_id") or ""))
        return {"data": data, "text": _line(data)}
    if name == "list_proposals":
        data = proposals.agent_list(conn, agent, status=args.get("status"), matter=args.get("matter"), run_id=args.get("run_id"),
                                    limit=int(args.get("limit") or 50))
        return {"data": data, "text": "\n".join(_line(p) for p in data["proposals"]) or "No proposals."}
    if name == "withdraw_proposal":
        data = proposals.withdraw(conn, agent, str(args.get("proposal_id") or ""))
        return {"data": data, "text": _line(data)}
    if name == "list_events":
        data = events.feed(conn, agent, after=args.get("after"), limit=int(args.get("limit") or 100), matter=args.get("matter"))
        return {"data": data, "text": f"{len(data['events'])} changes; continue with after={data['next_after']}" + (" (more waiting)" if data["has_more"] else "")}
    kind = _kind_for(name)
    if kind is None:
        raise AgentError(404, "tool_unknown", f"There is no tool called {name}.")
    body = {k: v for k, v in args.items() if k in _COMMON or k == "payload"}
    made, replayed = proposals.create(conn, agent, {**body, "kind": kind})
    made = {**made, "replayed": replayed}
    return {"data": made, "text": ("Already proposed: " if replayed else "Proposed, waiting for a person: ") + _line(made)}


def _line(p: dict) -> str:
    who = (p.get("reviewer") or {}).get("name")
    d = p.get("decision") or {}
    tail = f" — {d.get('reason_code')}: {d.get('note')}" if d.get("reason_code") else ""
    return f"{p['proposal_id']} [{p['status']}] {p['kind']} on {p['matter']['number'] or p['matter']['matter_id']}: {p['summary']}" + \
        (f" (reviewer {who})" if who and p["status"] == "pending" else "") + tail
