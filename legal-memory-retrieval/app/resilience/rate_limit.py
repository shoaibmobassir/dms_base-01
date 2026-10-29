"""Per-identity rate limiter for the expensive LLM endpoints.

Counted in Redis when it is reachable (``app.auth.throttle``), so every worker and server shares the count; otherwise
a sliding window in this process (one worker, development).
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, status

_lock = threading.Lock()
_windows: dict[str, deque[float]] = defaultdict(deque)


def check_rate_limit(key: str, *, limit: int, window_seconds: float) -> None:
    """Raise 429 if ``key`` has exceeded ``limit`` events in the sliding window."""
    if limit <= 0:
        return
    from app.auth import throttle

    if throttle._client() is not None:
        if not throttle.hit(f"rl:{key}", limit=limit, window_seconds=int(window_seconds)):
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=f"Rate limit exceeded ({limit} per {int(window_seconds)}s)",
                                headers={"Retry-After": str(int(window_seconds))})
        return
    now = time.monotonic()
    cutoff = now - window_seconds
    with _lock:
        q = _windows[key]
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded ({limit} per {int(window_seconds)}s)",
                headers={"Retry-After": str(max(1, int(window_seconds - (now - q[0]))))},
            )
        q.append(now)


def reset_for_tests() -> None:
    with _lock:
        _windows.clear()
    from app.auth import throttle

    r = throttle._client()
    if r is not None:
        try:
            for k in r.scan_iter("throttle:rl:*"):
                r.delete(k)
        except Exception:  # noqa: BLE001
            pass
