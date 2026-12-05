# Redis → Valkey (decided 2026-11-08; not yet run on any shared or production server)

**Decision.** The key-value store is Valkey **9.1.3** (`valkey/valkey:9.1.3-alpine3.24`, BSD-3-Clause), pinned, in both
compose files. Reason: the image we had, `redis:7-alpine`, follows the newest Redis 7.x; Redis 7.4–7.8 is under
RSALv2/SSPLv1 (source-available), Redis 8 adds AGPLv3 as an option, and Redis ≤ 7.2 is BSD but past its support. Which
terms apply depends on the exact version deployed, which the floating tag did not fix. Valkey keeps an open-source
licence, is a Linux Foundation project, and speaks the same protocol.

## What Precentis keeps there

Only data that can be lost: caches (retrieval, tiered, review cells; GET / SET EX / SCAN / DEL / INFO) and sign-in
rate-limit counters (INCR / EXPIRE). The ingest queue is in Postgres (`upload_batches`, `FOR UPDATE SKIP LOCKED`). The
source-sync queue (LPUSH / RPOP) uses the store only with `SOURCES_QUEUE_INLINE=false` and source sync on; both are off
by default, so it is empty in production. Nothing has to be copied across.

That matters because Valkey reads data files from Redis up to 7.2 only; files written by Redis 7.4 and later cannot be
loaded (valkey.io/topics/migration). We start Valkey empty on a new volume instead.

## Evidence (native servers on a developer machine, 2026-11-08)

| Check | Valkey 9.1.3 | Redis 8.4.0 |
|---|---|---|
| `scripts/kv_compat_check.py`: Precentis's own throttle, caches (sync and async), invalidation and queue, each verified on the server (10 checks) | 10/10 | 10/10 |
| Same, with deprecation warnings as errors (after moving `setex` to `set(..., ex=)`) | 10/10 | — |
| Persistence (append-only on): 1,002 keys, a 50-job queue and TTLs written, server restarted | all back, order and TTLs kept | — |
| Throughput, `*-benchmark -n 100000 -c 20 -d 512`, two rounds (requests/s) | SET 46–58k, GET 60–67k, INCR 50–57k, LPUSH 48–62k, RPOP 57–64k | SET 49–53k, GET 61k, INCR 36–56k, LPUSH 44–57k, RPOP 48–59k |
| Latency through Precentis's Python client, sequential (median) | GET 104 µs, SET EX 115 µs | GET 117 µs, SET EX 130 µs |
| Rollback rehearsal: Redis stopped with data and a pending job; Valkey run on its own directory; Redis restarted | — | data and job intact |

Same within noise; Precentis's load is several orders of magnitude below either. The unit-test suite does not reach a
real Redis (the throttle is replaced in-process), so `kv_compat_check.py` is the compatibility test: run it against
the new server before and after the switch.

Not done here: the container image itself (Docker was unavailable on the test machine), a soak under production
traffic, and a test on the production host's architecture.

## Switching a server (staging first; production only with the owner's go-ahead)

1. `git pull` the release that contains this change; read `deploy/docker-compose.prod.yml` (service `redis` now runs
   Valkey on volume `valkeydata`; `redisdata` is kept).
2. Check the queue is empty: `docker compose exec redis redis-cli --scan --pattern '*' | grep -v -e '^retrieve:' -e '^ret:' -e '^ch:' -e '^ans:' -e '^emb:' -e '^gc:' -e '^rev:' -e '^throttle:'`
   lists anything that is not a cache or a counter; it should print nothing.
3. `docker compose pull redis && docker compose up -d redis` (Valkey starts empty), then `docker compose up -d api worker jobs`.
4. Verify: `docker compose exec api python scripts/kv_compat_check.py` with `REDIS_URL=redis://redis:6379/15` (a spare
   database number), `/api/system/ready` green, sign-in works, a search runs twice (the second from cache).
5. Watch for a day: error logs mentioning Redis, sign-in throttling, cache hit rate (`/api/system` cache stats).

## Rollback (minutes)

Set the service back to `image: redis:7.2-alpine` (or the exact Redis version that ran before), `command:
["redis-server", "--appendonly", "yes"]`, `volumes: [redisdata:/data]`, and `docker compose up -d redis api worker
jobs`. Redis's volume was never touched. Losing Valkey's caches on the way back costs only a few slower first searches.

Once settled (two weeks without a rollback): remove the `redisdata` volume and its line in the compose file.
