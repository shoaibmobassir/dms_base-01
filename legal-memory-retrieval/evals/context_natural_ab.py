#!/usr/bin/env python3
"""Does reading plain words as filters help? Context search with the reader on and off (plan 32, phase 4).

For each gold question whose matter is in the database, asked as the member the question names, the context search runs
twice: ``natural=False`` (only typed operators filter) and ``natural=True`` (dates, document types, clients, matters and
people in the words become filters first). A question counts as found when, in the top ``k`` items,

  * ``doc``      an item is one of the question's supporting documents, or
  * ``evidence`` some returned passage contains the gold answer.

    python evals/context_natural_ab.py --gold evals/aster_rowe_gold.jsonl --k 5

Run against a database seeded by scripts/seed_aster_rowe.py (it skips questions about matters that were not seeded).
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from app.context.search import find_context  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", default="evals/aster_rowe_gold.jsonl")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--limit", type=int, default=0, help="only the first N usable questions")
    args = ap.parse_args()

    rows = [json.loads(line) for line in Path(args.gold).read_text().splitlines() if line.strip()]
    usable, skipped = [], defaultdict(int)
    with connect("system") as conn:
        people = {r["email"].lower(): (r["member_id"], r["firm_id"]) for r in conn.execute("SELECT member_id, firm_id, email FROM members WHERE email IS NOT NULL")}
        matters = {(r["firm_id"], r["title"]) for r in conn.execute("SELECT firm_id, title FROM matters")}
    for r in rows:
        who = people.get((r.get("as_member") or "").lower())
        if r.get("must_abstain") or r.get("expected_access", "AUTHORIZED") != "AUTHORIZED":
            skipped["abstain or walled (not a retrieval question)"] += 1
        elif not who:
            skipped["no named member in this database"] += 1
        elif (who[1], r.get("matter_title")) not in matters:
            skipped["matter not seeded"] += 1
        elif not (r.get("supporting_titles") or r.get("gold_answer")):
            skipped["no gold"] += 1
        else:
            usable.append((r, who))
    if args.limit:
        usable = usable[: args.limit]
    print(f"{len(usable)} questions usable of {len(rows)}; skipped: {dict(skipped)}")

    totals = {False: defaultdict(int), True: defaultdict(int)}
    by_kind: dict[str, dict[bool, list[int]]] = defaultdict(lambda: {False: [], True: []})
    latency = {False: [], True: []}
    filtered = 0
    for r, (member_id, firm_id) in usable:
        support = {norm(t) for t in r.get("supporting_titles") or []}
        answer = norm(str(r.get("gold_answer") or ""))
        with use_firm(firm_id), connect() as conn:
            for natural in (False, True):
                t0 = time.perf_counter()
                got = find_context(conn, member_id, r["question"], limit=args.k, natural=natural)
                latency[natural].append((time.perf_counter() - t0) * 1000)
                items = got["items"]
                doc = any(norm(i["title"]) in support for i in items) if support else False
                ev = any(answer and answer in norm(e["text"]) for i in items for e in i["evidence"]) if answer else False
                top1 = bool(items) and (norm(items[0]["title"]) in support)
                tot = totals[natural]
                tot["n"] += 1
                tot["doc"] += doc
                tot["evidence"] += ev
                tot["top1"] += top1
                tot["empty"] += not items
                by_kind[r.get("kind") or "?"][natural].append(int(ev))
                if natural and got["interpreted"]:
                    filtered += 1
    n = totals[False]["n"] or 1
    print(f"\n{'':22}{'filters typed only':>20}{'plain words read':>20}")
    for label, key in (("supporting doc @%d" % args.k, "doc"), ("answer in evidence @%d" % args.k, "evidence"), ("supporting doc is #1", "top1"), ("nothing returned", "empty")):
        print(f"{label:22}{totals[False][key] / n:>19.1%} {totals[True][key] / n:>19.1%}")
    print(f"{'median ms':22}{statistics.median(latency[False]):>20.0f}{statistics.median(latency[True]):>20.0f}")
    print(f"\nfilters were found in the words of {filtered} of {n} questions")
    print("\nanswer in evidence, by kind (off -> on):")
    for kind, d in sorted(by_kind.items()):
        print(f"  {kind:24} n={len(d[False]):3}  {sum(d[False]) / len(d[False]):.0%} -> {sum(d[True]) / len(d[True]):.0%}")


if __name__ == "__main__":
    main()
