"""Plan 37 C1: how many in-scope candidates the cross-encoder must score, and on how much text.

Runs Ask the Firm's scoped passage search in-process (no model calls) on the answerable questions of
``aster_rowe_gold.jsonl`` with each setting, warm, one question at a time, and reports:

  doc@14    the supporting document is among the passages handed to the writer
  fact@14   the gold value appears in one of those passages
  ce_ms     cross-encoder time;  total_ms  whole scoped search

Usage (same environment as the API, e.g. the plan-37 clone):
    python evals/scoped_rerank_bench.py --variants all,40x1200,40x700,25x700 --out var/eval/c1.json
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db.connection import connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402
from app.km import passages  # noqa: E402
from evals.ask_quality_eval import has_fact  # noqa: E402

DATASET = Path(__file__).with_name("aster_rowe_gold.jsonl")


def questions() -> list[dict]:
    rows = [json.loads(l) for l in DATASET.read_text().splitlines() if l.strip()]
    return [r for r in rows if r["kind"] in ("single_fact", "cross_doc") and r.get("matter_title")]


def resolve(conn, rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        m = conn.execute(
            "SELECT m.matter_id, m.firm_id, mb.member_id FROM matters m, members mb "
            "WHERE m.title = %s AND mb.email = %s AND mb.firm_id = m.firm_id",
            (r["matter_title"], r["as_member"]),
        ).fetchone()
        if m:
            out.append({**r, "matter_id": m[0], "firm_id": m[1], "member_id": m[2]})
    return out


def run(variant: str, qs: list[dict]) -> dict:
    n, chars = variant.split("x") if "x" in variant else (None, "1200")
    passages.CE_CANDIDATES = None if n in (None, "all") else int(n)
    passages.CE_CHARS = int(chars)
    original = passages._cross_encode
    ce_time: list[float] = []

    def timed(question, rows, chars=1200):
        t = time.perf_counter()
        try:
            return original(question, rows, chars)
        finally:
            ce_time.append((time.perf_counter() - t) * 1000)

    passages._cross_encode = timed
    per_q = []
    try:
        for q in qs:
            with use_firm(q["firm_id"]), connect() as conn:
                ce_time.clear()
                t = time.perf_counter()
                hits = passages.scoped_passages(conn, q["question"], [q["matter_id"]], q["member_id"])
                total = (time.perf_counter() - t) * 1000
            titles = {h.get("title") for h in hits}
            per_q.append({
                "question": q["question"],
                "doc": bool(set(q.get("supporting_titles") or []) & titles),
                "fact": any(has_fact(h.get("text") or "", q["gold_answer"]) for h in hits),
                "ce_ms": sum(ce_time), "total_ms": total,
            })
    finally:
        passages._cross_encode = original
    return summary(variant, per_q)


def summary(variant: str, per_q: list[dict]) -> dict:
    med = lambda k: round(statistics.median(x[k] for x in per_q), 1)  # noqa: E731
    p95 = lambda k: round(sorted(x[k] for x in per_q)[int(0.95 * (len(per_q) - 1))], 1)  # noqa: E731
    return {
        "variant": variant, "n": len(per_q),
        "doc@14": round(sum(x["doc"] for x in per_q) / len(per_q), 3),
        "fact@14": round(sum(x["fact"] for x in per_q) / len(per_q), 3),
        "ce_ms_p50": med("ce_ms"), "ce_ms_p95": p95("ce_ms"),
        "total_ms_p50": med("total_ms"), "total_ms_p95": p95("total_ms"),
        "rows": per_q,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", default="all,40x1200,40x700,25x700")
    ap.add_argument("--limit", type=int, default=80)
    ap.add_argument("--out", default="var/eval/c1.json")
    args = ap.parse_args()
    import os

    import psycopg

    # Matters are looked up across firms with the owner login; each search then runs as its firm under row security.
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        qs = resolve(conn, questions())[: args.limit]
    print(f"{len(qs)} questions")
    # Warm the models and the database pages once, so the first variant is not charged for loading.
    run("all", qs[:5])
    # Variants take turns on each question, so a busy machine slows them alike.
    variants = args.variants.split(",")
    per_variant: dict[str, list[dict]] = {v: [] for v in variants}
    for q in qs:
        for v in variants:
            per_variant[v] += run(v, [q])["rows"]
    results = [summary(v, rows) for v, rows in per_variant.items()]
    for r in results:
        print({k: v for k, v in r.items() if k != "rows"})
    Path(args.out).write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
