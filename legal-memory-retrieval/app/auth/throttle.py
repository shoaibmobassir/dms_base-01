"""Slowing down guessing (plan 25 S4/S6): a limit on attempts per key (an address, an email) per window.

Counted in Redis when REDIS_URL reaches one, so every server shares the count; otherwise in this process.
"""
from __future__ import annotations

import threading
import time
from collections import deque

from app.config import settings

_local: dict[str, deque] = {}
_lock = threading.Lock()
_redis = None
_redis_checked = False


def _client():
    global _redis, _redis_checked
    if _redis_checked:
        return _redis
    _redis_checked = True
    url = getattr(settings, "redis_url", "") or ""
    if not url:
        return None
    try:
        import redis

        client = redis.Redis.from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5)
        client.ping()
        _redis = client
    except Exception:  # noqa: BLE001 - no Redis: count in this process
        _redis = None
    return _redis


def hit(key: str, *, limit: int, window_seconds: int) -> bool:
    """Record one attempt; True while still within ``limit`` attempts in the last ``window_seconds``."""
    r = _client()
    if r is not None:
        try:
            name = f"throttle:{key}"
            n = r.incr(name)
            if n == 1:
                r.expire(name, window_seconds)
            return int(n) <= limit
        except Exception:  # noqa: BLE001 - Redis went away: fall back to counting here
            pass
    now = time.monotonic()
    with _lock:
        q = _local.setdefault(key, deque())
        while q and now - q[0] > window_seconds:
            q.popleft()
        q.append(now)
        return len(q) <= limit


def clear(key: str) -> None:
    r = _client()
    if r is not None:
        try:
            r.delete(f"throttle:{key}")
        except Exception:  # noqa: BLE001
            pass
    with _lock:
        _local.pop(key, None)
