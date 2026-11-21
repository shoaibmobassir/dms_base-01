"""Measure the exact-title SQL on the disposable one-million-file projection."""
from __future__ import annotations

import argparse
import os
import statistics
from pathlib import Path

import psycopg

from app.documents.exact_search import find_exact_documents
from ask_competitor_benchmark import write

CASES = {
    "visible": ("Archive document 1", ["SCALE-D-1"]),
    "private": ("Archive document 97", []),
    "screened": ("Archive document 910", []),
    "missing": ("A document absent from the fixture", []),
}
MIGRATION = Path(__file__).resolve().parents[1] / "app/db/migrations/20261121a_exact_document_title.sql"


class Capture:
    """Record the exact submitted query so EXPLAIN can run the same SQL."""
    def cursor(self, **_kwargs):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        pass

    def execute(self, statement, params):
        self.statement = statement
        self.params = params

    def fetchall(self):
        return []


def index_names(node):
    names = [node["Index Name"]] if "Index Name" in node else []
    for child in node.get("Plans", []):
        names.extend(index_names(child))
    return names


def sample(conn, repeats):
    conn.execute("SET LOCAL ROLE precentis_app")
    result = {}
    for key, (query, expected) in CASES.items():
        capture = Capture()
        find_exact_documents(capture, query, "MEM-92001")
        hits = find_exact_documents(conn, query, "MEM-92001")
        assert [r["document_id"] for r in hits] == expected, key
        times = []
        for _ in range(repeats):
            plan = conn.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + capture.statement,
                                capture.params).fetchone()[0][0]
            times.append(plan["Execution Time"])
        result[key] = {"expected": expected, "execution_ms": times,
                       "median_execution_ms": round(statistics.median(times), 3),
                       "indexes": index_names(plan["Plan"]), "plan": plan}
    conn.execute("RESET ROLE")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()
    if args.repeat < 1:
        raise SystemExit("Repeat must be positive.")
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        if conn.info.dbname != "ask_bench":
            raise SystemExit("Use the disposable ask_bench database with the ask_scale projection.")
        with conn.transaction(force_rollback=True):
            conn.execute("SET LOCAL search_path = ask_scale, public")
            conn.execute("SET LOCAL app.firm_id = 'FIRM-00001'")
            count = conn.execute("SELECT count(*) FROM ask_scale.documents").fetchone()[0]
            if count < 1_000_000:
                raise SystemExit("Seed the million-file ask_scale projection before comparing plans.")
            # Extend only the disposable projection. The transaction is rolled
            # back, including its index and columns, after collecting the plans.
            conn.execute("""
                ALTER TABLE ask_scale.documents ADD COLUMN home_kind text DEFAULT 'matter',
                    ADD COLUMN doc_number bigint;
                ALTER TABLE ask_scale.matters ADD COLUMN firm_id text DEFAULT 'FIRM-00001',
                    ADD COLUMN matter_number text;
                ALTER TABLE ask_scale.permissions ADD COLUMN firm_id text DEFAULT 'FIRM-00001';
                ANALYZE ask_scale.documents;
                ANALYZE ask_scale.matters;
                ANALYZE ask_scale.permissions;
            """)
            migration = MIGRATION.read_text()
            before_index, create_index = migration.split("CREATE INDEX ", maxsplit=1)
            conn.execute(before_index)
            baseline = sample(conn, args.repeat)
            conn.execute("CREATE INDEX " + create_index)
            conn.execute("ANALYZE ask_scale.documents")
            indexed = sample(conn, args.repeat)
    write(args.out, {"documents": count, "repeats": args.repeat, "baseline": baseline, "indexed": indexed})
    print({mode: {case: r["median_execution_ms"] for case, r in result.items()}
           for mode, result in (("baseline", baseline), ("indexed", indexed))})
    if "idx_documents_firm_exact_active_title" not in indexed["visible"]["indexes"]:
        raise SystemExit("The application role did not use the exact-title index. Inspect the saved plan.")


if __name__ == "__main__":
    main()
