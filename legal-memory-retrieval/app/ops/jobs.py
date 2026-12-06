"""MatterOps background loop (plan 48, 2.6): payment reminders and escalation, once an hour, for every firm."""
from __future__ import annotations

import logging
import threading

log = logging.getLogger(__name__)
INTERVAL_SECONDS = 3600
_stop = threading.Event()
_started = False


def run_once() -> dict:
    from app.db.connection import connect
    from app.db.firm_context import use_firm
    from app.ops import payments

    fired: dict[str, dict] = {}
    with connect("system") as conn:
        firms = [r["firm_id"] for r in conn.execute("SELECT firm_id FROM firms WHERE firm_id <> 'FIRM-SYSTEM'").fetchall()]
    for firm in firms:
        try:
            with use_firm(firm), connect() as conn:
                fired[firm] = payments.run_reminders(conn)
        except Exception:  # one firm's failure never stops the others
            log.exception("ops reminders failed for %s", firm)
    return fired


def _loop() -> None:
    while not _stop.is_set():
        try:
            run_once()
        except Exception:  # retried on the next tick
            log.exception("ops reminder pass failed")
        _stop.wait(INTERVAL_SECONDS)


def start() -> None:
    global _started
    if _started:
        return
    _started = True
    _stop.clear()
    threading.Thread(target=_loop, name="ops-reminders", daemon=True).start()


def stop() -> None:
    _stop.set()
