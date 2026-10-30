#!/usr/bin/env python3
"""Put real work in the investor's Approvals queue (plan 36): two AI agents, connected with the investor's access,
propose notes and a court deadline on the matters they can see, over MCP, the way any outside agent would.

    python scripts/demo_agent_proposals.py https://<domain> <credentials.md> --person investor@asterrowe.example --admin <email>

The admin registers the agents (once); the person connects each (an agent key that acts for them); the agents read the
matter and propose what the case file's extras say (scripts/case_corpus.py, cached locally). Nothing changes on a
matter until the person approves. Prints only a summary.
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import case_corpus as CC  # noqa: E402
import e2e_production_check as E  # noqa: E402

AGENTS = [("Chronology assistant", ["matter.note", "matter.timeline_event"],
           "Reads new documents on a matter and proposes notes and chronology entries for the team."),
          ("Docketing assistant", ["matter.deadline"],
           "Computes court and contractual deadlines from orders and agreements and proposes them for the diary.")]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("base")
    ap.add_argument("credentials")
    ap.add_argument("--person", default="investor@asterrowe.example")
    ap.add_argument("--admin", required=True)
    ap.add_argument("--matters", type=int, default=6)
    a = ap.parse_args()
    base, path = a.base.rstrip("/"), Path(a.credentials)
    admin, me = E.Person(base), E.Person(base)
    if not (admin.sign_in(E.creds(path, a.admin), path) and me.sign_in(E.creds(path, a.person), path)):
        return 1

    existing = {x["name"]: x for x in (admin.get("/api/agents").json().get("agents") or [])}
    keys = {}
    for name, actions, purpose in AGENTS:
        agent = existing.get(name)
        if not agent or agent.get("status") == "retired":
            r = admin.post("/api/agents", json={"name": name, "allowed_actions": actions, "description": purpose})
            if r.status_code != 201:
                print(f"! register {name}: {r.status_code} {r.text[:160]}")
                return 1
            agent = r.json()
        conn = me.post(f"/api/agents/{agent['agent_id']}/connect", json={"label": f"{name} (demo)", "expires_in_days": 60})
        if conn.status_code != 201:
            print(f"! connect {name}: {conn.status_code} {conn.text[:160]}")
            return 1
        keys[name] = conn.json()["secret"]

    def rpc(name: str, tool: str, args: dict) -> dict:
        r = httpx.post(base + "/api/mcp", timeout=60, headers={"Authorization": f"Bearer {keys[name]}"},
                       json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}})
        return r.json().get("result") or {"isError": True, "structuredContent": r.json()}

    made = 0
    specs = [m for m in CC.selected_matters(40) if m.archetype in CC.DISPUTES or m.flagged][: a.matters * 2]
    for spec in specs:
        if made >= a.matters * 2:
            break
        found = me.get("/api/matters", params={"q": spec.title[:60], "limit": 5}).json().get("items") or []
        matter = next((x for x in found if x.get("title") == spec.title), None)
        if not matter:
            continue
        cf = CC.case_file(spec)
        renames = CC.real_names(spec, cf)
        ex = json.loads(CC.scrub(json.dumps(CC.extras(spec, cf), ensure_ascii=False), renames))
        docs = me.get("/api/documents", params={"matter_id": matter["matter_id"], "limit": 200}).json().get("items") or []
        cite = [{"item": d["document_id"], "supports": d["title"]} for d in docs[:2]]
        for note in (ex.get("agent_notes") or [])[:1]:
            res = rpc("Chronology assistant", "propose_note", {
                "matter": matter["matter_id"], "summary": str(note.get("summary") or "Note from the latest documents")[:300],
                "rationale": "Read the matter's latest documents and summarised what changed for the team.",
                "payload": {"text": str(note.get("text") or "")[:5000]}, "grounding": cite,
                "idempotency_key": f"demo-note-{matter['matter_id']}-{uuid.uuid5(uuid.NAMESPACE_URL, note.get('summary', ''))}"})
            made += 0 if res.get("isError") else 1
        dl = ex.get("agent_deadline") or {}
        if dl.get("due_date") and dl.get("trigger_date"):
            res = rpc("Docketing assistant", "propose_deadline", {
                "matter": matter["matter_id"], "summary": str(dl.get("title") or "Deadline")[:300],
                "rationale": f"Computed from {dl.get('rule', 'the governing rule')}: {dl.get('calculation', '')}"[:5000],
                "payload": {"title": str(dl["title"])[:300], "due_date": dl["due_date"],
                            "kind": dl.get("kind") if dl.get("kind") in ("filing", "hearing", "limitation", "compliance") else "filing",
                            "court": str(dl.get("court") or "")[:200], "notes": str(dl.get("notes") or "")[:2000],
                            "basis": {"trigger_event": str(dl.get("trigger_event") or "")[:300], "trigger_date": dl["trigger_date"],
                                      "rule": str(dl.get("rule") or "")[:300], "calculation": str(dl.get("calculation") or "")[:1000]}},
                "grounding": cite or [{"item": matter["matter_id"]}],
                "idempotency_key": f"demo-deadline-{matter['matter_id']}"})
            if res.get("isError"):
                print(f"  ! deadline on {spec.title}: {json.dumps(res.get('structuredContent'))[:200]}")
            else:
                made += 1
    waiting = me.get("/api/approvals", params={"view": "mine"}).json()
    count = len(waiting.get("items") or waiting.get("proposals") or [])
    print(f"proposals made: {made}; waiting for {a.person}: {count}")
    return 0 if made else 1


if __name__ == "__main__":
    raise SystemExit(main())
