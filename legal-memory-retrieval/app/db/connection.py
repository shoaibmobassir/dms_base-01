"""Sync DB access via a process-wide connection pool.

Scripts and tests that never call ``init_sync_pool`` still work: the first
``connect()`` opens a small pool lazily. The FastAPI lifespan opens the pool
eagerly so the first request is not charged for pool startup.
"""
from __future__ import annotations

import atexit
import logging
import threading
from contextlib import contextmanager
from datetime import timezone

from psycopg.rows import dict_row
from psycopg.types.datetime import TimestamptzBinaryLoader, TimestamptzLoader
from psycopg_pool import ConnectionPool

from app.clock import zone
from app.config import settings

logger = logging.getLogger(__name__)



class _UtcText(TimestamptzLoader):
    def load(self, data):
        return super().load(data).astimezone(timezone.utc)


class _UtcBinary(TimestamptzBinaryLoader):
    def load(self, data):
        return super().load(data).astimezone(timezone.utc)


def _configure(conn) -> None:
    """Moments leave the database as UTC whatever zone the session counts its days in, so what the API
    sends (and what code compares) does not depend on the firm's zone."""
    conn.adapters.register_loader("timestamptz", _UtcText)
    conn.adapters.register_loader("timestamptz", _UtcBinary)


_pool: ConnectionPool | None = None
_lock = threading.Lock()


def init_sync_pool() -> None:
    """Open the sync pool. Idempotent; safe to call from app startup."""
    global _pool
    with _lock:
        if _pool is not None:
            return
        _pool = ConnectionPool(
            conninfo=settings.database_url,
            min_size=settings.db_pool_min_size,
            max_size=settings.db_pool_max_size,
            max_idle=settings.db_pool_max_idle,
            # Each session keeps the firm's time: current_date and timestamps read as dates are the firm's day.
            kwargs={"row_factory": dict_row, "options": f"-c timezone={zone().key}"},
            configure=_configure,
            open=False,
            name="firmos-sync",
        )
        _pool.open(wait=True)
        atexit.register(close_sync_pool)
        logger.info(
            "Sync DB pool initialized: min=%d max=%d",
            settings.db_pool_min_size,
            settings.db_pool_max_size,
        )


def close_sync_pool() -> None:
    global _pool
    with _lock:
        if _pool is None:
            return
        try:
            _pool.close()
        except Exception as exc:
            logger.debug("Sync pool close: %s", exc)
        _pool = None
        logger.info("Sync DB pool closed")


def _ensure_pool() -> ConnectionPool:
    if _pool is None:
        init_sync_pool()
    assert _pool is not None
    return _pool


@contextmanager
def connect():
    pool = _ensure_pool()
    with pool.connection() as conn:
        yield conn
