"""Ingest worker: parses, indexes and embeds queued upload batches off the API process.

    python -m app.workers.ingest                    # run until SIGTERM/SIGINT
    python -m app.workers.ingest --concurrency 4    # four batches at a time in this process
    python -m app.workers.ingest --once             # process at most one batch and exit

Batches are claimed with ``FOR UPDATE SKIP LOCKED`` so any number of workers, on any number of hosts, can run.
Order: small interactive uploads first (``priority``), then the firm with the fewest batches already running (one
firm's bulk import does not hold up another firm's upload), then oldest first.
A claimed batch is kept alive by a heartbeat every INGEST_HEARTBEAT_SECONDS, also while one long file is being read.
A batch whose worker stopped heartbeating for INGEST_STALE_MINUTES is reclaimed and resumes from the files not yet
done; after INGEST_MAX_ATTEMPTS claims it is held as failed for an administrator (a file that kills its worker every
time must not loop forever). Per-file failures are isolated inside ``process_upload_batch``.
Closing the browser changes nothing: the batch and every file's state live in the database.
"""
from __future__ import annotations

import argparse
import logging
import signal
import threading
from contextlib import contextmanager

from app.config import settings
from app.db.connection import connect
from app.db.firm_context import use_firm
from app.ingest.upload_batch import process_upload_batch

log = logging.getLogger("ingest-worker")
_stop = threading.Event()

CLAIM_SQL = """
UPDATE upload_batches SET status = 'running', attempts = attempts + 1, updated_at = now()
WHERE batch_id = (
    SELECT b.batch_id FROM upload_batches b
    WHERE (b.status = 'queued'
           OR (b.status = 'running' AND b.updated_at < now() - make_interval(mins => %(stale)s)
               AND b.attempts < %(max_attempts)s))
      AND b.priority >= %(min_priority)s
    ORDER BY b.priority DESC,
             (SELECT count(*) FROM upload_batches r WHERE r.firm_id = b.firm_id AND r.status = 'running'
                AND r.updated_at >= now() - make_interval(mins => %(stale)s)),
             b.created_at
    FOR UPDATE OF b SKIP LOCKED
    LIMIT 1
)
RETURNING batch_id, created_by, firm_id, attempts
"""

# A batch reclaimed this many times without finishing is the dead letter: kept, marked, never claimed again.
GIVE_UP_SQL = """
UPDATE upload_batches
SET status = 'failed', updated_at = now(),
    error_summary = 'Stopped after ' || attempts || ' attempts: a file in this batch keeps stopping the worker. '
                    || 'Retry it, or remove the file and upload the rest again.'
WHERE status = 'running' AND updated_at < now() - make_interval(mins => %(stale)s) AND attempts >= %(max_attempts)s
RETURNING batch_id, firm_id
"""


def enqueue(batch_id: str) -> None:
    with connect() as conn:
        conn.execute(
            """UPDATE upload_batches SET status = 'queued', updated_at = now(),
                      priority = CASE WHEN coalesce(total_files, 0) <= %s THEN 1 ELSE 0 END
                WHERE batch_id = %s AND status <> 'running'""",
            (settings.ingest_interactive_files, batch_id),
        )
        conn.commit()


def _params(min_priority: int = 0) -> dict:
    return {"stale": settings.ingest_stale_minutes, "max_attempts": settings.ingest_max_attempts, "min_priority": min_priority}


def give_up_on_poison() -> list[str]:
    """Hold as failed the batches that have used up their attempts. Returns their ids."""
    with connect("system") as conn:
        rows = conn.execute(GIVE_UP_SQL, _params()).fetchall()
        conn.commit()
    for r in rows:
        log.error("batch %s (%s) held as failed after %s attempts", r["batch_id"], r["firm_id"], settings.ingest_max_attempts)
    return [r["batch_id"] for r in rows]


@contextmanager
def _heartbeat(batch_id: str):
    """Keep the claim fresh while the batch is processed, however long a single file takes."""
    done = threading.Event()

    def beat() -> None:
        while not done.wait(settings.ingest_heartbeat_seconds):
            try:
                with connect("system") as conn:
                    conn.execute("UPDATE upload_batches SET updated_at = now() WHERE batch_id = %s AND status = 'running'",
                                 (batch_id,))
                    conn.commit()
            except Exception:  # noqa: BLE001 — a missed beat is retried; the batch is not lost
                log.warning("heartbeat failed for batch %s", batch_id, exc_info=True)

    thread = threading.Thread(target=beat, name=f"heartbeat-{batch_id}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join(timeout=5)


def prerender(batch_id: str) -> int:
    """Make the page preview of each office file the batch indexed, so the first lawyer to open it does not wait for
    the conversion. Best effort: a file that cannot be converted is shown with the viewer's own error later."""
    if not settings.ingest_prerender:
        return 0
    from pathlib import Path

    from app.documents.pdf_render import CONVERTIBLE_SUFFIXES, RenderUnavailable, to_pdf
    from app.storage.object_store import get_object_store

    with connect() as conn:
        files = conn.execute(
            "SELECT relative_path, storage_uri FROM upload_batch_files WHERE batch_id = %s AND status = 'indexed'",
            (batch_id,)).fetchall()
    store = get_object_store()
    made = 0
    for f in files:
        name = Path(f["relative_path"]).name
        if Path(name).suffix.lower() not in CONVERTIBLE_SUFFIXES - {".txt"}:
            continue
        try:
            to_pdf(store.get(f["storage_uri"]), None, name)
            made += 1
        except RenderUnavailable:
            return made  # no converter on this host: nothing else will convert either
        except Exception:  # noqa: BLE001
            log.warning("preview not made for %s in batch %s", name, batch_id, exc_info=True)
    return made


def run_once(min_priority: int = 0) -> str | None:
    """Claim and process one batch. Returns its id, or None if the queue is empty.

    The queue spans firms, so the claim uses the owner login; the batch itself is then processed as its own
    firm (row-level security applies to everything the pipeline reads and writes)."""
    give_up_on_poison()
    with connect("system") as conn:
        row = conn.execute(CLAIM_SQL, _params(min_priority)).fetchone()
        conn.commit()
    if row is None:
        return None
    batch_id = row["batch_id"]
    log.info("processing batch %s (%s), attempt %s", batch_id, row["firm_id"], row["attempts"])
    with use_firm(row["firm_id"]), _heartbeat(batch_id):
        try:
            result = process_upload_batch(batch_id, created_by=row["created_by"])
            log.info("batch %s: %s (indexed %s, failed %s)", batch_id, result["status"], result["indexed"], result["failed"])
            if result["indexed"]:
                log.info("batch %s: %s previews made", batch_id, prerender(batch_id))
        except Exception:  # noqa: BLE001 — never kill the worker; mark and move on
            log.exception("batch %s crashed", batch_id)
            with connect() as conn:
                conn.execute("UPDATE upload_batches SET status = 'failed', updated_at = now() WHERE batch_id = %s", (batch_id,))
                conn.commit()
    return batch_id


def _loop(poll_seconds: float, min_priority: int = 0) -> None:
    while not _stop.is_set():
        try:
            if run_once(min_priority) is None:
                _stop.wait(poll_seconds)
        except Exception:  # noqa: BLE001 — a database blip must not end the worker
            log.exception("claim failed; retrying")
            _stop.wait(poll_seconds)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    parser.add_argument("--concurrency", type=int, default=1, help="batches processed at once by this process")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(threadName)s %(name)s %(message)s")
    from app.observability import redaction

    redaction.install()

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: _stop.set())

    if args.once:
        run_once()
        return 0
    log.info("ingest worker started: %s at a time, stale after %s min, %s attempts",
             args.concurrency, settings.ingest_stale_minutes, settings.ingest_max_attempts)
    # With more than one thread, the first takes only the small uploads people are waiting on (priority 1), so a
    # bulk import or a long scan never leaves someone's few files queued behind it.
    n = max(1, args.concurrency)
    threads = [threading.Thread(target=_loop, args=(args.poll_seconds, 1 if n > 1 and i == 0 else 0), name=f"ingest-{i + 1}")
               for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    log.info("ingest worker stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
