#!/usr/bin/env python3
"""Preflight, backfill, index, and cutover for Cohere Embed v5 Pro (halfvec(2048)).

Targets only the specified firm slugs (default: aster-rowe,vinvere). Leaves MiniLM
columns and all other firms untouched.

Usage:
    python scripts/migrate_cohere_embeddings.py --inventory
    python scripts/migrate_cohere_embeddings.py --benchmark 200
    python scripts/migrate_cohere_embeddings.py --backfill
    python scripts/migrate_cohere_embeddings.py --build-index
    python scripts/migrate_cohere_embeddings.py --flip-setting
    python scripts/migrate_cohere_embeddings.py --rollback
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")
load_dotenv(ROOT / ".env.example")

import psycopg
from psycopg.rows import dict_row

from app.embeddings.cohere import CohereV5Embedder

USD_PER_M_TOKENS = 0.12
DEFAULT_SLUGS = "aster-rowe,vinvere,vincere,vincere-legal"


def _connect(db_url: str, *, autocommit: bool = False):
    return psycopg.connect(db_url, autocommit=autocommit, row_factory=dict_row)


def _resolve_firms(conn, slugs: list[str]) -> list[dict]:
    rows = conn.execute(
        "SELECT firm_id, name, slug FROM firms WHERE slug = ANY(%s) ORDER BY firm_id",
        (slugs,),
    ).fetchall()
    return list(rows)


def cmd_inventory(db_url: str, slugs: list[str]) -> None:
    with _connect(db_url) as conn:
        ext = conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()
        version = ext["extversion"] if ext else None
        print(f"pgvector_version: {version}")
        if not version or tuple(int(x) for x in version.split(".")[:2]) < (0, 7):
            print("ERROR: pgvector >= 0.7.0 is required for halfvec(2048).", file=sys.stderr)
            sys.exit(1)

        firms = _resolve_firms(conn, slugs)
        if not firms:
            print(f"ERROR: No firms found matching slugs={slugs}", file=sys.stderr)
            sys.exit(1)

        firm_ids = [f["firm_id"] for f in firms]
        print("target_firms:", firms)

        total_tokens = 0
        for table, text_col in (("chunks", "text"), ("matter_profiles", "profile_text")):
            rows = conn.execute(
                f"""
                SELECT firm_id,
                       count(*) AS total_rows,
                       coalesce(sum(length({text_col})), 0) AS total_chars
                FROM {table}
                WHERE firm_id = ANY(%s)
                GROUP BY firm_id
                ORDER BY firm_id
                """,
                (firm_ids,),
            ).fetchall()
            for r in rows:
                est_tokens = r["total_chars"] / 4.0
                total_tokens += est_tokens
                est_usd = est_tokens / 1e6 * USD_PER_M_TOKENS
                print(
                    f"  {table} firm={r['firm_id']} rows={r['total_rows']} "
                    f"chars={r['total_chars']} est_tokens={est_tokens:,.0f} est_usd=${est_usd:.2f}"
                )
        print(f"TOTAL est_tokens={total_tokens:,.0f} est_embed_usd=${total_tokens / 1e6 * USD_PER_M_TOKENS:.2f}")


def cmd_benchmark(db_url: str, slugs: list[str], limit: int) -> None:
    embedder = CohereV5Embedder()
    with _connect(db_url) as conn:
        firms = _resolve_firms(conn, slugs)
        firm_ids = [f["firm_id"] for f in firms]
        rows = conn.execute(
            "SELECT text FROM chunks WHERE firm_id = ANY(%s) ORDER BY chunk_id LIMIT %s",
            (firm_ids, limit),
        ).fetchall()
    texts = [r["text"] for r in rows]
    t0 = time.perf_counter()
    vecs = embedder.encode(texts, input_type="search_document")
    dt = time.perf_counter() - t0
    print(f"benchmark: {len(vecs)} chunks in {dt:.2f}s ({len(vecs) / max(dt, 1e-6):.1f} chunks/s, dim={len(vecs[0]) if vecs else 0})")


def cmd_backfill(db_url: str, slugs: list[str], batch_size: int, workers: int = 8) -> None:
    from concurrent.futures import ThreadPoolExecutor

    embedder = CohereV5Embedder(batch_size=batch_size)
    with _connect(db_url) as conn:
        firms = _resolve_firms(conn, slugs)
        firm_ids = [f["firm_id"] for f in firms]
        if not firm_ids:
            raise SystemExit(f"No firms matched {slugs}")

        for table, id_col, text_col in (
            ("chunks", "chunk_id", "text"),
            ("matter_profiles", "matter_id", "profile_text"),
        ):
            done = 0
            t0 = time.perf_counter()
            fetch_limit = batch_size * max(workers, 1)
            with ThreadPoolExecutor(max_workers=max(workers, 1)) as pool:
                while True:
                    rows = conn.execute(
                        f"""
                        SELECT {id_col} AS id, {text_col} AS body
                        FROM {table}
                        WHERE firm_id = ANY(%s) AND embedding_cohere IS NULL
                        ORDER BY {id_col}
                        LIMIT %s
                        """,
                        (firm_ids, fetch_limit),
                    ).fetchall()
                    if not rows:
                        break
                    sub_batches = [rows[i : i + batch_size] for i in range(0, len(rows), batch_size)]
                    futs = [
                        pool.submit(embedder.encode, [r["body"] for r in sb], input_type="search_document")
                        for sb in sub_batches
                    ]
                    with conn.cursor() as cur:
                        for sb, fut in zip(sub_batches, futs):
                            vectors = fut.result()
                            for row, vec in zip(sb, vectors):
                                cur.execute(
                                    f"UPDATE {table} SET embedding_cohere = %s::halfvec(2048) WHERE {id_col} = %s",
                                    (json.dumps(vec), row["id"]),
                                )
                    conn.commit()
                    done += len(rows)
                    rate = done / max(time.perf_counter() - t0, 1e-6)
                    print(f"[{table}] embedded {done} ({rate:.1f} rows/s)", flush=True)


def cmd_build_index(db_url: str) -> None:
    with _connect(db_url, autocommit=True) as conn:
        for name, table in (
            ("idx_chunks_embedding_cohere_hnsw", "chunks"),
            ("idx_matter_profiles_embedding_cohere_hnsw", "matter_profiles"),
        ):
            print(f"building {name} CONCURRENTLY...", flush=True)
            t0 = time.perf_counter()
            conn.execute(
                f"""
                CREATE INDEX CONCURRENTLY IF NOT EXISTS {name}
                ON {table} USING hnsw (embedding_cohere halfvec_cosine_ops)
                WITH (m = 16, ef_construction = 64)
                WHERE embedding_cohere IS NOT NULL
                """
            )
            print(f"built {name} in {time.perf_counter() - t0:.1f}s", flush=True)


def cmd_set_model(db_url: str, slugs: list[str], value: str) -> None:
    with _connect(db_url) as conn:
        firms = _resolve_firms(conn, slugs)
        for f in firms:
            conn.execute(
                """
                INSERT INTO firm_settings (firm_id, key, value)
                VALUES (%s, 'embedding.model', %s::jsonb)
                ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value
                """,
                (f["firm_id"], json.dumps(value)),
            )
            print(f"set embedding.model={value} for {f['firm_id']} ({f['slug']})")
        conn.commit()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""))
    ap.add_argument("--slugs", default=DEFAULT_SLUGS)
    ap.add_argument("--batch-size", type=int, default=96)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--inventory", action="store_true")
    ap.add_argument("--benchmark", type=int, default=0)
    ap.add_argument("--backfill", action="store_true")
    ap.add_argument("--build-index", action="store_true")
    ap.add_argument("--flip-setting", action="store_true")
    ap.add_argument("--rollback", action="store_true")
    args = ap.parse_args()

    if not args.database_url:
        raise SystemExit("DATABASE_URL is required (or pass --database-url)")
    slugs = [s.strip() for s in args.slugs.split(",") if s.strip()]

    if args.inventory:
        cmd_inventory(args.database_url, slugs)
    if args.benchmark > 0:
        cmd_benchmark(args.database_url, slugs, args.benchmark)
    if args.backfill:
        cmd_backfill(args.database_url, slugs, args.batch_size, args.workers)
    if args.build_index:
        cmd_build_index(args.database_url)
    if args.flip_setting:
        cmd_set_model(args.database_url, slugs, "cohere-v5-pro")
    if args.rollback:
        cmd_set_model(args.database_url, slugs, "minilm")


if __name__ == "__main__":
    main()
