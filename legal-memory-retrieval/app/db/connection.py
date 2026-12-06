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
from app.db.firm_context import get_firm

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


# One pool per login. Where the app and auth logins are not configured they are the main login, and the
# three scopes share a pool.
_pools: dict[str, ConnectionPool] = {}
_lock = threading.Lock()
SCOPES = ("firm", "auth", "system")


def _url_for(scope: str) -> str:
    if scope == "firm":
        return settings.app_database_url or settings.database_url
    if scope == "auth":
        return settings.auth_database_url or settings.database_url
    return settings.database_url


def _act_for(conn, firm_id: str) -> None:
    """Name the firm for this session and commit at once. set_config is transactional: left uncommitted, a
    later rollback by the caller would restore whatever firm the pooled connection last acted for."""
    conn.execute("SELECT set_config('app.firm_id', %s, false)", (firm_id,))
    conn.commit()


def _forget_firm(conn) -> None:
    """On return to the pool: act for nobody, so a connection never carries a firm to its next user."""
    conn.execute("SELECT set_config('app.firm_id', '', false)")
    conn.commit()


# The sign-in and owner logins do a few short lookups each; only the request login needs the full pool. Every
# login opened here holds Postgres connections, so they are sized to what they do.
_SMALL_POOL = (1, 4)


def session_options(url: str) -> str:
    """The URL's own server options (a role set there, say) plus the firm's time zone.

    A separate ``options`` argument replaces the URL's, so a login given as owner + ``-c role=precentis_app``
    silently ran as the owner here and bypassed row security, while the async pool honoured the role.
    """
    from psycopg.conninfo import conninfo_to_dict

    own = str(conninfo_to_dict(url).get("options") or "").strip()
    # Each session keeps the firm's time: current_date and timestamps read as dates are the firm's day.
    return f"{own} -c timezone={zone().key}".strip()


def _open(url: str, *, small: bool = False) -> ConnectionPool:
    pool = ConnectionPool(
        conninfo=url,
        min_size=_SMALL_POOL[0] if small else settings.db_pool_min_size,
        max_size=_SMALL_POOL[1] if small else settings.db_pool_max_size,
        max_idle=settings.db_pool_max_idle,
        kwargs={"row_factory": dict_row, "options": session_options(url)},
        configure=_configure,
        reset=_forget_firm,
        open=False,
        name=f"firmos-sync-{len(_pools)}",
    )
    pool.open(wait=True)
    return pool


def init_sync_pool() -> None:
    """Open the sync pools. Idempotent; safe to call from app startup."""
    with _lock:
        opened = False
        firm_url = _url_for("firm")
        for scope in SCOPES:
            url = _url_for(scope)
            if url not in _pools:
                _pools[url] = _open(url, small=url != firm_url)
                opened = True
        if opened:
            atexit.register(close_sync_pool)
            logger.info("Sync DB pool initialized: min=%d max=%d logins=%d",
                        settings.db_pool_min_size, settings.db_pool_max_size, len(_pools))


def close_sync_pool() -> None:
    with _lock:
        pools = list(_pools.values())
        _pools.clear()
    for pool in pools:
        try:
            pool.close()
        except Exception as exc:
            logger.debug("Sync pool close: %s", exc)
    if pools:
        logger.info("Sync DB pool closed")


def _pool_for(scope: str) -> ConnectionPool:
    url = _url_for(scope)
    if url not in _pools:
        init_sync_pool()
    return _pools[url]


@contextmanager
def connect(scope: str = "firm", *, fallback_firm: str | None = None):
    """A connection acting for the current firm.

    scope "firm" (default) is the request path: the app login, filtered to the firm in ``firm_context``.
    scope "auth" looks up a credential before the firm is known (sessions, keys, sign-in tickets).
    scope "system" is for migrations, scripts and background jobs that span firms; use ``use_firm`` around
    any per-firm work they do.
    """
    with _pool_for(scope).connection() as conn:
        # Always set, even to empty, so a pooled connection never carries a previous firm into this use.
        _act_for(conn, get_firm() or fallback_firm or "")
        yield conn


def system_connect():
    """The owner login for scripts (they import it as ``connect``). A script acts for the firm it was given
    with ``use_firm``, else for DEFAULT_FIRM_ID, so rows it writes always carry a firm."""
    return connect("system", fallback_firm=settings.default_firm_id)
