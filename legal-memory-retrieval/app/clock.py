"""The firm's clock.

A day at a law firm is the firm's day, not the server's: a deadline that falls "today" and a search for
"today's" activity mean the date on the wall in the firm's own time zone. Every database session runs in that
zone (see ``app.db.connection``), so ``current_date`` and a timestamp cast to a date are the firm's day; code
that needs today's date in Python asks here, so both clocks agree whatever zone the server itself is set to.

Moments in time are still stored and compared as moments (``timestamptz``); only the reading of them as days
and wall-clock times follows the firm's zone.
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.config import settings


def zone() -> ZoneInfo:
    try:
        return ZoneInfo(settings.firm_time_zone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise RuntimeError(f"FIRM_TIME_ZONE {settings.firm_time_zone!r} is not a known time zone (use a name such as Asia/Kolkata)") from exc


def now() -> datetime:
    """This moment, read on the firm's clock."""
    return datetime.now(zone())


def today() -> date:
    """Today's date at the firm."""
    return now().date()
