"""The background loops, once per deployment (plan 36): `python -m app.workers.jobs`.

The API starts these itself in development. A deployment with several API workers or replicas starts the API with
RUN_BACKGROUND_JOBS=false and runs this process once, so each loop runs exactly once:

- the access refresher (staffing that ended and grants that expired lose access on time; sign-in housekeeping);
- the webhooks loop (the audit trail announced to other systems; old secrets sealed; deliveries retried);
- the version file check (a daily sample of stored files re-hashed against the hash recorded for them, plan 38).
"""
from __future__ import annotations

import logging
import signal
import threading

log = logging.getLogger("precentis.jobs")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from app.access import refresher
    from app.db.connection import init_sync_pool
    from app.integrations import webhooks
    from app.storage import integrity

    try:
        init_sync_pool()
    except Exception:  # noqa: BLE001 — connections are opened lazily if the pool cannot start
        log.warning("sync pool did not start; connecting lazily")
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    refresher.start()
    webhooks.start()
    from app.config import settings
    from app.ops import jobs as ops_jobs

    integrity.start()
    if settings.feature_matter_ops:
        ops_jobs.start()  # payment reminders and escalation (plan 48)
    log.info("background jobs running: access refresher, webhooks, version file check, ops reminders")
    stop.wait()
    webhooks.stop()
    integrity.stop()
    ops_jobs.stop()
    log.info("background jobs stopped")


if __name__ == "__main__":
    main()
