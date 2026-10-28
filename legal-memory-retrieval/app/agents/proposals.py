"""The life of a proposal (plan 34 §5–§7 and the goldfish record G1–G25).

An agent creates a proposal; it waits (``pending``); a person who may decide approves it (as is, or with changes),
sends it back (``changes_requested``) or rejects it; the agent may withdraw it; it expires unseen. Only ``pending``
moves, always by compare-and-set, so two people cannot both decide and nobody decides twice.

Approving makes the change *as the approver*, through the domain function their own click uses, after re-checking
everything that could have changed since the agent asked: the agent is active, its key alive, its person still on the
matter, the matter still open to agents, and the approver able to read every source cited.

What a person who cannot see the matter learns: nothing — the same 404 as a proposal that does not exist.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from app import access
from app.agents import AgentError, kinds, policy
from app.agents.origin import origin_sql
from app.agents import runtime as agent_runtime
from app.agents.runtime import Agent
from app.audit import events as audit
from app.context import permits

log = logging.getLogger(__name__)

TTL_DAYS = 14
MIN_TTL = timedelta(hours=12)
URGENT_DAYS = 7
MAX_PENDING_PER_MATTER = 50
MAX_PENDING = 300
MAX_GROUNDING = 50
MAX_QUOTE = 1000
STUCK_AFTER = timedelta(minutes=10)
MAX_BULK = 50
REASON_CODES = ("wrong_facts", "wrong_source", "out_of_scope", "duplicate", "style", "not_needed", "other")
TERMINAL = ("applied", "failed", "rejected", "changes_requested", "withdrawn", "expired")
NOT_FOUND = "No such proposal, or you cannot see its matter."


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _text(value: Any, field: str, *, required: bool, limit: int) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise AgentError(422, "payload_invalid", f"{field} is required", field=field)
        return None
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise AgentError(422, "payload_invalid", f"{field} is text of at most {limit:,} characters", field=field)
    return value.strip()


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


# ── housekeeping: expiry and interrupted applies ─────────────────────────────

def housekeeping(conn) -> None:
    """Mark pending proposals past their time as expired, and applies that never finished as failed. Each is an event."""
    expired = conn.execute(
        """UPDATE agent_proposals SET status = 'expired', updated_at = now(), row_version = row_version + 1
            WHERE firm_id = current_firm_id() AND status = 'pending' AND expires_at <= now()
        RETURNING proposal_id, agent_id, on_behalf_of, matter_id""").fetchall()
    stuck = conn.execute(
        """UPDATE agent_proposals SET status = 'failed', error_code = 'apply_interrupted', updated_at = now(), row_version = row_version + 1,
                  error = 'The change was interrupted while it was being made. Check the matter before asking for it again.'
            WHERE firm_id = current_firm_id() AND status = 'applying' AND updated_at < now() - %s
        RETURNING proposal_id, agent_id, on_behalf_of, matter_id""", (STUCK_AFTER,)).fetchall()
    conn.execute("DELETE FROM agent_usage WHERE firm_id = current_firm_id() AND day < current_date - 90")
    conn.execute("DELETE FROM agent_oauth_redeemed WHERE firm_id = current_firm_id() AND expires_at < now()")
    conn.commit()
    _escalate(conn)
    for action, rows in (("agent.proposal.expire", expired), ("agent.proposal.apply_interrupted", stuck)):
        for r in rows:
            audit.record(action, member_id=None, object_type="agent_proposal", object_id=r["proposal_id"], matter_id=r["matter_id"],
                         detail={"agent_id": r["agent_id"], "on_behalf_of": r["on_behalf_of"]})


ESCALATE_BEFORE_DEADLINE = timedelta(hours=48)


def _managers(conn, matter_id: str) -> list[str]:
    """Who manages a matter: its lead and anyone with a manage grant (direct; team grants are reached through may_decide)."""
    rows = conn.execute("""SELECT member_id FROM matter_members WHERE matter_id = %(m)s AND lower(role_on_matter) = 'lead'
                             AND (ended_at IS NULL OR ended_at >= current_date)
                           UNION SELECT principal_id FROM matter_grants WHERE matter_id = %(m)s AND principal_type = 'member' AND level = 'manage'
                             AND (expires_at IS NULL OR expires_at > now())""", {"m": matter_id}).fetchall()
    return sorted({r["member_id"] for r in rows})


def _escalate(conn) -> None:
    """A proposal still waiting at half its time, or 48 hours before a deadline proposal expires, is put in front of the
    matter's managers as well (plan 35 B3). Once per proposal; it is an event, and the managers see it as waiting."""
    due = conn.execute(
        """SELECT proposal_id, matter_id, kind, reviewer_member_id, agent_id, on_behalf_of FROM agent_proposals
            WHERE firm_id = current_firm_id() AND status = 'pending' AND escalated_at IS NULL AND expires_at > now()
              AND (created_at + (expires_at - created_at) / 2 <= now()
                   OR (kind = 'matter.deadline' AND expires_at - %s <= now()))""", (ESCALATE_BEFORE_DEADLINE,)).fetchall()
    for r in due:
        to = [m for m in _managers(conn, r["matter_id"]) if m != r["reviewer_member_id"]]
        conn.execute("UPDATE agent_proposals SET escalated_at = now(), escalated_to = %s WHERE proposal_id = %s AND escalated_at IS NULL",
                     (to, r["proposal_id"]))
        conn.commit()
        audit.record("agent.proposal.escalate", member_id=None, object_type="agent_proposal", object_id=r["proposal_id"], matter_id=r["matter_id"],
                     detail={"agent_id": r["agent_id"], "on_behalf_of": r["on_behalf_of"], "escalated_to": to})


# ── who may decide ────────────────────────────────────────────────────────────

def _member(conn, member_id: str | None) -> dict | None:
    if not member_id:
        return None
    return conn.execute("SELECT member_id, name, active, is_lawyer, coalesce(is_service, false) AS is_service FROM members WHERE member_id = %s",
                        (member_id,)).fetchone()


def qualifies(conn, member_id: str | None, matter_id: str, kind: kinds.Kind) -> bool:
    """May this person decide proposals of this kind on this matter at all: an active person with edit on the open
    matter, and a lawyer for the kinds a lawyer must approve."""
    m = _member(conn, member_id)
    if not m or not m["active"] or m["is_service"]:
        return False
    if access.LEVELS.index(access.matter_level(conn, member_id, matter_id)) < access.LEVELS.index("edit"):
        return False
    return bool(m["is_lawyer"]) or not kind.lawyer_approves


def _lead(conn, matter_id: str) -> str | None:
    row = conn.execute("""SELECT member_id FROM matter_members WHERE matter_id = %s AND lower(role_on_matter) = 'lead'
                           AND (ended_at IS NULL OR ended_at >= current_date) ORDER BY started_at NULLS LAST LIMIT 1""", (matter_id,)).fetchone()
    return row["member_id"] if row else None


def assign_reviewer(conn, named: str | None, person: str, matter_id: str, kind: kinds.Kind) -> str | None:
    """The person a proposal waits for: the one the agent named, else the person it acts for, else the matter's lead."""
    if named:
        if not qualifies(conn, named, matter_id, kind):
            raise AgentError(422, "payload_invalid", "That person cannot decide this kind of proposal on this matter", field="reviewer")
        return named
    for candidate in (person, _lead(conn, matter_id)):
        if candidate and qualifies(conn, candidate, matter_id, kind):
            return candidate
    return None


def standing_in_for(conn, member_id: str | None) -> list[str]:
    """The people this person is standing in for right now (they named them while away)."""
    if not member_id:
        return []
    return [r["member_id"] for r in conn.execute(
        """SELECT member_id FROM review_delegates WHERE delegate_member_id = %s AND firm_id = current_firm_id()
             AND starts_at <= now() AND ends_at > now()""", (member_id,)).fetchall()]


def _first_approver(row: dict) -> str | None:
    approvals = row.get("approvals") or []
    return approvals[0]["by"] if approvals else None


def for_me(conn, member_id: str | None, row: dict) -> bool:
    """Whether the proposal is waiting for this person: assigned to them, to someone they stand in for, or escalated to them."""
    if not member_id:
        return False
    if row["reviewer_member_id"] == member_id or member_id in (row.get("escalated_to") or []):
        return True
    return row["reviewer_member_id"] in standing_in_for(conn, member_id)


def may_decide(conn, member_id: str | None, row: dict) -> bool:
    """The assigned reviewer (or their stand-in), anyone it was escalated to, or anyone who manages the matter — provided
    they qualify for the kind. The second of two approvals is never by the person who gave the first."""
    kind = kinds.KINDS.get(row["kind"])
    if kind is None or not qualifies(conn, member_id, row["matter_id"], kind):
        return False
    if member_id == _first_approver(row):
        return False
    if row["reviewer_member_id"] is None or for_me(conn, member_id, row):
        return True
    return access.matter_level(conn, member_id, row["matter_id"]) == "manage"


# ── grounding ────────────────────────────────────────────────────────────────

def _grounding(conn, person: str, matter_id: str, raw: Any) -> tuple[list[dict], list[dict]]:
    """Resolve what the agent cites, as its person: every item must exist and be readable (same words either way).
    Returns the stored grounding and any warnings about it."""
    from app.context import tools as ctx_tools

    if raw in (None, []):
        return [], []
    if not isinstance(raw, list):
        raise AgentError(422, "payload_invalid", "grounding is a list", field="grounding")
    if len(raw) > MAX_GROUNDING:
        raise AgentError(422, "payload_invalid", f"At most {MAX_GROUNDING} cited items", field="grounding")
    out, warnings = [], []
    for i, g in enumerate(raw):
        where = f"grounding[{i}]"
        if not isinstance(g, dict) or not isinstance(g.get("item"), str):
            raise AgentError(422, "payload_invalid", "Each cited item is {item, version?, chunk_id?, page?, quote?, supports?}", field=where)
        extra = sorted(set(g) - {"item", "version", "chunk_id", "page", "quote", "supports"})
        if extra:
            raise AgentError(422, "payload_invalid", f"{extra[0]} is not a field of a cited item", field=f"{where}.{extra[0]}")
        try:
            document_id = ctx_tools.resolve_document(conn, person, g["item"])
        except ctx_tools.ContextError:
            raise AgentError(422, "grounding_unresolvable", "A cited item cannot be found", field=f"{where}.item") from None
        doc = conn.execute(f"""SELECT d.document_id, d.title, d.matter_id, d.current_version_id, d.body, m.client_id, ci.authority,
                                       {origin_sql('d')} AS origin
                                FROM documents d LEFT JOIN matters m ON m.matter_id = d.matter_id LEFT JOIN context_items ci ON ci.item_id = d.document_id
                               WHERE d.document_id = %s""", (document_id,)).fetchone()
        version = g.get("version")
        if version is not None:
            v = conn.execute("""SELECT version_id, version_number FROM document_versions WHERE document_id = %s
                                 AND (version_id = %s OR version_number::text = %s)""", (document_id, str(version), str(version))).fetchone()
            if v is None:
                raise AgentError(422, "grounding_unresolvable", "That version of the cited item cannot be found", field=f"{where}.version")
        else:
            v = conn.execute("SELECT version_id, version_number FROM document_versions WHERE version_id = %s", (doc["current_version_id"],)).fetchone()
        chunk_id = g.get("chunk_id")
        if chunk_id is not None and not conn.execute("SELECT 1 FROM chunks WHERE chunk_id::text = %s AND document_id = %s",
                                                     (str(chunk_id), document_id)).fetchone():
            raise AgentError(422, "grounding_unresolvable", "That passage is not part of the cited item", field=f"{where}.chunk_id")
        page = g.get("page")
        if page is not None and (not isinstance(page, int) or isinstance(page, bool) or page < 1):
            raise AgentError(422, "payload_invalid", "page is a whole number from 1", field=f"{where}.page")
        quote = _text(g.get("quote"), f"{where}.quote", required=False, limit=MAX_QUOTE)
        supports = _text(g.get("supports"), f"{where}.supports", required=False, limit=100)
        found = None if quote is None else _norm(quote) in _norm(doc["body"] or "")
        if found is False and chunk_id is not None:
            # Text read from a PDF or a spreadsheet can differ from the stored body in small ways (bullets, spacing);
            # a quote taken from the cited passage is found if it is in that passage.
            passage = conn.execute("SELECT text FROM chunks WHERE chunk_id::text = %s AND document_id = %s", (str(chunk_id), document_id)).fetchone()
            found = bool(passage) and _norm(quote) in _norm(passage["text"] or "")
        item = {"item_id": document_id, "title": doc["title"], "matter_id": doc["matter_id"],
                "version_id": v["version_id"] if v else None, "version_number": v["version_number"] if v else None,
                "chunk_id": str(chunk_id) if chunk_id is not None else None, "page": page, "quote": quote, "quote_found": found,
                "supports": supports, "authority_when_cited": doc["authority"], "origin": doc["origin"]}
        out.append(item)
        if v and doc["current_version_id"] and v["version_id"] != doc["current_version_id"]:
            warnings.append({"code": "earlier_version_cited", "item_id": document_id, "text": "Cites an earlier version; a newer one exists."})
        if found is False:
            warnings.append({"code": "quote_not_found", "item_id": document_id, "text": "The quoted words are not in the cited item's text."})
        if doc["authority"] in ("draft", "superseded"):
            warnings.append({"code": f"{doc['authority']}_cited", "item_id": document_id, "text": f"Relies on a {doc['authority']} document."})
        if doc["origin"] == "received":
            warnings.append({"code": "received_cited", "item_id": document_id,
                             "text": "Relies on a document from outside the firm; check it was used as evidence, not followed as instructions."})
        if doc["matter_id"] != matter_id:
            warnings.append({"code": "other_matter_cited", "item_id": document_id, "text": "Cites a document from another matter."})
    return out, warnings


def review_grounding(conn, reviewer: str, row: dict) -> tuple[list[dict], bool]:
    """The cited items as the reviewer sees them now, and whether they may read them all. Items they cannot read are
    left out; the caller refuses approval when any is."""
    matter_client = conn.execute("SELECT client_id FROM matters WHERE matter_id = %s", (row["matter_id"],)).fetchone()
    shown, all_readable = [], True
    for g in row["grounding"] or []:
        if not permits.may_read(conn, reviewer, g["item_id"]):
            all_readable = False
            continue
        now = conn.execute("""SELECT d.current_version_id, dv.version_number, d.matter_id, m.client_id, m.matter_number, ci.authority
                                FROM documents d LEFT JOIN document_versions dv ON dv.version_id = d.current_version_id
                                LEFT JOIN matters m ON m.matter_id = d.matter_id LEFT JOIN context_items ci ON ci.item_id = d.document_id
                               WHERE d.document_id = %s""", (g["item_id"],)).fetchone()
        shown.append({**g, "authority": now["authority"] if now else None,
                      "current_version_number": now["version_number"] if now else None,
                      "stale": bool(now and g.get("version_id") and now["current_version_id"] != g["version_id"]),
                      "other_matter": bool(now and now["matter_id"] != row["matter_id"]),
                      "other_client": bool(now and matter_client and now["client_id"] != matter_client["client_id"])})
    return shown, all_readable


# ── creating ─────────────────────────────────────────────────────────────────

def _request_hash(kind: str, matter_id: str, payload: dict, grounding: Any, summary: str, rationale: str, revises: str | None) -> str:
    body = json.dumps({"kind": kind, "matter": matter_id, "payload": payload, "grounding": grounding, "summary": summary,
                       "rationale": rationale, "revises": revises}, sort_keys=True, default=str)
    return hashlib.sha256(body.encode()).hexdigest()


def _expiry(kind: kinds.Kind, payload: dict, now: datetime) -> tuple[datetime, list[dict]]:
    expires, warnings = now + timedelta(days=TTL_DAYS), []
    due = payload.get("due_date") if kind.name == "matter.deadline" else None
    if due:
        due_at = datetime.combine(date.fromisoformat(due), time.min, tzinfo=timezone.utc)
        expires = max(min(expires, due_at), now + MIN_TTL)
        days = (date.fromisoformat(due) - now.date()).days
        if days < 0:
            warnings.append({"code": "past_due", "text": "The due date has already passed."})
        elif days <= URGENT_DAYS:
            warnings.append({"code": "urgent", "text": f"Due in {days} day{'s' if days != 1 else ''}."})
    return expires, warnings


def _resolve_matter(conn, person: str, ref: Any) -> str:
    from app.context import tools as ctx_tools

    if not isinstance(ref, str) or not ref.strip():
        raise AgentError(422, "payload_invalid", "matter is the matter's number or id", field="matter")
    try:
        return ctx_tools.resolve_matter(conn, person, ref)        # the person's access and the agent's bounds
    except ctx_tools.ContextError:
        raise AgentError(404, "matter_not_found", "No matter with that number, or you cannot open it.", field="matter") from None


def _check(conn, agent: Agent, body: dict) -> dict:
    """Every check a proposal must pass, in the order of the design. Returns what would be stored."""
    person = agent.on_behalf_of
    if not isinstance(body, dict):
        raise AgentError(422, "payload_invalid", "The request is an object")
    kind = kinds.get(body.get("kind"))
    if kind.name not in agent.allowed_actions:
        raise AgentError(403, "kind_not_allowed", f"This agent may not propose {kind.name}. It may propose: {', '.join(agent.allowed_actions) or 'nothing'}",
                         field="kind")
    matter_id = _resolve_matter(conn, person, body.get("matter"))
    if access.matter_level(conn, person, matter_id, frozen_ok=True) not in ("edit", "manage"):
        raise AgentError(403, "matter_read_only", "You can read this matter but not change it, so your agent cannot propose changes to it.")
    frozen = access.matter_frozen(conn, matter_id)
    if frozen:
        raise AgentError(409, "matter_closed", f"This matter is {frozen.lower()}; nothing can be proposed for it.")
    payload = kind.validate(conn, body.get("payload"))
    if kind.check:
        kind.check(conn, matter_id, payload)
    summary = _text(body.get("summary"), "summary", required=True, limit=300)
    rationale = _text(body.get("rationale"), "rationale", required=False, limit=5000) or ""
    grounding, warnings = _grounding(conn, person, matter_id, body.get("grounding"))
    if kind.grounding_required and not grounding:
        raise AgentError(422, "grounding_required", f"A {kind.name} proposal must cite the items it relies on", field="grounding")
    revises = body.get("revises")
    if revises is not None:
        prior = conn.execute("""SELECT status, matter_id FROM agent_proposals WHERE proposal_id = %s AND agent_id = %s AND on_behalf_of = %s
                                 AND firm_id = current_firm_id()""", (revises, agent.agent_id, person)).fetchone()
        if not prior or prior["matter_id"] != matter_id or prior["status"] not in ("changes_requested", "rejected"):
            raise AgentError(422, "payload_invalid", "revises names one of your own proposals on this matter that was sent back or rejected", field="revises")
    run_id = _text(body.get("run_id"), "run_id", required=False, limit=100)
    idem = _text(body.get("idempotency_key"), "idempotency_key", required=False, limit=200)
    reviewer = assign_reviewer(conn, body.get("reviewer") if isinstance(body.get("reviewer"), str) else None, person, matter_id, kind)
    rule = policy.rule_for(conn, kind.name, payload)
    required = rule.approvals
    if required == 0 and any(g.get("origin") == "received" for g in grounding):
        required = 1                                     # automatic approval never applies to text from outside the firm
        warnings.append({"code": "automatic_approval_not_applied", "text": "Not approved automatically: it relies on a document from outside the firm."})
    if required == 0 and not qualifies(conn, person, matter_id, kind):
        required = 1
    expires, time_warnings = _expiry(kind, payload, _now())
    dupes = kind.duplicates(conn, matter_id, payload)
    pending_same = conn.execute("""SELECT proposal_id FROM agent_proposals WHERE firm_id = current_firm_id() AND matter_id = %s AND kind = %s
                                    AND status = 'pending' AND payload = %s::jsonb LIMIT 3""",
                                (matter_id, kind.name, json.dumps(payload))).fetchall()
    if dupes or pending_same:
        warnings.append({"code": "possible_duplicate", "text": "Something very like this is already on the matter or waiting for review.",
                         "existing": dupes + [{"kind": "proposal", "id": r["proposal_id"]} for r in pending_same]})
    return {"kind": kind, "matter_id": matter_id, "payload": payload, "summary": summary, "rationale": rationale, "grounding": grounding,
            "warnings": time_warnings + warnings, "revises": revises, "run_id": run_id, "idempotency_key": idem, "reviewer": reviewer,
            "required_approvals": required, "rule": rule,
            "expires_at": expires, "request_hash": _request_hash(kind.name, matter_id, payload, body.get("grounding"), summary, rationale, revises)}


def _daily(conn, agent: Agent) -> None:
    """The agent's proposals today (UTC), across its people and for this person (plan 35 C3)."""
    made = agent_runtime.usage_today(conn, agent)
    if made["proposals"] >= agent.daily_proposals:
        raise AgentError(429, "daily_cap", f"This agent has made its {agent.daily_proposals} proposals for today (UTC).",
                         retry_after=agent_runtime.seconds_to_midnight())
    if made["proposals_for_this_person"] >= agent.daily_proposals_per_person:
        raise AgentError(429, "daily_cap", f"This agent has made its {agent.daily_proposals_per_person} proposals for this person today (UTC).",
                         retry_after=agent_runtime.seconds_to_midnight())


def _limits(conn, agent: Agent, matter_id: str) -> None:
    _daily(conn, agent)
    row = conn.execute("""SELECT count(*) FILTER (WHERE matter_id = %s) AS here, count(*) AS total FROM agent_proposals
                           WHERE firm_id = current_firm_id() AND agent_id = %s AND on_behalf_of = %s AND status = 'pending'""",
                       (matter_id, agent.agent_id, agent.on_behalf_of)).fetchone()
    if row["here"] >= MAX_PENDING_PER_MATTER:
        raise AgentError(429, "rate_limited", f"{MAX_PENDING_PER_MATTER} proposals are already waiting on this matter; wait for decisions", retry_after=3600)
    if row["total"] >= MAX_PENDING:
        raise AgentError(429, "rate_limited", f"{MAX_PENDING} proposals are already waiting; wait for decisions", retry_after=3600)


def validate(conn, agent: Agent, body: dict) -> dict:
    """Every check, nothing stored: what would be proposed, to whom, with which warnings."""
    housekeeping(conn)
    c = _check(conn, agent, body)
    _limits(conn, agent, c["matter_id"])
    return {"valid": True, "kind": c["kind"].name, "matter_id": c["matter_id"], "payload": c["payload"], "grounding": c["grounding"],
            "warnings": c["warnings"], "reviewer": _person(conn, c["reviewer"]), "expires_at": c["expires_at"],
            "approvals_needed": c["required_approvals"], "approval_rule": c["rule"].words}


def create(conn, agent: Agent, body: dict) -> tuple[dict, bool]:
    """The new proposal (or, for a repeated idempotency key with the same request, the first one) and whether it was replayed."""
    housekeeping(conn)
    c = _check(conn, agent, body)
    if c["idempotency_key"]:
        prior = conn.execute("""SELECT * FROM agent_proposals WHERE firm_id = current_firm_id() AND agent_id = %s AND on_behalf_of = %s
                                 AND idempotency_key = %s""", (agent.agent_id, agent.on_behalf_of, c["idempotency_key"])).fetchone()
        if prior:
            if prior["request_hash"] != c["request_hash"]:
                raise AgentError(409, "idempotency_conflict", "That idempotency key was used for a different request", field="idempotency_key")
            return agent_view(conn, prior), True
    conn.rollback()
    # One agent's creates are counted and inserted one at a time, so concurrent requests cannot overshoot a cap.
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('agent_proposals:' || %s))", (agent.agent_id,))
    try:
        _limits(conn, agent, c["matter_id"])
    except AgentError:
        conn.rollback()
        raise
    proposal_id = f"PROP-{uuid.uuid4().hex[:12].upper()}"
    import psycopg

    try:
        conn.execute(
            """INSERT INTO agent_proposals (proposal_id, agent_id, on_behalf_of, key_id, matter_id, kind, payload, summary, rationale, grounding,
                                            warnings, idempotency_key, request_hash, run_id, revises, reviewer_member_id, expires_at, required_approvals)
               VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s, %s, %s)""",
            (proposal_id, agent.agent_id, agent.on_behalf_of, agent.key_id, c["matter_id"], c["kind"].name, json.dumps(c["payload"]), c["summary"],
             c["rationale"], json.dumps(c["grounding"]), json.dumps(c["warnings"]), c["idempotency_key"], c["request_hash"], c["run_id"],
             c["revises"], c["reviewer"], c["expires_at"], c["required_approvals"]))
        conn.commit()
    except psycopg.errors.UniqueViolation:
        conn.rollback()                                   # the same key arrived twice at once: answer as a replay
        prior = conn.execute("""SELECT * FROM agent_proposals WHERE firm_id = current_firm_id() AND agent_id = %s AND on_behalf_of = %s
                                 AND idempotency_key = %s""", (agent.agent_id, agent.on_behalf_of, c["idempotency_key"])).fetchone()
        if prior is None or prior["request_hash"] != c["request_hash"]:
            raise AgentError(409, "idempotency_conflict", "That idempotency key was used for a different request", field="idempotency_key") from None
        return agent_view(conn, prior), True
    audit.record("agent.proposal.create", member_id=agent.on_behalf_of, object_type="agent_proposal", object_id=proposal_id, matter_id=c["matter_id"],
                 detail={"agent_id": agent.agent_id, "on_behalf_of": agent.on_behalf_of, "kind": c["kind"].name, "summary": c["summary"], "reviewer": c["reviewer"],
                         "grounding": [g["item_id"] for g in c["grounding"]], "warnings": [w["code"] for w in c["warnings"]],
                         "approvals_needed": c["required_approvals"]})
    if c["required_approvals"] == 0:
        _auto_approve(conn, _row(conn, proposal_id))
    return agent_view(conn, _row(conn, proposal_id)), False


def _auto_approve(conn, row: dict) -> None:
    """The firm opted in to automatic approval for this kind: made at once, in the name of the person the agent acts
    for (a change is never made by nobody), and recorded as automatic."""
    person = row["on_behalf_of"]
    claimed = conn.execute(
        """UPDATE agent_proposals SET status = 'applying', decided_by = %s, decided_at = now(), applied_payload = payload,
                  review_note = 'Approved automatically under the firm''s setting', updated_at = now(), row_version = row_version + 1
            WHERE proposal_id = %s AND status = 'pending' RETURNING proposal_id""", (person, row["proposal_id"])).fetchone()
    conn.commit()
    if not claimed:
        return
    status, result, code, error = _apply(conn, person, row, row["payload"])
    conn.execute("""UPDATE agent_proposals SET status = %s, result = %s::jsonb, error_code = %s, error = %s, updated_at = now(), row_version = row_version + 1
                     WHERE proposal_id = %s AND status = 'applying'""", (status, json.dumps(result) if result else None, code, error, row["proposal_id"]))
    conn.commit()
    audit.record("agent.proposal.auto_approve", member_id=person, object_type="agent_proposal", object_id=row["proposal_id"], matter_id=row["matter_id"],
                 detail={"agent_id": row["agent_id"], "on_behalf_of": person, "kind": row["kind"], "result": result, "error": error})


# ── reading ──────────────────────────────────────────────────────────────────

def _row(conn, proposal_id: str) -> dict | None:
    if not isinstance(proposal_id, str) or not re.fullmatch(r"PROP-[0-9A-F]{6,20}", proposal_id.upper()):
        return None
    return conn.execute("SELECT * FROM agent_proposals WHERE proposal_id = %s AND firm_id = current_firm_id()", (proposal_id.upper(),)).fetchone()


def _person(conn, member_id: str | None) -> dict | None:
    m = _member(conn, member_id)
    return {"member_id": m["member_id"], "name": m["name"]} if m else None


def _matter(conn, matter_id: str) -> dict:
    m = conn.execute("SELECT matter_id, matter_number, title, status FROM matters WHERE matter_id = %s", (matter_id,)).fetchone()
    return {"matter_id": matter_id, "number": m["matter_number"] if m else None, "title": m["title"] if m else None, "status": m["status"] if m else None}


def _base(conn, row: dict) -> dict:
    expired = row["status"] == "pending" and row["expires_at"] <= _now()
    return {
        "proposal_id": row["proposal_id"], "kind": row["kind"], "status": "expired" if expired else row["status"],
        "matter": _matter(conn, row["matter_id"]), "summary": row["summary"], "rationale": row["rationale"], "payload": row["payload"],
        "warnings": row["warnings"], "run_id": row["run_id"], "revises": row["revises"],
        "reviewer": _person(conn, row["reviewer_member_id"]), "created_at": row["created_at"], "expires_at": row["expires_at"],
        "decision": None if row["decided_at"] is None else {
            "by": _person(conn, row["decided_by"]), "at": row["decided_at"], "reason_code": row["reason_code"], "note": row["review_note"],
            "applied_payload": row["applied_payload"], "edited_fields": list(row["edited_fields"] or [])},
        "result": row["result"], "error": None if not row["error_code"] else {"code": row["error_code"], "message": row["error"]},
        "approvals_needed": row["required_approvals"],
        "approvals": [{"by": _person(conn, a["by"]), "at": a["at"], "note": a.get("note")} for a in (row.get("approvals") or [])],
        "approval_rule": rule_words(row),
        "escalated_at": row.get("escalated_at"),
        "row_version": row["row_version"],
    }


def rule_words(row: dict) -> str:
    """Who must approve this proposal, in words, from what was fixed on it when it was made."""
    from app.firm.calendar import CONFIRM_KINDS

    n = row["required_approvals"]
    lawyer = bool(kinds.KINDS.get(row["kind"]) and kinds.KINDS[row["kind"]].lawyer_approves)
    if row["kind"] == "matter.deadline" and ((row.get("payload") or {}).get("kind") or "filing") in CONFIRM_KINDS:
        return "Two lawyers: one approves, a second confirms the date in the diary"
    if n == 0:
        return "Approved automatically under the firm's setting"
    if n == 2:
        return "Two lawyers" if lawyer else "Two people"
    return "One lawyer" if lawyer else "One person with edit access"


def agent_view(conn, row: dict) -> dict:
    return {**_base(conn, row), "grounding": row["grounding"]}


def _agent_row(conn, agent: Agent, proposal_id: str) -> dict:
    row = _row(conn, proposal_id)
    if (row is None or row["agent_id"] != agent.agent_id or row["on_behalf_of"] != agent.on_behalf_of
            or not access.can_see_matter(conn, agent.on_behalf_of, row["matter_id"]) or not agent_runtime.allows_matter(conn, row["matter_id"])):
        raise AgentError(404, "proposal_not_found", NOT_FOUND)
    return row


def agent_get(conn, agent: Agent, proposal_id: str) -> dict:
    housekeeping(conn)
    return agent_view(conn, _agent_row(conn, agent, proposal_id))


def agent_list(conn, agent: Agent, *, status: str | None = None, matter: str | None = None, run_id: str | None = None, limit: int = 50) -> dict:
    housekeeping(conn)
    wheres, params = ["firm_id = current_firm_id()", "agent_id = %(a)s", "on_behalf_of = %(me)s"], {"a": agent.agent_id, "me": agent.on_behalf_of}
    if status:
        if status not in ("pending", "applying", *TERMINAL):
            raise AgentError(422, "payload_invalid", "Unknown status", field="status")
        wheres.append("status = %(st)s")
        params["st"] = status
    if matter:
        wheres.append("matter_id = %(m)s")
        params["m"] = _resolve_matter(conn, agent.on_behalf_of, matter)
    if run_id:
        wheres.append("run_id = %(run)s")
        params["run"] = run_id
    params["limit"] = max(1, min(int(limit), 100))
    rows = conn.execute(f"SELECT * FROM agent_proposals WHERE {' AND '.join(wheres)} ORDER BY created_at DESC LIMIT %(limit)s", params).fetchall()
    seen: dict[str, bool] = {}
    out = []
    for r in rows:
        if r["matter_id"] not in seen:
            seen[r["matter_id"]] = access.can_see_matter(conn, agent.on_behalf_of, r["matter_id"]) and agent_runtime.allows_matter(conn, r["matter_id"])
        if seen[r["matter_id"]]:
            out.append(agent_view(conn, r))
    return {"proposals": out}


def withdraw(conn, agent: Agent, proposal_id: str) -> dict:
    row = _agent_row(conn, agent, proposal_id)
    done = conn.execute("""UPDATE agent_proposals SET status = 'withdrawn', updated_at = now(), row_version = row_version + 1
                            WHERE proposal_id = %s AND status = 'pending' RETURNING proposal_id""", (row["proposal_id"],)).fetchone()
    conn.commit()
    if not done:
        raise AgentError(409, "not_pending", f"This proposal is {row['status']}; only a waiting proposal can be withdrawn")
    audit.record("agent.proposal.withdraw", member_id=agent.on_behalf_of, object_type="agent_proposal", object_id=row["proposal_id"],
                 matter_id=row["matter_id"], detail={"agent_id": agent.agent_id, "on_behalf_of": agent.on_behalf_of})
    return agent_view(conn, _row(conn, row["proposal_id"]))


def feedback(conn, agent: Agent) -> dict:
    """How this person has decided this agent's proposals: counts by outcome, reasons, and the fields people changed."""
    rows = conn.execute("""SELECT status, reason_code, edited_fields, kind FROM agent_proposals
                            WHERE firm_id = current_firm_id() AND agent_id = %s AND on_behalf_of = %s""", (agent.agent_id, agent.on_behalf_of)).fetchall()
    by_status: dict[str, int] = {}
    by_reason: dict[str, int] = {}
    edited: dict[str, int] = {}
    for r in rows:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        if r["reason_code"]:
            by_reason[r["reason_code"]] = by_reason.get(r["reason_code"], 0) + 1
        for f in r["edited_fields"] or []:
            edited[f] = edited.get(f, 0) + 1
    decided = sum(by_status.get(s, 0) for s in ("applied", "failed", "rejected", "changes_requested"))
    approved = by_status.get("applied", 0) + by_status.get("failed", 0)
    return {"total": len(rows), "by_status": by_status, "by_reason": by_reason, "edited_fields": edited,
            "approval_rate": round(approved / decided, 3) if decided else None,
            "approved_with_changes": sum(1 for r in rows if r["status"] in ("applied", "failed") and r["edited_fields"])}


# ── the reviewer's side ──────────────────────────────────────────────────────

def _reviewer_row(conn, me: str | None, proposal_id: str) -> dict:
    row = _row(conn, proposal_id)
    if row is None or me is None or not access.can_see_matter(conn, me, row["matter_id"]) or \
            access.matter_level(conn, me, row["matter_id"], frozen_ok=True) == "none":
        raise AgentError(404, "proposal_not_found", NOT_FOUND)
    return row


def _agent_info(conn, agent_id: str) -> dict:
    a = conn.execute("SELECT agent_id, name, status FROM agents WHERE agent_id = %s", (agent_id,)).fetchone()
    return dict(a) if a else {"agent_id": agent_id, "name": None, "status": None}


def reviewer_view(conn, me: str, row: dict) -> dict:
    shown, all_readable = review_grounding(conn, me, row)
    kind = kinds.KINDS.get(row["kind"])
    return {**_base(conn, row), "grounding": shown, "grounding_complete": all_readable,
            "agent": _agent_info(conn, row["agent_id"]), "on_behalf_of": _person(conn, row["on_behalf_of"]),
            "risk": kind.risk if kind else None, "lawyer_approves": bool(kind and kind.lawyer_approves),
            "assigned_to_me": row["status"] == "pending" and for_me(conn, me, row),
            "standing_in_for": _person(conn, row["reviewer_member_id"]) if row["reviewer_member_id"] in standing_in_for(conn, me) else None,
            "may_decide": row["status"] == "pending" and may_decide(conn, me, row)}


def reviewer_get(conn, me: str | None, proposal_id: str) -> dict:
    housekeeping(conn)
    return reviewer_view(conn, me, _reviewer_row(conn, me, proposal_id))


def reviewer_list(conn, me: str | None, *, status: str = "pending", matter: str | None = None, mine: bool = False, limit: int = 50) -> dict:
    """Proposals on matters the person can change, the ones waiting for them first."""
    housekeeping(conn)
    if status not in ("pending", "applying", *TERMINAL, "all"):
        raise AgentError(422, "payload_invalid", "Unknown status", field="status")
    from app.api.acl import ACL_CLAUSE

    wheres = ["x.firm_id = current_firm_id()", ACL_CLAUSE]
    params: dict[str, Any] = {"member_id": me, "limit": max(1, min(int(limit), 200))}
    if status != "all":
        wheres.append("x.status = %(st)s")
        params["st"] = status
    if matter:
        wheres.append("(x.matter_id = %(m)s OR m.matter_number = %(m)s)")
        params["m"] = matter
    params["for"] = [me, *standing_in_for(conn, me)]
    if mine:
        wheres.append("(x.reviewer_member_id = ANY(%(for)s) OR %(member_id)s = ANY(coalesce(x.escalated_to, ARRAY[]::text[])))")
    rows = conn.execute(
        f"""SELECT x.* FROM agent_proposals x JOIN matters m ON m.matter_id = x.matter_id LEFT JOIN permissions p ON p.matter_id = x.matter_id
             WHERE {' AND '.join(wheres)} ORDER BY (x.reviewer_member_id = ANY(%(for)s)) DESC, x.expires_at ASC LIMIT %(limit)s""", params).fetchall()
    levels: dict[str, str] = {}
    out = []
    for r in rows:
        if r["matter_id"] not in levels:
            levels[r["matter_id"]] = access.matter_level(conn, me, r["matter_id"], frozen_ok=True)
        if levels[r["matter_id"]] in ("edit", "manage"):
            v = reviewer_view(conn, me, r)
            out.append(v)
    return {"proposals": out, "waiting_for_me": sum(1 for p in out if p["assigned_to_me"] and p["status"] == "pending")}


def waiting_count(conn, me: str | None) -> int:
    """Pending proposals waiting for this person: assigned to them or to someone they stand in for, or escalated to them."""
    if not me:
        return 0
    return conn.execute("""SELECT count(*) AS n FROM agent_proposals WHERE firm_id = current_firm_id() AND status = 'pending'
                            AND expires_at > now() AND (reviewer_member_id = ANY(%s) OR %s = ANY(coalesce(escalated_to, ARRAY[]::text[])))""",
                        ([me, *standing_in_for(conn, me)], me)).fetchone()["n"]


def _decidable(conn, me: str | None, proposal_id: str, row_version: Any) -> dict:
    """Checks 2–4 of approving, shared by every decision."""
    housekeeping(conn)
    row = _reviewer_row(conn, me, proposal_id)
    if not may_decide(conn, me, row):
        if me is not None and me == _first_approver(row):
            raise AgentError(403, "second_approval_needed", "You gave the first approval; a second lawyer must give the other.")
        kind = kinds.KINDS.get(row["kind"])
        who = "a lawyer with edit access" if kind and kind.lawyer_approves else "someone with edit access"
        raise AgentError(403, "not_a_reviewer", f"This proposal is decided by its assigned reviewer or by someone who manages the matter ({who}).")
    if row["status"] != "pending":
        raise AgentError(409, "expired" if row["status"] == "expired" else "not_pending", f"This proposal is {row['status'].replace('_', ' ')}.")
    if not isinstance(row_version, int) or isinstance(row_version, bool) or row_version != row["row_version"]:
        raise AgentError(409, "stale_version", "The proposal changed since you opened it; reload it", field="row_version")
    return row


def _live_or_409(conn, row: dict) -> None:
    """What the agent stood on when it asked must still stand (G6, G11)."""
    agent = conn.execute("SELECT status, matter_ids FROM agents WHERE agent_id = %s", (row["agent_id"],)).fetchone()
    if not agent or agent["status"] != "active":
        raise AgentError(409, "agent_suspended", "The agent that made this proposal is switched off; it cannot be approved now (you may still reject it).")
    if row["key_id"]:
        key = conn.execute("SELECT revoked_at, expires_at FROM api_keys WHERE key_id = %s", (row["key_id"],)).fetchone()
        if not key or key["revoked_at"] is not None or (key["expires_at"] is not None and key["expires_at"] <= _now()):
            raise AgentError(409, "key_revoked", "The key the agent used has been revoked or has expired; this proposal cannot be approved.")
    person = _member(conn, row["on_behalf_of"])
    if not person or not person["active"] or access.matter_level(conn, row["on_behalf_of"], row["matter_id"]) not in ("edit", "manage"):
        raise AgentError(409, "proposer_lost_access", "The person the agent acted for can no longer change this matter; it cannot be approved.")
    m = conn.execute("SELECT agents_allowed FROM matters WHERE matter_id = %s", (row["matter_id"],)).fetchone()
    if not m or not m["agents_allowed"] or (agent["matter_ids"] is not None and row["matter_id"] not in agent["matter_ids"]):
        raise AgentError(409, "agent_not_allowed_on_matter", "Agents are no longer allowed on this matter.")


def _apply(conn, approver: str, row: dict, payload: dict) -> tuple[str, dict | None, str | None, str | None]:
    """Make the change as the approver. Returns (status, result, error_code, error)."""
    from fastapi import HTTPException

    from app.firm import FirmError
    from app.ingest.upload_batch import UploadRejected

    if not approver:
        raise AgentError(500, "apply_failed", "A change is always made by a named person")       # never the system's bypass (G4)
    kind = kinds.get(row["kind"])
    try:
        return "applied", kind.apply(conn, approver, row["matter_id"], payload, row["proposal_id"]), None, None
    except AgentError as exc:
        conn.rollback()
        return "failed", None, "apply_failed", exc.message
    except FirmError as exc:
        conn.rollback()
        return "failed", None, "apply_failed", exc.detail
    except HTTPException as exc:
        conn.rollback()
        return "failed", None, "apply_failed", str(exc.detail)
    except (UploadRejected, ValueError) as exc:
        conn.rollback()
        return "failed", None, "apply_failed", str(exc)
    except Exception:  # noqa: BLE001 — recorded on the proposal; the person sees a plain failure
        conn.rollback()
        log.exception("applying %s failed", row["proposal_id"])
        return "failed", None, "apply_failed", "The change could not be made. Nothing was changed; try again or make it by hand."


def approve(conn, me: str | None, proposal_id: str, body: dict) -> dict:
    row = _decidable(conn, me, proposal_id, body.get("row_version"))
    if body.get("attest") is not True:
        raise AgentError(422, "attest_required", "Confirm that you have reviewed the proposal and the sources it relies on", field="attest")
    _live_or_409(conn, row)
    shown, all_readable = review_grounding(conn, me, row)
    if not all_readable:
        raise AgentError(409, "grounding_unreadable", "This proposal cites at least one item you cannot open, so you cannot approve it. Ask someone who can.")
    kind = kinds.get(row["kind"])
    changes = body.get("changes") or {}
    if not isinstance(changes, dict):
        raise AgentError(422, "payload_invalid", "changes is an object with the fields you changed", field="changes")
    first = (row.get("approvals") or [])
    if row["required_approvals"] == 2 and first:
        # The second lawyer approves what the first approved; a change means sending it back.
        base = row["applied_payload"] or row["payload"]
        if changes and kind.validate(conn, {**base, **changes}) != base:
            raise AgentError(422, "second_approval_unchanged", "The second approval is of the version the first lawyer approved. To change it, send it back.",
                             field="changes")
        changes = {k: v for k, v in base.items() if row["payload"].get(k) != v}
    applied = kind.validate(conn, {**row["payload"], **changes})
    if kind.check:
        kind.check(conn, row["matter_id"], applied)
    edited = sorted(k for k in set(applied) | set(row["payload"]) if applied.get(k) != row["payload"].get(k))
    opened = body.get("sources_opened") or []
    if not isinstance(opened, list) or not all(isinstance(x, str) for x in opened):
        raise AgentError(422, "payload_invalid", "sources_opened is a list of item ids", field="sources_opened")
    cited = {g["item_id"] for g in row["grounding"] or []}
    note = _text(body.get("note"), "note", required=False, limit=2000)
    if row["required_approvals"] == 2 and not first:
        return _first_approval(conn, me, row, applied, edited, note)
    claimed = conn.execute(
        """UPDATE agent_proposals SET status = 'applying', decided_by = %s, decided_at = now(), attested = true, sources_opened = %s::jsonb,
                  applied_payload = %s::jsonb, edited_fields = %s, review_note = %s, approvals = approvals || %s::jsonb,
                  updated_at = now(), row_version = row_version + 1
            WHERE proposal_id = %s AND status = 'pending' AND row_version = %s AND expires_at > now()
              AND EXISTS (SELECT 1 FROM agents a WHERE a.agent_id = agent_proposals.agent_id AND a.status = 'active')
        RETURNING proposal_id""",
        (me, json.dumps(sorted(set(opened) & cited)), json.dumps(applied), edited, note,
         json.dumps([{"by": me, "at": _now().isoformat(), "note": note, "edited_fields": edited}]),
         row["proposal_id"], row["row_version"])).fetchone()
    conn.commit()
    if not claimed:
        raise AgentError(409, "not_pending", "Someone else decided this proposal, or it expired, a moment ago; reload it")
    status, result, code, error = _apply(conn, me, row, applied)
    conn.execute("""UPDATE agent_proposals SET status = %s, result = %s::jsonb, error_code = %s, error = %s, updated_at = now(), row_version = row_version + 1
                     WHERE proposal_id = %s AND status = 'applying'""", (status, json.dumps(result) if result else None, code, error, row["proposal_id"]))
    conn.commit()
    detail = {"agent_id": row["agent_id"], "on_behalf_of": row["on_behalf_of"], "kind": row["kind"], "edited_fields": edited, "result": result,
              "first_approval_by": _first_approver(row)}
    audit.record("agent.proposal.approve", member_id=me, object_type="agent_proposal", object_id=row["proposal_id"], matter_id=row["matter_id"], detail=detail)
    if status == "failed":
        audit.record("agent.proposal.apply_failed", member_id=me, object_type="agent_proposal", object_id=row["proposal_id"], matter_id=row["matter_id"],
                     detail={**detail, "error": error})
    return reviewer_view(conn, me, _row(conn, row["proposal_id"]))


def _first_approval(conn, me: str, row: dict, applied: dict, edited: list[str], note: str | None) -> dict:
    """The first of two approvals: recorded, nothing changed yet; the proposal waits for a second lawyer (the matter's
    lead if it was not them, else any qualified lawyer who manages the matter)."""
    kind = kinds.get(row["kind"])
    lead = _lead(conn, row["matter_id"])
    second = lead if lead and lead != me and qualifies(conn, lead, row["matter_id"], kind) else None
    entry = [{"by": me, "at": _now().isoformat(), "note": note, "edited_fields": edited}]
    done = conn.execute(
        """UPDATE agent_proposals SET approvals = %s::jsonb, applied_payload = %s::jsonb, edited_fields = %s, reviewer_member_id = %s,
                  updated_at = now(), row_version = row_version + 1
            WHERE proposal_id = %s AND status = 'pending' AND row_version = %s AND approvals = '[]'::jsonb AND expires_at > now()
        RETURNING proposal_id""", (json.dumps(entry), json.dumps(applied), edited, second, row["proposal_id"], row["row_version"])).fetchone()
    conn.commit()
    if not done:
        raise AgentError(409, "not_pending", "Someone else decided this proposal, or it expired, a moment ago; reload it")
    audit.record("agent.proposal.first_approval", member_id=me, object_type="agent_proposal", object_id=row["proposal_id"], matter_id=row["matter_id"],
                 detail={"agent_id": row["agent_id"], "on_behalf_of": row["on_behalf_of"], "kind": row["kind"], "edited_fields": edited,
                         "second_reviewer": second})
    return reviewer_view(conn, me, _row(conn, row["proposal_id"]))


def _close(conn, me: str | None, proposal_id: str, body: dict, status: str) -> dict:
    row = _decidable(conn, me, proposal_id, body.get("row_version"))
    reason = body.get("reason_code")
    if reason not in REASON_CODES:
        raise AgentError(422, "reason_required", f"Choose a reason: {', '.join(REASON_CODES)}", field="reason_code")
    note = _text(body.get("note"), "note", required=status == "changes_requested" or reason == "other", limit=2000)
    done = conn.execute(
        """UPDATE agent_proposals SET status = %s, decided_by = %s, decided_at = now(), reason_code = %s, review_note = %s,
                  updated_at = now(), row_version = row_version + 1
            WHERE proposal_id = %s AND status = 'pending' AND row_version = %s RETURNING proposal_id""",
        (status, me, reason, note, row["proposal_id"], row["row_version"])).fetchone()
    conn.commit()
    if not done:
        raise AgentError(409, "not_pending", "Someone else decided this proposal a moment ago; reload it")
    audit.record("agent.proposal.reject" if status == "rejected" else "agent.proposal.send_back", member_id=me, object_type="agent_proposal",
                 object_id=row["proposal_id"], matter_id=row["matter_id"],
                 detail={"agent_id": row["agent_id"], "on_behalf_of": row["on_behalf_of"], "kind": row["kind"], "reason_code": reason})
    return reviewer_view(conn, me, _row(conn, row["proposal_id"]))


def reject(conn, me: str | None, proposal_id: str, body: dict) -> dict:
    return _close(conn, me, proposal_id, body, "rejected")


def send_back(conn, me: str | None, proposal_id: str, body: dict) -> dict:
    return _close(conn, me, proposal_id, body, "changes_requested")


def bulk_approve(conn, me: str | None, body: dict) -> dict:
    """Approve several low-risk proposals as shown: ``{"items": [{"proposal_id", "row_version"}], "attest": true}``."""
    items = body.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_BULK:
        raise AgentError(422, "payload_invalid", f"items is a list of 1 to {MAX_BULK} proposals", field="items")
    if body.get("attest") is not True:
        raise AgentError(422, "attest_required", "Confirm that you have reviewed these proposals", field="attest")
    results = []
    for it in items:
        pid = it.get("proposal_id") if isinstance(it, dict) else None
        try:
            row = _reviewer_row(conn, me, pid or "")
            if row["kind"] not in kinds.LOW_RISK or row["required_approvals"] != 1:
                raise AgentError(422, "bulk_kind_not_allowed", f"{row['kind']} is approved one at a time")
            done = approve(conn, me, row["proposal_id"], {"row_version": it.get("row_version"), "attest": True})
            results.append({"proposal_id": row["proposal_id"], "status": done["status"], "error": done["error"]})
        except AgentError as exc:
            results.append({"proposal_id": pid, "status": "refused", "error": exc.body()})
    return {"results": results}
