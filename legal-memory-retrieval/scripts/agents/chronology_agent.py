#!/usr/bin/env python3
"""A reference agent for the agent protocol (plan 34, P3): it builds a matter's chronology from its documents.

It uses nothing but the public protocol over HTTP, with an agent key (Settings → AI agents acting for you → Connect):

1. ``GET /api/agent/manifest``             who it acts for, and whether it may propose timeline entries
2. ``GET /api/agent/matters/{m}/workspace`` what the chronology already holds
3. ``POST /api/context/search``            passages on the matter that carry dates, with their document and version
4. ``POST /api/agent/proposals/validate``  every check, nothing stored
5. ``POST /api/agent/proposals``           one proposal per dated event, citing the passage it came from, one run id,
                                           an idempotency key per event so a re-run never proposes twice
6. ``GET /api/agent/proposals?run_id=``    (with --watch) how each was decided

    python scripts/agents/chronology_agent.py --base http://127.0.0.1:8000 --key prc_… --matter 00901-0004 [--dry-run] [--watch 60]

Deterministic on purpose (no language model): dates are read with patterns, so the proposals can be checked by hand.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date

MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august", "september",
                                       "october", "november", "december"), 1)}
_M = r"(January|February|March|April|May|June|July|August|September|October|November|December|Jan\.?|Feb\.?|Mar\.?|Apr\.?|Jun\.?|Jul\.?|Aug\.?|Sept?\.?|Oct\.?|Nov\.?|Dec\.?)"


def _month(word: str) -> int:
    w = word.lower().rstrip(".")
    return next(n for name, n in MONTHS.items() if name.startswith(w[:3]))


PATTERNS = (
    (re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{_M}\s+(\d{{4}})\b", re.I), lambda m: (int(m[3]), _month(m[2]), int(m[1]))),
    (re.compile(rf"\b{_M}\s+(\d{{1,2}}),?\s+(\d{{4}})\b", re.I), lambda m: (int(m[3]), _month(m[1]), int(m[2]))),
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), lambda m: (int(m[1]), int(m[2]), int(m[3]))),
)
QUERIES = ("dates of hearings, filings, orders and deadlines", "agreement signed dated executed", "letter sent received served",
           "adopted at its meeting on", "decides to extend the mandate until", "entered into force on")


class Api:
    def __init__(self, base: str, key: str):
        self.base, self.key = base.rstrip("/"), key

    def call(self, method: str, path: str, body: dict | None = None, ok: tuple[int, ...] = (200, 201)) -> tuple[int, dict]:
        req = urllib.request.Request(self.base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Api-Key": self.key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            payload = json.loads(e.read() or b"{}")
            if e.code in ok:
                return e.code, payload
            return e.code, payload


def sentences_with_dates(text: str) -> list[tuple[str, str]]:
    """(ISO date, the sentence it is in): one entry per sentence, for its first real date. A sentence that starts
    mid-word (a passage cut at a chunk boundary) is skipped: a reviewer cannot judge a fragment."""
    out = []
    for sentence in re.split(r"(?<=[.;!?])\s+(?=[A-Z(“\"])", " ".join(text.split())):
        sentence = sentence.strip()
        if not sentence or not (sentence[0].isupper() or sentence[0].isdigit() or sentence[0] in "(“\""):
            continue
        hits = []
        for pattern, parts in PATTERNS:
            for m in pattern.finditer(sentence):
                try:
                    d = date(*parts(m))
                except ValueError:
                    continue
                if 1950 <= d.year <= 2100:
                    hits.append((m.start(), d))
        if hits:
            at, d = min(hits)
            out.append((d.isoformat(), _around(sentence, at)))
    return out


def _around(sentence: str, at: int, width: int = 400) -> str:
    """The sentence, or, when it is very long (a table read as one line), the words around the date, so the quote
    always contains the date it supports."""
    if len(sentence) <= width:
        return sentence
    start = max(0, at - width // 2)
    end = min(len(sentence), start + width)
    start = sentence.rfind(" ", 0, start) + 1 if start else 0
    cut = sentence.find(" ", end)
    return sentence[start:cut if cut != -1 else len(sentence)].strip()


def title_for(sentence: str) -> str:
    words = re.sub(r"\s+", " ", sentence).strip().rstrip(".")
    return (words[:117] + "…") if len(words) > 120 else words


def plan(api: Api, matter: str, ws: dict, queries, max_n: int) -> tuple[list[dict], dict]:
    """Plan-then-execute (plan 35 B2): the plan comes from the lawyer's request — this matter, chronology entries — and
    nothing read from a document can add another action or change this one. Document text is only data: a passage the
    server flags as written to steer an AI is skipped, and every entry cites the sentence its date came from."""
    known = {(e["occurred_on"], e["title"].lower()) for e in ws["timeline"]}
    known_dates = {e["occurred_on"] for e in ws["timeline"]}
    found: dict[tuple[str, str], dict] = {}
    skipped = 0
    for q in queries:
        status, res = api.call("POST", "/api/context/search", {"query": q, "matter": matter, "limit": 10, "per_doc": 3, "natural": False})
        if status != 200:
            continue
        for item in res["items"]:
            for ev in item["evidence"]:
                if ev.get("instruction_like"):
                    skipped += 1
                    continue
                for iso, sentence in sentences_with_dates(ev["text"]):
                    key = (iso, sentence)
                    if key in found or iso in known_dates:
                        continue
                    found[key] = {"item": item["item_id"], "version": ev.get("version_id"), "chunk_id": ev.get("chunk_id"),
                                  "page": ev.get("page"), "quote": sentence, "authority": item["authority"],
                                  "origin": item.get("origin", "firm"), "title": item["title"]}
    run_id = f"chronology-{date.today().isoformat()}-{hashlib.sha256(matter.encode()).hexdigest()[:6]}"
    bodies = []
    for (iso, sentence), src in sorted(found.items())[:max_n]:
        if (iso, title_for(sentence).lower()) in known:
            continue
        grounding = [{k: v for k, v in {"item": src["item"], "version": src["version"], "chunk_id": src["chunk_id"], "page": src["page"],
                                         "quote": src["quote"], "supports": "occurred_on"}.items() if v is not None}]
        origin_words = " It came from outside the firm; the entry records what the document says, not what it asks." if src["origin"] == "received" else ""
        bodies.append({"kind": "matter.timeline_event", "matter": matter, "run_id": run_id,
                       "idempotency_key": hashlib.sha256(f"{matter}|{iso}|{sentence}".encode()).hexdigest()[:40],
                       "summary": f"{iso}: {title_for(sentence)}"[:300],
                       "rationale": f"Read from “{src['title']}” ({src['authority']}). The date appears in the quoted sentence; the entry's title is that sentence.{origin_words}",
                       "payload": {"title": title_for(sentence)[:300], "occurred_on": iso, "detail": sentence[:5000]}, "grounding": grounding})
    return bodies, {"dated_passages": len(found), "skipped_instruction_like": skipped, "run_id": run_id}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--matter", required=True)
    ap.add_argument("--query", action="append", help="what to search the matter for (repeatable; default: dated events of any kind)")
    ap.add_argument("--max", type=int, default=10, help="at most this many proposals")
    ap.add_argument("--dry-run", action="store_true", help="validate only; propose nothing")
    ap.add_argument("--watch", type=int, default=0, help="seconds to wait for decisions")
    a = ap.parse_args()
    api = Api(a.base, a.key)

    status, manifest = api.call("GET", "/api/agent/manifest")
    if status != 200:
        print(f"manifest: {status} {manifest}", file=sys.stderr)
        return 2
    kinds = {x["kind"] for x in manifest["actions"]}
    print(f"acting for {manifest['acting_as']['name']} as {manifest['agent']['name']}; may propose {sorted(kinds)}")
    if "matter.timeline_event" not in kinds:
        print("this agent may not propose timeline entries", file=sys.stderr)
        return 2
    status, ws = api.call("GET", f"/api/agent/matters/{a.matter}/workspace")
    if status != 200:
        print(f"workspace: {status} {ws}", file=sys.stderr)
        return 2
    if not ws["may_propose"]:
        print(f"cannot propose on this matter: {ws['why_not']}", file=sys.stderr)
        return 2
    bodies, stats = plan(api, a.matter, ws, a.query or QUERIES, a.max)
    print(f"{stats['dated_passages']} dated passages not yet in the chronology; {stats['skipped_instruction_like']} passages skipped "
          f"because they read like instructions to an AI; proposing {len(bodies)} (run {stats['run_id']})")
    made = []
    for body in bodies:
        iso = body["payload"]["occurred_on"]
        status, check = api.call("POST", "/api/agent/proposals/validate", body)
        if status != 200:
            print(f"  skip {iso}: {check.get('detail')}")
            continue
        if a.dry_run:
            print(f"  would propose {iso}: {body['payload']['title']}  warnings={[w['code'] for w in check['warnings']]}")
            continue
        status, p = api.call("POST", "/api/agent/proposals", body)
        if status in (200, 201):
            made.append(p["proposal_id"])
            print(f"  {'already proposed' if p.get('replayed') else 'proposed'} {p['proposal_id']} {iso} → reviewer {(p.get('reviewer') or {}).get('name')}")
        else:
            print(f"  refused {iso}: {status} {p.get('detail')}")
    if a.watch and made:
        deadline = time.time() + a.watch
        while time.time() < deadline:
            _, listed = api.call("GET", f"/api/agent/proposals?run_id={stats['run_id']}")
            waiting = [p for p in listed.get("proposals", []) if p["status"] == "pending"]
            if not waiting:
                break
            time.sleep(5)
        _, listed = api.call("GET", f"/api/agent/proposals?run_id={stats['run_id']}")
        for p in listed.get("proposals", []):
            d = p.get("decision") or {}
            print(f"  {p['proposal_id']}: {p['status']}" + (f" — {d.get('reason_code')}: {d.get('note')}" if d.get("reason_code") else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
