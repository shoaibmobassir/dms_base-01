"""Measure the typed relationship lookup with a disposable PostgreSQL projection."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
from unittest.mock import patch

import psycopg
from psycopg import sql

import ask_next_variants
from ask_competitor_benchmark import write
from ask_exact_lookup_scale import index_names


DDL = """
    CREATE SCHEMA ask_graph_projection;
    SET LOCAL search_path TO ask_graph_projection, public;
    CREATE TABLE relationships(firm_id text, source_id text, rel_type text, target_id text);
    CREATE TABLE matters(firm_id text, matter_id text, PRIMARY KEY(firm_id, matter_id));
    CREATE TABLE permissions(
        firm_id text, matter_id text, restricted boolean, allowed_members text[], denied_members text[],
        PRIMARY KEY(firm_id, matter_id)
    );
    INSERT INTO matters SELECT firm, target
    FROM unnest(ARRAY['F1','F2']) firm
    CROSS JOIN unnest(ARRAY['D-ALLOW','D-OPEN','D-BLOCK','D-DENY','D-OTHER']) target;
    INSERT INTO permissions
    SELECT firm_id, matter_id, matter_id IN ('D-ALLOW','D-BLOCK'),
           CASE WHEN matter_id = 'D-ALLOW' THEN ARRAY['reader'] ELSE ARRAY[]::text[] END,
           CASE WHEN matter_id = 'D-DENY' THEN ARRAY['reader'] ELSE ARRAY[]::text[] END
    FROM matters;
    INSERT INTO relationships
    SELECT 'F1', 'M-' || i / 5, 'similar_facts', 'D-OPEN'
    FROM generate_series(1, %s) series(i);
    INSERT INTO relationships VALUES
        ('F1','SELECTED','same_client','D-ALLOW'), ('F1','SELECTED','same_client','D-OPEN'),
        ('F1','SELECTED','same_client','D-BLOCK'), ('F1','SELECTED','same_client','D-DENY'),
        ('F1','SELECTED','similar_facts','D-OTHER'), ('F2','SELECTED','same_client','D-OTHER'),
        ('F1','D-OTHER','same_client','SELECTED');
    GRANT USAGE ON SCHEMA ask_graph_projection TO precentis_app;
    GRANT SELECT ON ALL TABLES IN SCHEMA ask_graph_projection TO precentis_app;
"""


def measure(conn, repeats):
    with patch.object(ask_next_variants, "_fetch", return_value=[]) as fetch:
        ask_next_variants._linked(conn, "SELECTED", "reader", "same_client")
    _, statement, params = fetch.call_args.args
    conn.execute("SET LOCAL ROLE precentis_app")
    rows = ask_next_variants._linked(conn, "SELECTED", "reader", "same_client")
    ids = [row["matter_id"] for row in rows]
    assert ids == ["D-ALLOW", "D-OPEN"], ids
    timings = []
    for _ in range(repeats):
        plan = conn.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + statement, params).fetchone()[0][0]
        timings.append(plan["Execution Time"])
    conn.execute("RESET ROLE")
    return {"visible_ids": ids, "execution_ms": timings, "indexes": index_names(plan["Plan"]), "plan": plan}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edges", type=int, default=1_000_000)
    parser.add_argument("--repeats", type=int, default=10)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.edges < 1 or args.repeats < 1:
        parser.error("Use positive edge and repeat counts.")
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        if conn.info.dbname != "ask_bench":
            raise SystemExit("Use the disposable ask_bench database.")
        with conn.transaction(force_rollback=True):
            conn.execute(sql.SQL(DDL.replace("%s", "{}")).format(sql.Literal(args.edges)))
            conn.execute("SET LOCAL app.firm_id = 'F1'")
            conn.execute("ANALYZE relationships; ANALYZE matters; ANALYZE permissions")
            baseline = measure(conn, args.repeats)
            conn.execute("CREATE INDEX idx_rel_source ON relationships(source_id, rel_type); ANALYZE relationships")
            existing = measure(conn, args.repeats)
            conn.execute("DROP INDEX idx_rel_source")
            conn.execute("CREATE INDEX idx_rel_tenant ON relationships(firm_id, source_id, rel_type, target_id); ANALYZE relationships")
            tenant = measure(conn, args.repeats)
    write(args.out, {"distractor_edges": args.edges, "baseline": baseline, "existing_index": existing, "tenant_index": tenant})


if __name__ == "__main__":
    main()
