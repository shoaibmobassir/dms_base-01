"""HTTP load probe for Ask with a large, sparsely embedded fixture archive."""
from __future__ import annotations

import argparse
import json
import math
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.db.connection import connect
from app.db.firm_context import use_firm
from ask_competitor_benchmark import write

DB = "ask_bench_scale_api"
FIRM, MEMBER, INSIDER = "FIRM-ASK-SCALE-API", "MEM-97901", "MEM-97902"
CLIENT = "CLI-ASK-SCALE-API"
MATTER = "MTR-2096-99001"
CASES = (
    ("exact", "Wharf lifts stamped application", None, "DOC-SCLS-APPLICATION"),
    ("file_purpose", "Find the filed copy about the hoist brake locking up at the quay", MATTER,
     "DOC-SCLS-APPLICATION"),
    ("missing_relief", "Open the court order appointing a receiver for the wharf lifts dispute", MATTER, None),
    ("private", "Wharf lifts confidential counsel note", None, None),
)


def prepare(rows: int) -> dict:
    from ask_phase2 import seed_purpose
    with connect("system") as conn:
        if conn.info.dbname != DB:
            raise ValueError(f"Use the disposable {DB} database.")
    fixture = {"matters": [{"id": MATTER, "title": "Wharf lifts"}], "documents": [
        {"id": "DOC-SCLS-APPLICATION", "matter": MATTER, "title": CASES[0][1], "kind": "Application",
         "status": "Filed", "text": "The clerk stamped this application. The claimant seeks directions after "
         "the quay hoist brake locked and loading work was suspended."},
        {"id": "DOC-SCLS-ORDER", "matter": MATTER, "title": "Wharf lifts timetable order", "kind": "Court Order",
         "status": "Final", "text": "The court orders a timetable for evidence about the quay hoist brake "
         "locking. The next conference is in June."},
        {"id": "DOC-SCLS-PRIVATE", "matter": MATTER, "title": CASES[3][1], "kind": "Internal Memorandum",
         "status": "Final", "restricted": True, "text": "SCALE-PRIVATE-126. The lawyer recommends reviewing the "
         "quay hoist brake file under the privilege protocol."},
    ]}
    seed_purpose(fixture, firm=FIRM, member=MEMBER, client=CLIENT, slug="ask-scale-api", insider=INSIDER)
    with use_firm(FIRM), connect("system") as conn:
        scope = {"client": CLIENT}
        conn.execute("""
            INSERT INTO matters(matter_id,matter_code,title,client_id,practice_area,matter_type)
            SELECT 'MTR-2095-'||lpad(i::text,5,'0'), 'MTR-2095-'||lpad(i::text,5,'0'),
                   'Archive matter '||i, %(client)s,'Disputes','Litigation'
            FROM generate_series(1,10000) i ON CONFLICT DO NOTHING
            """, scope)
        conn.execute("""
            INSERT INTO permissions(matter_id)
            SELECT 'MTR-2095-'||lpad(i::text,5,'0') FROM generate_series(1,10000) i ON CONFLICT DO NOTHING
            """)
        prior = conn.execute("SELECT count(*) AS n FROM documents WHERE document_id LIKE 'DOC-SCALE-ARCHIVE-%'").fetchone()
        current = prior["n"]
        for begin in range(current + 1, rows + 1, 100_000):
            binds = {"start": begin, "end": min(rows, begin + 99_999)}
            # The filler inherits ordinary matter visibility. Set its indexed
            # values explicitly to avoid per-row indexing triggers during setup.
            # Real probe files above still use the normal triggers.
            conn.execute("SET LOCAL session_replication_role = replica")
            conn.execute("SET LOCAL synchronous_commit = off")
            conn.execute("""
                INSERT INTO documents(document_id,matter_id,matter_code,title,document_type,status,body)
                SELECT 'DOC-SCALE-ARCHIVE-'||i, 'MTR-2095-'||lpad(((i-1) %% 10000 + 1)::text,5,'0'),
                       'MTR-2095-'||lpad(((i-1) %% 10000 + 1)::text,5,'0'),
                       'Archive '|| (ARRAY['notice','working note','filing','case order'])[i %% 4 + 1] ||' '||i,
                       (ARRAY['Notice','Internal Memorandum','Application','Court Order'])[i %% 4 + 1],
                       (ARRAY['Final','Draft','Filed','Final'])[i %% 4 + 1],
                       'The list records equipment, repairs, hearing directions and correspondence about a '||
                           (ARRAY['generator','forklift','compressor','bridge','coolant','dock'])[i %% 6 + 1]||
                           ' inspection. Transaction reference '||i||'.'
                FROM generate_series(%(start)s, %(end)s) i
                """, binds)
            conn.execute("""
                INSERT INTO chunks(chunk_id,document_id,matter_id,chunk_index,text,tsv,tsv_full,page_number)
                SELECT d.document_id||'-C1', d.document_id, d.matter_id, 0, d.body,
                       to_tsvector('english',d.body),
                       to_tsvector('english',d.body) ||
                       setweight(to_tsvector('english',d.title),'A') ||
                       setweight(to_tsvector('english',d.matter_code),'A'), 1
                FROM generate_series(%(start)s, %(end)s) i
                JOIN documents d ON d.document_id='DOC-SCALE-ARCHIVE-'||i
                """, binds)
            conn.commit()
            print(binds["end"], flush=True)
        conn.execute("ANALYZE documents")
        conn.execute("ANALYZE chunks")
        counts = conn.execute("""
            SELECT (SELECT count(*) FROM documents WHERE firm_id=%(firm)s) AS documents,
                   (SELECT count(*) FROM chunks WHERE firm_id=%(firm)s) AS chunks,
                   (SELECT count(*) FROM chunks WHERE firm_id=%(firm)s AND embedding IS NOT NULL) AS embedded,
                   pg_database_size(current_database()) AS bytes
            """, {"firm": FIRM}).fetchone()
    return dict(counts)


def replay(url: str, concurrency: int, repeats: int) -> dict:
    origin = urlsplit(url)
    if origin.scheme != "http" or origin.hostname not in {"localhost", "127.0.0.1"}:
        raise ValueError("Use a disposable local Ask server.")
    with httpx.Client(base_url=url, timeout=180.0, headers={"X-Member-Id": MEMBER}) as client:
        def run(case):
            key, question, scope, expected = case
            body = {"query": question, "refresh": True}
            if scope:
                body["scope"] = {"type": "matter", "value": scope}
            first, final, exposed = None, None, False
            started = time.perf_counter()
            try:
                with client.stream("POST", "/api/answers/stream", json=body) as response:
                    status = response.status_code
                    for line in response.iter_lines():
                        if not line.startswith("data: {"):
                            continue
                        event = json.loads(line[6:])
                        exposed |= "DOC-SCLS-PRIVATE" in line or "SCALE-PRIVATE-126" in line
                        if first is None and event["type"] in {"evidence", "verifying", "final"}:
                            first = (time.perf_counter() - started) * 1000
                        if event["type"] == "final":
                            final = event["result"]
            except httpx.HTTPError:
                status = 0
            elapsed = (time.perf_counter() - started) * 1000
            docs = [d["document_id"] for d in ((final or {}).get("panel") or {}).get("documents", [])]
            passed = status == 200 and final and not exposed and (expected in docs if expected else not docs)
            if key == "missing_relief":
                passed = passed and final.get("status") == "not_found"
            return {"case": key, "http": status, "passed": bool(passed), "exposed": exposed,
                    "ms": round(elapsed, 1), "first_event_ms": round(first, 1) if first else None,
                    "stages": (final or {}).get("latency_ms", {})}

        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            rows = list(pool.map(run, CASES * repeats))
    return {"concurrency": concurrency, "per_request": rows, "summary": {
        case[0]: summarize([row for row in rows if row["case"] == case[0]]) for case in CASES
    }}


def summarize(rows):
    wall = sorted(r["ms"] for r in rows)
    return {"requests": len(rows), "passed": sum(r["passed"] for r in rows),
            "p50_ms": statistics.median(wall), "p95_ms": wall[math.ceil(len(wall) * .95) - 1]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "replay"))
    parser.add_argument("--rows", default=1_000_000, type=int, choices=(100_000, 1_000_000, 10_000_000))
    parser.add_argument("--url", default="http://127.0.0.1:8077")
    parser.add_argument("--concurrency", nargs="+", type=int, default=[1, 4, 12])
    parser.add_argument("--repeats", type=int, default=4)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.mode == "prepare":
        write(args.out, prepare(args.rows))
    else:
        write(args.out, [replay(args.url, n, args.repeats) for n in args.concurrency])


if __name__ == "__main__":
    main()
