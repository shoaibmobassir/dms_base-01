"""Compare lexical strategies against the same documents and warmed PostgreSQL corpus."""
import argparse
from collections import defaultdict
import importlib.util
import json
from pathlib import Path
from time import perf_counter

from cases import manifest
from run import ADMIN, OTHER, Bench, percentile

from app.config import settings
from app.db.connection import connect
from app.db.firm_context import use_firm
from app.retrieval.keyword import keyword_search


def load_search(path: Path):
    spec = importlib.util.spec_from_file_location("bench_keyword", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.keyword_search


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True, type=Path)
    parser.add_argument("--sort-variant", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not settings.database_url.split("?", 1)[0].rsplit("/", 1)[-1].startswith("quality_"):
        parser.error("Use a disposable quality_* database.")
    arms = [
        ("release", load_search(args.release)),
        ("phrase-sort", load_search(args.sort_variant)),
        ("phrase-first", keyword_search),
    ]
    per_arm = defaultdict(list)
    with use_firm(settings.default_firm_id):
        bench = Bench()
        cases = [case for case in manifest() if case["family"] == "retrieval"]
        docs = [bench.source(case, restricted=case["variant"] == 3) for case in cases]
        with connect() as conn:
            for case, doc in zip(cases, docs):
                v = case["variant"]
                query = (
                    doc["keyword"], case["client"] + " " + doc["keyword"], doc["text"],
                    doc["keyword"], "fugitiveerythrocarpus",
                )[v]
                member = OTHER if v == 3 else ADMIN
                for _, search in arms:
                    search(conn, query, member, limit=50)
                for offset in range(len(arms)):
                    for name, search in arms[offset:] + arms[:offset]:
                        start = perf_counter()
                        hits = search(conn, query, member, limit=50)
                        elapsed = (perf_counter() - start) * 1000
                        found = doc["id"] in {h["document_id"] for h in hits}
                        ok = found == (v < 3) and (v != 4 or not hits)
                        per_arm[name].append({"id": case["id"], "pass": ok, "query_ms": round(elapsed, 2)})
    summary = {}
    for name, rows in per_arm.items():
        per_case = defaultdict(list)
        for row in rows:
            per_case[row["id"]].append(row)
        timings = [r["query_ms"] for r in rows]
        summary[name] = {
            "passed": sum(all(r["pass"] for r in group) for group in per_case.values()),
            "cases": len(per_case), "queries": len(rows),
            "p50_ms": percentile(timings, .5), "p95_ms": percentile(timings, .95),
        }
    args.output.write_text(json.dumps({"summary": summary, "observations": per_arm}, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
