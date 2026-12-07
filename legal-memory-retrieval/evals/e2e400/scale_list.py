"""Measure deep paging on a million-row PostgreSQL document-list projection."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from time import perf_counter

import psycopg


VISIBILITY = "firm_id = 1 AND (visibility = 0 OR reader_id = 11) AND NOT archived"
ORDER = "ORDER BY doc_date DESC, document_id DESC"
PAGE_SIZE = 50


def timed(operation, repetitions=25):
    values, example = [], None
    for i in range(repetitions + 2):
        start = perf_counter()
        example = operation()
        ms = (perf_counter() - start) * 1000
        if i >= 2:
            values.append(ms)
    values.sort()
    return {"p50_ms": round(values[len(values)//2], 2), "p95_ms": round(values[math.ceil(.95*len(values))-1], 2),
            "n": len(values)}, example


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dsn", help="Dedicated local scratch PostgreSQL database.")
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    if "quality_e2e400" not in options.dsn:
        parser.error("Use a dedicated quality_e2e400 scratch database.")
    with psycopg.connect(options.dsn, autocommit=True) as conn:
        conn.execute("SET work_mem TO '24MB'")
        conn.execute("""CREATE TEMP TABLE list_projection AS
            SELECT g AS document_id,
                   CASE WHEN g % 10 < 8 THEN 1 ELSE 2 + g % 10 END AS firm_id,
                   1 + (g / 10 % 12000) AS matter_id,
                   date '2018-01-01' + (g % 2700)::int AS doc_date,
                   CASE WHEN g % 19 = 0 THEN 1 ELSE 0 END AS visibility,
                   CASE WHEN g % 3 = 0 THEN 11 ELSE 12 END AS reader_id,
                   g % 47 = 0 AS archived
            FROM generate_series(1, 1000000) g""")
        conn.execute("""CREATE INDEX ON list_projection (firm_id, doc_date DESC, document_id DESC)
                   INCLUDE (visibility, reader_id, archived)""")
        conn.execute("VACUUM ANALYZE list_projection")
        count = conn.execute(f"SELECT count(*) FROM list_projection WHERE {VISIBILITY}").fetchone()[0]
        results = {"projection_rows": 1_000_000, "visible_rows": count,
                   "projection_bytes": conn.execute("SELECT pg_total_relation_size('list_projection')").fetchone()[0],
                   "page_size": PAGE_SIZE, "pages": {}}
        for offset in (0, 5000, 100000, 500000):
            def offset_count():
                page = conn.execute(f"SELECT doc_date, document_id FROM list_projection WHERE {VISIBILITY} "
                                    f"{ORDER} LIMIT %s OFFSET %s", (PAGE_SIZE, offset)).fetchall()
                total = conn.execute(f"SELECT count(*) FROM list_projection WHERE {VISIBILITY}").fetchone()[0]
                assert total == count
                return page

            cursor = conn.execute(f"SELECT doc_date, document_id FROM list_projection WHERE {VISIBILITY} "
                                  f"{ORDER} LIMIT 1 OFFSET %s", (offset-1,)).fetchone() if offset else None

            def keyset():
                after = " AND (doc_date, document_id) < (%s, %s)" if cursor else ""
                return conn.execute(f"SELECT doc_date, document_id FROM list_projection WHERE {VISIBILITY}"
                                    f"{after} {ORDER} LIMIT %s", (*cursor, PAGE_SIZE+1) if cursor else (PAGE_SIZE+1,)).fetchall()

            offset_time, old = timed(offset_count)
            seek_time, new = timed(keyset)
            assert old == new[:PAGE_SIZE] and len(new) == PAGE_SIZE+1
            results["pages"][str(offset)] = {"offset_with_count": offset_time, "cursor_with_next_page_hint": seek_time,
                                             "identical_visible_rows": len(old)}
        options.out.write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
