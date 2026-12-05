#!/usr/bin/env python3
"""Plan 38 R7.3 gate (doc 07 §5): 30 US citations resolve correctly (≥ 95 %) against the real CourtListener.

Needs COURTLISTENER_API_KEY and network; uses 2 requests per citation (the lookup, then the decision's court from
its docket). A new CourtListener account is limited to a few requests a minute, so the eval waits as long as
CourtListener asks (Retry-After) instead of counting a throttled request as a failure; it takes ~12 minutes then.
    python evals/courtlistener_eval.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from app.config import settings  # noqa: E402
from app.research import courtlistener_provider as cl  # noqa: E402

GATE = 0.95


def _patiently(call, tries: int = 6):
    for attempt in range(tries):
        try:
            return call()
        except cl.CourtListenerError as exc:
            if exc.status != 429 or exc.retry_after is None or attempt == tries - 1:
                raise
            time.sleep(exc.retry_after + 1)


def main() -> int:
    if not settings.courtlistener_api_key:
        print("SKIP: set COURTLISTENER_API_KEY to run against CourtListener")
        return 0
    rows = [json.loads(line) for line in (ROOT / "evals" / "courtlistener_citations.jsonl").read_text().splitlines() if line.strip()]
    ok = 0
    for r in rows:
        try:
            out = _patiently(lambda: cl.resolve_citations(f"See {r['citation']}.", budget=cl.Budget(limit=4)))
            hit = next((x for x in out if x["status"] == "resolved"), None)
            name_ok = bool(hit) and r["expect_name"] in (hit["authority"]["case_name"] or "").lower()
            court = hit["authority"]["court"]["id"] if hit else None
            good = name_ok and court == r["expect_court"]
        except cl.CourtListenerError as exc:
            good, hit, court = False, None, f"error: {exc.detail}"
        ok += good
        name = hit["authority"]["case_name"] if hit else ""
        print(f"{'ok ' if good else 'BAD'} {r['citation']:16} {name!s:50.50} {court}", flush=True)
    rate = ok / len(rows)
    print(f"\nresolved correctly: {ok}/{len(rows)} = {rate:.0%} (gate {GATE:.0%})")
    return 0 if rate >= GATE else 1


if __name__ == "__main__":
    raise SystemExit(main())
