"""Turn plan eval (plan 38, phase 2): does the Assistant pick the right scope, mode and forum on its own?

Runs app.chat.turn_plan.plan_turn over evals/turn_plan.jsonl (build it with build_turn_plan_dataset.py) against the
database in DATABASE_URL / APP_DATABASE_URL (use a private clone), as each row's member.

Gates (docs/plan/38_beyond_mike/04_assistant_and_chat.md §3.4):
  scope precision >= 0.97   when the plan narrows to a matter or client, it is the right one
  scope recall    >= 0.85   questions about a matter or client are narrowed to it
  ambiguous asks  >= 0.90   several different matters fit: the plan asks instead of guessing
  restricted leak  = 0      a matter the member cannot see never appears anywhere in the plan
  mode accuracy   >= 0.85
  forum accuracy  >= 0.90
  p50 latency     <= 300 ms (deterministic + resolver stages)

Usage:
  python evals/turn_plan_eval.py [--model] [--firm FIRM-00001] [--only CATEGORY] [--show-failures]
--model also runs the small-model stage (needs TURN_PLAN_MODEL and a configured chat provider).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))

GATES = {"scope_precision": 0.97, "scope_recall": 0.85, "ambiguous_asks": 0.90, "restricted_leaks": 0,
         "mode_accuracy": 0.85, "forum_accuracy": 0.90, "p50_ms": 300.0}


def _forbidden_titles(conn, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    rows = conn.execute("SELECT matter_id, title FROM matters WHERE matter_id = ANY(%s)", (list(ids),)).fetchall()
    return {r["matter_id"]: r["title"].split(" — ")[0] for r in rows}


def judge(row: dict, event: dict) -> dict:
    exp = row["expect"]
    scope = event["scope"]
    chosen = set(scope["matter_ids"])
    asked = bool(event.get("ask"))
    picked = scope["kind"] in ("matter", "client") and not asked
    if exp["scope"] == "matter":
        right = picked and bool(chosen & set(exp["matters_any"])) and len(chosen) <= 8
    elif exp["scope"] == "client":
        right = picked and (scope["kind"] == "client" or len(chosen) == 1)
    elif exp["scope"] == "ask":
        right = asked
    else:
        right = scope["kind"] == exp["scope"] and not asked
    out = {"scope_ok": right, "picked": picked, "asked": asked}
    out["mode_ok"] = event["mode"]["value"] == exp["mode"]
    out["deliverable_ok"] = event["deliverable"]["value"] == exp["deliverable"]
    if exp["legal_system"] != "any":
        out["forum_ok"] = event["forum"]["legal_system"] == exp["legal_system"]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(HERE / "turn_plan.jsonl"))
    ap.add_argument("--firm", default="FIRM-00001")
    ap.add_argument("--model", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--show-failures", action="store_true")
    ap.add_argument("--out", default=str(HERE / "last_turn_plan.json"))
    args = ap.parse_args()

    from app.chat.turn_plan import model_classifier, plan_turn
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    rows = [json.loads(line) for line in Path(args.dataset).open()]
    if args.only:
        rows = [r for r in rows if r["category"] == args.only]
    results = []
    with use_firm(args.firm), connect() as conn:
        plan_turn(conn, "warm up the matter index and embedder", member_id=rows[0]["as_member"], classifier=None)
        titles = _forbidden_titles(conn, {m for r in rows for m in r["forbidden_matters"]})
        for row in rows:
            ctx = row["context"]
            plan = plan_turn(
                conn, row["question"], member_id=row["as_member"],
                conversation_matter=ctx.get("conversation_matter"),
                attached_now=bool(ctx.get("attached_now")), attached_before=bool(ctx.get("attached_before")),
                previous={"scope": ctx["previous_scope"]} if ctx.get("previous_scope") else None,
                classifier=model_classifier if args.model else None,
            )
            event = plan.to_event()
            text = json.dumps(event, ensure_ascii=False)
            leaked = [m for m in row["forbidden_matters"] if m in text or (titles.get(m) and titles[m] in text)]
            results.append({"row": row, "event": event, "leaked": leaked, **judge(row, event)})

    def rate(xs: list[bool]) -> float | None:
        return round(sum(xs) / len(xs), 4) if xs else None

    picks = [r for r in results if r["picked"]]
    wanted = [r for r in results if r["row"]["expect"]["scope"] in ("matter", "client")]
    ambiguous = [r for r in results if r["row"]["expect"]["scope"] == "ask"]
    forum = [r for r in results if "forum_ok" in r]
    latency = [r["event"]["ms"]["total_ms"] for r in results]
    metrics = {
        "rows": len(results),
        "scope_precision": rate([r["scope_ok"] for r in picks]),
        "scope_recall": rate([r["scope_ok"] for r in wanted]),
        "scope_accuracy": rate([r["scope_ok"] for r in results]),
        "ambiguous_asks": rate([r["asked"] for r in ambiguous]),
        "restricted_leaks": sum(1 for r in results if r["leaked"]),
        "mode_accuracy": rate([r["mode_ok"] for r in results]),
        "deliverable_accuracy": rate([r["deliverable_ok"] for r in results]),
        "forum_accuracy": rate([r["forum_ok"] for r in forum]),
        "p50_ms": round(statistics.median(latency), 1) if latency else None,
        "p95_ms": round(sorted(latency)[int(0.95 * (len(latency) - 1))], 1) if latency else None,
        "reviewed_rows": sum(1 for r in results if r["row"].get("reviewed")),
    }
    by_cat: dict[str, dict] = defaultdict(lambda: {"n": 0, "scope": 0, "mode": 0})
    for r in results:
        c = by_cat[r["row"]["category"]]
        c["n"] += 1
        c["scope"] += r["scope_ok"]
        c["mode"] += r["mode_ok"]
    gates = {}
    for name, bar in GATES.items():
        val = metrics.get(name)
        ok = val is not None and (val <= bar if name in ("restricted_leaks", "p50_ms") else val >= bar)
        gates[name] = {"value": val, "bar": bar, "pass": ok}

    print(json.dumps(metrics, indent=2))
    print("\nby category (scope ok / mode ok / n):")
    for cat, c in sorted(by_cat.items()):
        print(f"  {cat:24s} {c['scope']:3d} / {c['mode']:3d} / {c['n']:3d}")
    print("\ngates:")
    for name, g in gates.items():
        print(f"  {'PASS' if g['pass'] else 'FAIL'}  {name:18s} {g['value']}  (bar {g['bar']})")
    failures = [r for r in results if not (r["scope_ok"] and r["mode_ok"] and r.get("forum_ok", True)) or r["leaked"]]
    if args.show_failures:
        print("\nfailures:")
        for r in failures:
            e, x = r["event"], r["row"]["expect"]
            flags = [k for k in ("scope_ok", "mode_ok", "forum_ok") if r.get(k) is False] + (["LEAK"] if r["leaked"] else [])
            print(f"  {r['row']['id']:28s} {','.join(flags):24s} {r['row']['question'][:80]}")
            print(f"      got scope={e['scope']['kind']}/{e['scope']['confidence']}/{e['scope']['source']} "
                  f"{e['scope']['matter_ids'][:4]} ask={bool(e.get('ask'))} mode={e['mode']['value']} "
                  f"forum={e['forum']['legal_system']} | want scope={x['scope']} {x['matters_any'][:3]} "
                  f"mode={x['mode']} forum={x['legal_system']}")
    Path(args.out).write_text(json.dumps({"metrics": metrics, "gates": gates, "results": [
        {"id": r["row"]["id"], "scope_ok": r["scope_ok"], "mode_ok": r["mode_ok"], "forum_ok": r.get("forum_ok"),
         "leaked": r["leaked"], "plan": r["event"]} for r in results]}, indent=1, ensure_ascii=False, default=str))
    return 0 if all(g["pass"] for g in gates.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
