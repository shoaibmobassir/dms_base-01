"""Which firm the running code is acting for (plan 25 S2).

A request learns its firm when it signs in (``resolve_member``); work started on its behalf, in a thread or on a
background loop, carries it along; a background job that touches many firms names each one in turn. The database
connection reads it on every checkout and hands it to Postgres as ``app.firm_id``, which is what row-level
security filters on. Nothing here decides who may see what; it only says which firm is asking.
"""
from __future__ import annotations

import contextvars
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

_current: contextvars.ContextVar[str | None] = contextvars.ContextVar("precentis_firm", default=None)


def get_firm() -> str | None:
    return _current.get()


def set_firm(firm_id: str | None) -> contextvars.Token:
    return _current.set(firm_id)


@contextmanager
def use_firm(firm_id: str | None) -> Iterator[None]:
    """Act for ``firm_id`` inside the block, then go back to whatever was set before."""
    token = _current.set(firm_id)
    try:
        yield
    finally:
        _current.reset(token)


class ContextThreadPoolExecutor(ThreadPoolExecutor):
    """A thread pool whose tasks run in the context of whoever submitted them, so they act for the same firm.
    The standard pool starts each task with an empty context, which would drop the firm."""

    def submit(self, fn, /, *args, **kwargs):
        ctx = contextvars.copy_context()
        return super().submit(ctx.run, fn, *args, **kwargs)


def active_firms() -> list[str]:
    """Every firm a background job should do its rounds for. Read with the owner login, since a request's
    login sees only its own firm."""
    from app.db.connection import connect

    with connect("system") as conn:
        return [r["firm_id"] for r in conn.execute("SELECT firm_id FROM firms WHERE status = 'active' ORDER BY firm_id")]


def for_each_firm(job, *args, **kwargs) -> dict[str, object]:
    """Run ``job`` once per active firm, acting for that firm, so its connections see that firm's rows only.
    One firm's failure is logged and does not stop the others."""
    import logging

    out: dict[str, object] = {}
    for firm_id in active_firms():
        with use_firm(firm_id):
            try:
                out[firm_id] = job(*args, **kwargs)
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception("%s failed for %s", getattr(job, "__name__", job), firm_id)
    return out


def firm_scope(alias: str = "") -> str:
    """SQL that keeps a query to the firm the connection acts for (``app.firm_id``), in addition to row-level security.

    Defence in depth (plan 29 W1): a login that row-level security does not bind (the owner, in development) would
    otherwise read every firm's rows. With no firm set (migrations, jobs that span firms) it filters nothing.
    """
    col = f"{alias}.firm_id" if alias else "firm_id"
    return f"{col} = coalesce(nullif(current_setting('app.firm_id', true), ''), {col})"
