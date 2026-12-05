#!/usr/bin/env python3
"""Does a key-value server do everything Precentis asks of Redis? (Redis → Valkey evaluation, 2026-11-08.)

Runs Precentis's own code paths against the server at REDIS_URL and checks the server itself after each one, because
the code falls back to in-process behaviour when the server is unreachable (a fallback must not pass as success):

- login throttle (INCR, EXPIRE)                  app.auth.throttle
- retrieval cache (GET, SET EX, INFO)             app.cache.redis
- tiered cache, sync and async (GET, SET EX)      app.cache.multi_tier
- invalidation after a matter changes (SCAN, DEL) app.cache.multi_tier.invalidate_for_matter
- source-sync job queue (LPUSH, RPOP)            app.sources.queue

    REDIS_URL=redis://127.0.0.1:6391/0 python scripts/kv_compat_check.py [--ops 2000]

Prints one line per check, the server's name and version, and the median and p95 latency of each operation through the
Python client. Exit 1 if any check fails. Writes keys under its own prefixes and removes them; use a scratch database.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import statistics
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ops", type=int, default=2000, help="operations per latency measurement")
    a = ap.parse_args()
    url = os.environ.get("REDIS_URL")
    if not url:
        sys.exit("Set REDIS_URL to the server to check")

    import redis

    from app.config import settings

    settings.redis_url = url
    settings.sources_queue_inline = False
    raw = redis.Redis.from_url(url, decode_responses=True)
    info = raw.info("server")
    name = "valkey" if info.get("server_name") == "valkey" or "valkey_version" in info else "redis"
    version = info.get("valkey_version") or info.get("redis_version")
    tag = uuid.uuid4().hex[:8]
    results: list[tuple[str, bool, str]] = []

    def check(label: str, ok: bool, note: str = "") -> None:
        results.append((label, ok, note))

    # 1. Login throttle: the count lives on the server and expires.
    from app.auth import throttle

    throttle._redis, throttle._redis_checked = None, False
    key = f"compat-{tag}"
    allowed = [throttle.hit(key, limit=3, window_seconds=30) for _ in range(5)]
    server_keys = [k for k in raw.scan_iter(match=f"*{key}*")]
    ttl = raw.ttl(server_keys[0]) if server_keys else -2
    check("throttle: 3 allowed then refused", allowed == [True, True, True, False, False], str(allowed))
    check("throttle: counter on the server with an expiry", bool(server_keys) and 0 < ttl <= 30, f"keys={server_keys} ttl={ttl}")
    for k in server_keys:
        raw.delete(k)

    # 2. Retrieval cache (app.cache.redis).
    from app.cache import redis as rcache

    rcache._client = None
    hits = [{"chunk_id": f"c-{tag}", "score": 0.5, "text": "Verwendung — ünïcode ✓"}]
    rcache.cache_set(f"q-{tag}", "MEM-X", ["bm25"], hits)
    check("retrieval cache: round trip (unicode intact)", rcache.cache_get(f"q-{tag}", "MEM-X", ["bm25"]) == hits)
    stats = rcache.cache_stats()
    check("retrieval cache: server stats readable", isinstance(stats, dict) and "hits" in stats, str({k: stats.get(k) for k in ("hits", "misses")}))

    # 3. Tiered cache, sync and async; 4. invalidation by SCAN + DEL.
    from app.cache import multi_tier as mt

    mt._redis = None
    mt.cache_set(mt.CacheTier.REVIEW, f"r-{tag}", value={"cells": [1, 2]})
    check("tiered cache (sync): round trip", mt.cache_get(mt.CacheTier.REVIEW, f"r-{tag}") == {"cells": [1, 2]})
    review_keys = [k for k in [mt._cache_key(mt.CacheTier.REVIEW, f"r-{tag}")] if raw.exists(k)]  # keys are hashed
    check("tiered cache: stored on the server with the tier TTL", bool(review_keys) and raw.ttl(review_keys[0]) > 6 * 86400,
          f"ttl={raw.ttl(review_keys[0]) if review_keys else None}")

    async def tiered_async() -> tuple[bool, int, int]:
        for i in range(30):
            await mt.cache_set_async(mt.CacheTier.RETRIEVAL, f"ret-{tag}-{i}", value={"i": i})
        got = await mt.cache_get_async(mt.CacheTier.RETRIEVAL, f"ret-{tag}-7")
        mine = [mt._cache_key(mt.CacheTier.RETRIEVAL, f"ret-{tag}-{i}") for i in range(30)]
        before = sum(raw.exists(k) for k in mine)
        deleted = await mt.invalidate_for_matter(f"MTR-{tag}")
        after = sum(raw.exists(k) for k in mine)
        return got == {"i": 7}, before, after if deleted >= before else -1

    ok_async, before, after = asyncio.run(tiered_async())
    check("tiered cache (async): round trip", ok_async)
    check("invalidation: SCAN + DEL clears the retrieval tier", before == 30 and after == 0, f"before={before} after={after}")
    for k in review_keys:
        raw.delete(k)

    # 5. Source-sync queue: first in, first out, on the server.
    from app.sources import queue as q

    jobs = [q.SourceJob(job_type=f"compat-{tag}", connection_id=f"conn-{i}", payload={"i": i}) for i in range(3)]
    for j in jobs:
        q.enqueue(j)
    on_server = raw.llen(f"compat-{tag}")
    out = [q.dequeue(f"compat-{tag}") for _ in range(4)]
    check("queue: jobs held on the server", on_server == 3, f"llen={on_server}")
    check("queue: first in, first out, then empty", [o.connection_id if o else None for o in out] == ["conn-0", "conn-1", "conn-2", None])
    raw.delete(f"compat-{tag}")

    # Latency through the client Precentis uses (one connection, sequential, as the app calls it).
    lat: dict[str, list[float]] = {"SET EX": [], "GET": [], "INCR": [], "LPUSH+RPOP": []}
    for i in range(a.ops):
        t = time.perf_counter(); raw.set(f"lat-{tag}-{i % 100}", "x" * 512, ex=60); lat["SET EX"].append(time.perf_counter() - t)
        t = time.perf_counter(); raw.get(f"lat-{tag}-{i % 100}"); lat["GET"].append(time.perf_counter() - t)
        t = time.perf_counter(); raw.incr(f"lat-{tag}-n"); lat["INCR"].append(time.perf_counter() - t)
        t = time.perf_counter(); raw.lpush(f"lat-{tag}-q", "j"); raw.rpop(f"lat-{tag}-q"); lat["LPUSH+RPOP"].append(time.perf_counter() - t)
    for k in raw.scan_iter(match=f"lat-{tag}*"):
        raw.delete(k)

    print(f"server: {name} {version}")
    for label, ok, note in results:
        print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"  ({note})" if note and not ok else ""))
    for op, xs in lat.items():
        xs.sort()
        print(f"latency {op:<11} median {statistics.median(xs) * 1e6:7.1f} µs   p95 {xs[int(len(xs) * 0.95)] * 1e6:7.1f} µs   (n={len(xs)})")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
