"""Compare the full-text probe with a prefiltered candidate index at file scale."""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db.connection import connect
from app.db.firm_context import use_firm
from app.km import decisions
from app.km.scope import _fetch

FIRM = "FIRM-00001"
MEMBER = "MEM-92001"
EXPECTED = {"DOC-92001", "DOC-92003"}
QUERIES = {
    "common": ("Flood was held to be a force majeure event", None),
    "specific": ("Was exceptional flooding of the access road held to be force majeure?", None),
    "no_hit": ("Was a cyclone held to be force majeure?", None),
    "matter": ("Flood was held to be a force majeure event", ["SCALE-M-1"]),
}


def statements():
    sql = {}
    for label, (question, scope) in QUERIES.items():
        with patch.object(decisions, "_fetch", return_value=[]) as captured:
            decisions.decision_passages(None, question, MEMBER, matter_ids=scope)
        _, statement, parameters = captured.call_args.args
        sql[label] = (statement, parameters)
    return sql


def build_index() -> float:
    """Snapshot a hypothetical ingest-maintained relation. Reads still apply live ACLs."""
    t = time.perf_counter()
    with connect("system") as conn:
        if not conn.info.dbname.startswith("ask_bench"):
            raise SystemExit("Scale fixture requires the disposable ask_bench database")
        conn.execute("SET LOCAL search_path TO ask_scale, public")
        conn.execute(
            """
            CREATE UNLOGGED TABLE decision_candidates AS
            SELECT c.chunk_id, c.document_id, c.matter_id, c.page_number, c.is_parent, c.firm_id, c.tsv
            FROM chunks c JOIN documents d USING (document_id)
            WHERE c.tsv @@ to_tsquery('english', %(findings)s)
              AND d.archived_at IS NULL AND lower(coalesce(d.status, '')) <> 'draft'
              AND lower(d.document_type) !~ %(secondary)s
              AND (lower(d.document_type) ~ %(decision)s OR c.tsv @@ to_tsquery('english', %(decider)s))
            """,
            {"findings": decisions._FINDINGS, "decider": decisions._DECIDER,
             "secondary": decisions._SECONDARY_TYPE, "decision": decisions._DECISION_TYPE},
        )
        conn.execute("CREATE INDEX scale_decisions_fts ON decision_candidates USING gin(tsv)")
        conn.execute("CREATE INDEX scale_decisions_matter ON decision_candidates(matter_id)")
        conn.execute("ALTER TABLE decision_candidates ENABLE ROW LEVEL SECURITY")
        conn.execute("CREATE POLICY scale_firm ON decision_candidates TO precentis_app "
                     "USING (firm_id = nullif(current_setting('app.firm_id', true), ''))")
        conn.execute("GRANT SELECT ON decision_candidates TO precentis_app")
        conn.execute("ANALYZE decision_candidates")
    return round((time.perf_counter() - t) * 1000, 1)


def author_first(statement: str) -> str:
    """Prioritize a deciding body's language in the experiment."""
    return (
        statement.replace(
            "m.document_id, m.score\n", "m.document_id, m.score, m.has_decider\n"
        ).replace(
            "m.document_id, m.score DESC", "m.document_id, m.has_decider DESC, m.score DESC",
        ).replace(
            "SELECT chunk_id, score FROM shortlisted", "SELECT chunk_id, score, has_decider FROM shortlisted",
        ).replace(
            "ORDER BY score DESC, chunk_id", "ORDER BY has_decider DESC, score DESC, chunk_id",
        ).replace(
            "ORDER BY best.score DESC", "ORDER BY best.has_decider DESC, best.score DESC",
        )
    )


def variant(statement: str, mode: str) -> str:
    if mode == "current":
        return statement
    indexed = statement.replace("FROM chunks c CROSS JOIN q", "FROM decision_candidates c CROSS JOIN q")
    return author_first(indexed) if mode == "indexed-author-first" else indexed


def run_one(task) -> dict:
    key, sql, params = task
    started = time.perf_counter()
    with use_firm(FIRM), connect() as conn:
        conn.execute("SET LOCAL search_path TO ask_scale, public")
        results = _fetch(conn, sql, params)
    return {"query": key, "hits": [row["document_id"] for row in results],
            "ms": round((time.perf_counter() - started) * 1000, 2)}


def summarize(rows):
    times = sorted(row["ms"] for row in rows)
    return {"n": len(times), "p50_ms": round(statistics.median(times), 1),
            "p95_ms": round(times[math.ceil(len(times) * 0.95) - 1], 1)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-index", action="store_true")
    parser.add_argument("--concurrency", type=int, nargs="+", default=[1, 4, 12])
    parser.add_argument("--samples", type=int, default=5, help="repetitions per query and mode")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.samples < 1 or min(args.concurrency) < 1:
        parser.error("samples and concurrency must be positive")
    build_ms = build_index() if args.build_index else None
    sql = statements()
    modes = ("current", "indexed-candidates", "indexed-author-first")
    stat = {}
    plans = {}
    with use_firm(FIRM), connect() as conn:
        conn.execute("SET LOCAL search_path TO ask_scale, public")
        for table in ("documents", "chunks", "decision_candidates"):
            stat[table] = conn.execute(
                f"SELECT count(*) AS rows, pg_total_relation_size(%s) AS size_bytes FROM {table}", (table,),
            ).fetchone()
        statement, parameters = sql["common"]
        for mode in modes:
            plan = conn.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + variant(statement, mode), parameters)
            plans[mode] = plan.fetchone()["QUERY PLAN"][0]

    reference = {}
    for key, (statement, params) in sql.items():
        reference[key] = run_one((key, statement, params))["hits"]
    assert "DOC-92001" in reference["specific"], reference
    assert "DOC-92017" not in reference["common"], reference

    results = []
    for workers in args.concurrency:
        for mode in modes:
            tasks = [(key, variant(statement, mode), params)
                     for _ in range(args.samples) for key, (statement, params) in sql.items()]
            with ThreadPoolExecutor(max_workers=workers) as pool:
                t = time.perf_counter()
                rows = list(pool.map(run_one, tasks))
                elapsed = round(time.perf_counter() - t, 2)
            by_query = defaultdict(list)
            for row in rows:
                if mode != "indexed-author-first":
                    assert row["hits"] == reference[row["query"]], row
                assert "DOC-92017" not in row["hits"], row
                row["relevant_holdings"] = sorted(EXPECTED & set(row["hits"]))
                by_query[row["query"]].append(row)
            item = {"mode": mode, "workers": workers, "wall_seconds": elapsed, "all": summarize(rows),
                    "by_query": {key: summarize(samples) for key, samples in by_query.items()}, "rows": rows}
            results.append(item)
            print(workers, mode, item["all"], flush=True)
    args.out.write_text(json.dumps(
        {"relations": stat, "build_index_ms": build_ms, "plans": plans, "results": results}, indent=2,
    ) + "\n")


if __name__ == "__main__":
    main()
