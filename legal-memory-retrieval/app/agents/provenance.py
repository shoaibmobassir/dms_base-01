"""A proposal's provenance as W3C PROV (plan 35 C2; design docs/designs/agent-standards.md §C2 and §R).

What a firm shows a client, an insurer or a regulator when asked "who decided this, and from what": the agent proposed
for a lawyer, using these sources; these people approved; this record was made. It is the supervision record ABA
Formal Opinion 512 and the EU AI Act Art. 14 (human oversight) look for.

Two forms of the same facts:

- ``prov``: PROV-JSON (W3C member submission, 2013) using the PROV-O terms ``used``, ``wasGeneratedBy``,
  ``wasAssociatedWith``, ``actedOnBehalfOf``, ``wasDerivedFrom``, ``wasAttributedTo``, ``wasInformedBy``;
- ``html``: a printable page in words.

Only identifiers, kinds, times and decisions are exported — never the proposal's text, quotes or notes (the record
is often sent outside the firm; the content is read in the product under its access rules). A source the requester
cannot open is counted, never named or identified. Implemented from the W3C texts; no code copied.
"""
from __future__ import annotations

import html
from datetime import datetime
from typing import Any

from app.agents import AgentError
from app.context import permits

NS = "urn:precentis:"
_RESULT_ENTITY = {"note_id": "note", "deadline_id": "deadline", "event_id": "event", "document_id": "document", "batch_id": "upload"}
_AUTO_POLICY = {"matter.note": "agents.notes_review", "matter.timeline_event": "agents.notes_review"}


def _q(name: str) -> dict[str, str]:
    """A typed qualified name, as PROV-JSON writes values of prov:type and prov:role."""
    return {"$": name, "type": "prov:QUALIFIED_NAME"}


def _t(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() if isinstance(value, datetime) else str(value)


def _automatic(row: dict) -> bool:
    return (not row.get("approvals")) and not row.get("attested") and bool(row.get("decided_by")) \
        and row["status"] in ("applying", "applied", "failed")


def facts(conn, me: str, row: dict) -> dict[str, Any]:
    """What happened to a proposal, as plain data both forms are built from."""
    agent = conn.execute("SELECT agent_id, name FROM agents WHERE agent_id = %s", (row["agent_id"],)).fetchone()
    people = {r["member_id"]: r["name"] for r in conn.execute(
        "SELECT member_id, name FROM members WHERE member_id = ANY(%s)",
        ([m for m in {row["on_behalf_of"], row.get("decided_by"), *[a["by"] for a in row.get("approvals") or []]} if m],)).fetchall()}
    sources, hidden = [], 0
    for g in row["grounding"] or []:
        if not permits.may_read(conn, me, g["item_id"]):
            hidden += 1
            continue
        sources.append({"item_id": g["item_id"], "title": g.get("title"), "version_id": g.get("version_id"),
                        "version_number": g.get("version_number"), "origin": g.get("origin"), "supports": g.get("supports")})
    approvals = [{"by": a["by"], "name": people.get(a["by"]), "at": a.get("at"), "edited_fields": a.get("edited_fields") or [],
                  "has_note": bool(a.get("note"))} for a in row.get("approvals") or []]
    created = None
    if row["status"] == "applied" and isinstance(row.get("result"), dict):
        for key, kind in _RESULT_ENTITY.items():
            if row["result"].get(key):
                created = {"kind": kind, "id": str(row["result"][key])}
                break
    matter = conn.execute("SELECT matter_id, matter_number, title FROM matters WHERE matter_id = %s", (row["matter_id"],)).fetchone()
    return {
        "proposal_id": row["proposal_id"], "kind": row["kind"], "status": row["status"],
        "matter": {"matter_id": row["matter_id"], "number": matter["matter_number"] if matter else None, "title": matter["title"] if matter else None},
        "agent": {"agent_id": row["agent_id"], "name": agent["name"] if agent else None},
        "on_behalf_of": {"member_id": row["on_behalf_of"], "name": people.get(row["on_behalf_of"])},
        "proposed_at": _t(row["created_at"]), "decided_at": _t(row.get("decided_at")),
        "decided_by": {"member_id": row.get("decided_by"), "name": people.get(row.get("decided_by"))} if row.get("decided_by") else None,
        "reason_code": row.get("reason_code"), "attested": bool(row.get("attested")),
        "sources_opened": list(row.get("sources_opened") or []), "required_approvals": row.get("required_approvals", 1),
        "approvals": approvals, "automatic": _automatic(row), "auto_policy": _AUTO_POLICY.get(row["kind"]),
        "sources": sources, "sources_not_shown": hidden, "created": created, "error_code": row.get("error_code"),
    }


def to_prov(f: dict[str, Any]) -> dict[str, Any]:
    """PROV-JSON. Every relation has a blank-node id; every id a relation names is declared."""
    pid = f["proposal_id"]
    doc: dict[str, Any] = {
        "prefix": {"precentis": NS, "xsd": "http://www.w3.org/2001/XMLSchema#", "prov": "http://www.w3.org/ns/prov#"},
        "entity": {}, "activity": {}, "agent": {},
        "used": {}, "wasGeneratedBy": {}, "wasAssociatedWith": {}, "actedOnBehalfOf": {}, "wasDerivedFrom": {},
        "wasAttributedTo": {}, "wasInformedBy": {},
    }
    n = 0

    def rel(kind: str, **members: Any) -> None:
        nonlocal n
        n += 1
        doc[kind][f"_:r{n}"] = {k.replace("prov_", "prov:"): v for k, v in members.items() if v is not None}

    agent_id = f"precentis:agent/{f['agent']['agent_id']}"
    person_id = f"precentis:member/{f['on_behalf_of']['member_id']}"
    doc["agent"][agent_id] = {"prov:type": _q("prov:SoftwareAgent"), "prov:label": f["agent"]["name"]}
    doc["agent"][person_id] = {"prov:type": _q("prov:Person"), "prov:label": f["on_behalf_of"]["name"]}

    propose = f"precentis:proposal/{pid}"
    record = f"precentis:proposal-record/{pid}"
    doc["activity"][propose] = {"prov:type": _q("precentis:Proposing"), "prov:startTime": f["proposed_at"], "precentis:kind": f["kind"],
                                "precentis:matter": f["matter"]["matter_id"]}
    doc["entity"][record] = {"prov:type": _q("precentis:Proposal"), "precentis:status": f["status"],
                             "precentis:requiredApprovals": f["required_approvals"], "precentis:sourcesNotShown": f["sources_not_shown"]}
    rel("wasAssociatedWith", prov_activity=propose, prov_agent=agent_id, prov_role=_q("precentis:proposer"))
    rel("actedOnBehalfOf", prov_delegate=agent_id, prov_responsible=person_id, prov_activity=propose)
    rel("wasGeneratedBy", prov_entity=record, prov_activity=propose, prov_time=f["proposed_at"])

    source_ids = []
    for s in f["sources"]:
        sid = f"precentis:version/{s['version_id']}" if s.get("version_id") else f"precentis:document/{s['item_id']}"
        source_ids.append(sid)
        doc["entity"][sid] = {"prov:type": _q("precentis:SourceVersion" if s.get("version_id") else "precentis:Source"),
                              "prov:label": s.get("title"), "precentis:document": s["item_id"], "precentis:versionNumber": s.get("version_number"),
                              "precentis:origin": s.get("origin")}
        rel("used", prov_activity=propose, prov_entity=sid, prov_time=f["proposed_at"])

    last_decision = None
    for i, a in enumerate(f["approvals"], start=1):
        act = f"precentis:approval/{pid}/{i}"
        who = f"precentis:member/{a['by']}"
        doc["agent"].setdefault(who, {"prov:type": _q("prov:Person"), "prov:label": a["name"]})
        doc["activity"][act] = {"prov:type": _q("precentis:Approval"), "prov:startTime": a["at"], "precentis:ordinal": i,
                                "precentis:editedFields": a["edited_fields"], "precentis:hasNote": a["has_note"],
                                "precentis:attested": f["attested"] if i == len(f["approvals"]) else True,
                                "precentis:sourcesOpened": f["sources_opened"] if i == len(f["approvals"]) else []}
        rel("used", prov_activity=act, prov_entity=record, prov_time=a["at"])
        rel("wasAssociatedWith", prov_activity=act, prov_agent=who, prov_role=_q("precentis:approver"))
        last_decision = act
    if f["automatic"]:
        act = f"precentis:approval/{pid}/auto"
        policy = f"precentis:policy/{f['auto_policy'] or 'firm'}"
        doc["agent"][policy] = {"prov:type": _q("prov:SoftwareAgent"), "prov:label": "The firm's automatic-approval setting"}
        doc["activity"][act] = {"prov:type": _q("precentis:AutomaticApproval"), "prov:startTime": f["decided_at"]}
        rel("used", prov_activity=act, prov_entity=record, prov_time=f["decided_at"])
        rel("wasAssociatedWith", prov_activity=act, prov_agent=policy, prov_role=_q("precentis:auto_approval"))
        rel("actedOnBehalfOf", prov_delegate=policy, prov_responsible=person_id, prov_activity=act)
        last_decision = act
    if f["status"] in ("rejected", "changes_requested") and f["decided_by"]:
        act = f"precentis:decision/{pid}"
        who = f"precentis:member/{f['decided_by']['member_id']}"
        doc["agent"].setdefault(who, {"prov:type": _q("prov:Person"), "prov:label": f["decided_by"]["name"]})
        doc["activity"][act] = {"prov:type": _q("precentis:Rejection" if f["status"] == "rejected" else "precentis:SendBack"),
                                "prov:startTime": f["decided_at"], "precentis:reasonCode": f["reason_code"]}
        rel("used", prov_activity=act, prov_entity=record, prov_time=f["decided_at"])
        rel("wasAssociatedWith", prov_activity=act, prov_agent=who, prov_role=_q("precentis:reviewer"))

    if f["created"]:
        apply = f"precentis:apply/{pid}"
        made = f"precentis:{f['created']['kind']}/{f['created']['id']}"
        maker = f"precentis:member/{f['decided_by']['member_id']}" if f["decided_by"] else person_id
        doc["activity"][apply] = {"prov:type": _q("precentis:Applying"), "prov:startTime": f["decided_at"]}
        doc["entity"][made] = {"prov:type": _q(f"precentis:{f['created']['kind'].capitalize()}")}
        rel("wasGeneratedBy", prov_entity=made, prov_activity=apply, prov_time=f["decided_at"])
        rel("wasDerivedFrom", prov_generatedEntity=made, prov_usedEntity=record, prov_activity=apply)
        for sid in source_ids:
            rel("wasDerivedFrom", prov_generatedEntity=made, prov_usedEntity=sid)
        rel("wasAttributedTo", prov_entity=made, prov_agent=maker)
        if f["decided_by"]:
            doc["agent"].setdefault(maker, {"prov:type": _q("prov:Person"), "prov:label": f["decided_by"]["name"]})
            rel("wasAssociatedWith", prov_activity=apply, prov_agent=maker, prov_role=_q("precentis:approver"))
        if last_decision:
            rel("wasInformedBy", prov_informed=apply, prov_informant=last_decision)
    # Drop empty values (PROV-JSON has no null) and empty relation groups.
    for group in ("entity", "activity", "agent"):
        for key, attrs in doc[group].items():
            doc[group][key] = {k: v for k, v in attrs.items() if v is not None}
    return {k: v for k, v in doc.items() if v or k == "prefix"}


_KIND_WORDS = {"matter.note": "a matter note", "matter.deadline": "a deadline", "matter.timeline_event": "a chronology entry",
               "document.draft": "a draft document"}
_STATUS_WORDS = {"pending": "waiting for a decision", "applying": "being made", "applied": "approved and made", "failed": "approved, but the change failed",
                 "rejected": "rejected", "changes_requested": "sent back for changes", "withdrawn": "withdrawn by the agent", "expired": "expired unseen"}


def _when(value: Any) -> str:
    """A time for people: 28 Oct 2026, 05:45 UTC."""
    if not value:
        return ""
    try:
        from datetime import timezone

        t = datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)
        return t.strftime("%-d %b %Y, %H:%M UTC")
    except ValueError:
        return str(value)


def to_html(f: dict[str, Any]) -> str:
    """The supervision record in words. Every value is escaped; the page has no scripts or outside resources."""
    e = lambda v: html.escape("" if v is None else str(v))  # noqa: E731
    rows = [("Proposal", f["proposal_id"]), ("What", _KIND_WORDS.get(f["kind"], f["kind"])),
            ("Matter", f"{f['matter']['number'] or f['matter']['matter_id']} — {f['matter']['title'] or ''}"),
            ("Proposed by", f"{f['agent']['name']} (AI agent {f['agent']['agent_id']})"),
            ("Acting for", f"{f['on_behalf_of']['name']} ({f['on_behalf_of']['member_id']})"),
            ("Proposed at", _when(f["proposed_at"])), ("Outcome", _STATUS_WORDS.get(f["status"], f["status"])),
            ("Approvals required", f["required_approvals"])]
    decisions = []
    for i, a in enumerate(f["approvals"], start=1):
        changed = ", ".join(a["edited_fields"]) or "nothing"
        decisions.append(f"<li>Approval {i}: {e(a['name'])} ({e(a['by'])}) at {e(_when(a['at']))}; changed {e(changed)}"
                         f"{'; left a note' if a['has_note'] else ''}.</li>")
    if f["automatic"]:
        decisions.append(f"<li>Approved automatically under the firm's setting {e(f['auto_policy'] or '')} at {e(_when(f['decided_at']))}, "
                         f"in the name of {e(f['on_behalf_of']['name'])}. No person reviewed it before it was made.</li>")
    if f["status"] in ("rejected", "changes_requested") and f["decided_by"]:
        decisions.append(f"<li>{'Rejected' if f['status'] == 'rejected' else 'Sent back'} by {e(f['decided_by']['name'])} at "
                         f"{e(_when(f['decided_at']))} (reason: {e(f['reason_code'])}).</li>")
    if f["approvals"]:
        decisions.append(f"<li>The approver confirmed they had reviewed the proposal and its sources: {'yes' if f['attested'] else 'no'}; "
                         f"sources they opened: {e(', '.join(f['sources_opened']) or 'none recorded')}.</li>")
    sources = [f"<li>{e(s['title'])} ({e(s['item_id'])}{', version ' + e(s['version_number']) if s.get('version_number') else ''}"
               f"{', from outside the firm' if s.get('origin') == 'received' else ''})</li>" for s in f["sources"]]
    if f["sources_not_shown"]:
        sources.append(f"<li>{f['sources_not_shown']} source(s) you cannot open.</li>")
    made = f"{f['created']['kind']} {f['created']['id']}" if f["created"] else "nothing"
    table = "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in rows)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Supervision record {e(f['proposal_id'])}</title>
<style>body{{font:14px/1.5 Georgia,serif;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#111}}th{{text-align:left;padding-right:1rem;
vertical-align:top}}h1{{font-size:1.3rem}}h2{{font-size:1.05rem;margin-top:1.5rem}}small{{color:#555}}</style></head><body>
<h1>Supervision record</h1><small>An AI agent proposed; people decided. Generated by Precentis from the proposal record.</small>
<table>{table}</table><h2>Decisions</h2><ul>{''.join(decisions) or '<li>None yet.</li>'}</ul>
<h2>Sources the agent relied on</h2><ul>{''.join(sources) or '<li>None cited.</li>'}</ul>
<h2>What was made</h2><p>{e(made)}</p></body></html>"""


def export(conn, me: str | None, proposal_id: str, fmt: str) -> tuple[str, Any]:
    """(media type, body) for a proposal the person may read, in ``prov`` or ``html``."""
    from app.agents import proposals

    if fmt not in ("prov", "html"):
        raise AgentError(422, "payload_invalid", "format is prov or html", field="format")
    row = proposals._reviewer_row(conn, me, proposal_id)
    f = facts(conn, me, row)
    if fmt == "html":
        return "text/html; charset=utf-8", to_html(f)
    return "application/json", to_prov(f)
