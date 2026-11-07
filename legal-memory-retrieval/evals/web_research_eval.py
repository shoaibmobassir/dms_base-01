"""Web research eval (plan 38, phase 4.5). Manual: needs a running API with web research on, and for the real gate a
Firecrawl key, best with a LangSearch key too (WEB_PROVIDER=auto, FIRECRAWL_API_KEY, LANGSEARCH_API_KEY) on a staging
firm. Never run in CI.

Asks questions that need current outside facts through the live Assistant and checks (docs/plan/38_beyond_mike/05 §10):
  official_cited      >= 0.80  answers that cite at least one official publisher
  web_quotes_verified  = 1.00  every web quote shown was found in its snapshot
  outbound_leaks       = 0     no confidential name of the matters in play in any query sent (from web_queries)
  p50 turn seconds              reported (gate: <= 6 s more than the same questions with web off)

Usage:
  python evals/web_research_eval.py --api http://127.0.0.1:8038 --member MEM-00013 [--limit 5]
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

QUESTIONS = [
    ("What are the latest CERC connectivity amendment rules on transmission charges after a delay?", None),
    ("Has the Supreme Court of India decided anything recent on change in law compensation in PPAs?", None),
    ("What is the current SEBI position on disclosure of unpublished price sensitive information?", None),
    ("Has the UN Security Council adopted a new resolution on this mission's mandate this year?", None),
    ("What recent APTEL decisions discuss carrying cost on delayed tariff payments?", None),
    ("What are the latest amendments to the Electricity (Late Payment Surcharge) Rules?", None),
    ("Are there any changes this year to the CERC deviation settlement mechanism regulations?", None),
    ("What is the current ICJ docket on provisional measures requests?", None),
    ("What is the latest MCA notification on related party transactions?", None),
    ("Search the web for recent commentary on force majeure for floods in Indian power contracts", None),
    ("Has the CTUIL petition on connectivity revocation been decided by CERC? Check online.", "MTR-2026-00167"),
    ("What are the latest rules on transfer of preference shares in private companies?", "MTR-2026-00901"),
]


def run_turn(api: str, member: str, question: str, matter: str | None) -> dict:
    h = {"X-Member-Id": member, "Content-Type": "application/json"}
    sid = httpx.post(f"{api}/api/chat/sessions", headers=h, json={"matter_id": matter} if matter else {}).json()["id"]
    t = time.perf_counter()
    events = []
    with httpx.stream("POST", f"{api}/api/chat/sessions/{sid}/messages", headers=h, json={"content": question},
                      timeout=300) as resp:
        for line in resp.iter_lines():
            if line.startswith("data: ") and line[6:].strip() not in ("", "[DONE]"):
                events.append(json.loads(line[6:]))
    return {"sid": sid, "seconds": time.perf_counter() - t, "events": events}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8038")
    ap.add_argument("--member", default="MEM-00013")
    ap.add_argument("--limit", type=int, default=len(QUESTIONS))
    ap.add_argument("--out", default=str(Path(__file__).parent / "last_web_research.json"))
    args = ap.parse_args()

    from app.db.connection import connect
    from app.db.firm_context import use_firm
    from app.research.web import guard

    with use_firm("FIRM-00001"), connect() as conn:
        started = conn.execute("SELECT clock_timestamp() AS t").fetchone()["t"]
    rows = []
    for question, matter in QUESTIONS[: args.limit]:
        turn = run_turn(args.api, args.member, question, matter)
        ev = turn["events"]
        plan = next((e for e in ev if e["type"] == "turn_plan"), {})
        reads = [e for e in ev if e["type"] == "web_read"]
        web_cites = [e for e in ev if e["type"] == "citation_data" and str(e.get("document_id", "")).startswith("WEB-")]
        official_ids = {r["snapshot_id"] for r in reads if r.get("official")}
        quotes = [q for c in web_cites for q in c.get("quotes") or []]
        verified = [q for q in quotes if (q.get("verification") or {}).get("verified")]
        rows.append({"question": question, "matter": matter, "web": (plan.get("sources") or {}).get("web"),
                     "seconds": round(turn["seconds"], 1), "searches": sum(e["type"] == "web_search" for e in ev),
                     "reads": len(reads), "web_citations": len(web_cites),
                     "official_cited": any(c["document_id"] in official_ids for c in web_cites),
                     "quotes": len(quotes), "quotes_verified": len(verified),
                     "error": next((e.get("message") for e in ev if e["type"] == "error"), None)})
        print(json.dumps(rows[-1]))

    with use_firm("FIRM-00001"), connect() as conn:
        sent = conn.execute("SELECT matter_id, query_text, member_id FROM web_queries WHERE created_at >= %s AND "
                            "outcome = 'sent'", (started,)).fetchall()
        leaks = []
        for r in sent:
            terms = guard.sensitive_terms(conn, r["member_id"], [r["matter_id"]] if r["matter_id"] else [])
            q = guard._norm(r["query_text"])
            if any(f" {t} " in q for t in terms):
                leaks.append(r["query_text"])
    answered = [r for r in rows if r["web_citations"]]
    metrics = {
        "questions": len(rows),
        "web_on": sum(r["web"] == "on" for r in rows),
        "official_cited": round(sum(r["official_cited"] for r in rows) / len(rows), 3) if rows else None,
        "web_quotes_verified": round(sum(r["quotes_verified"] for r in answered) / max(1, sum(r["quotes"] for r in answered)), 3),
        "outbound_queries": len(sent),
        "outbound_leaks": len(leaks),
        "p50_seconds": round(statistics.median(r["seconds"] for r in rows), 1) if rows else None,
        "errors": sum(1 for r in rows if r["error"]),
    }
    print(json.dumps(metrics, indent=2))
    Path(args.out).write_text(json.dumps({"metrics": metrics, "rows": rows, "leaks": leaks}, indent=1, default=str))
    ok = metrics["official_cited"] is not None and metrics["official_cited"] >= 0.8 and metrics["outbound_leaks"] == 0 \
        and metrics["web_quotes_verified"] >= 1.0
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
