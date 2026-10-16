"""The storage prefix of the firm being acted for (plan 25).

Files are stored under ``<prefix>/...``. Each firm has its own prefix (its short name), so two firms that hold
identical bytes hold separate objects and one firm's clean-up can never remove a file the other still uses.
The first firm keeps the prefix it always had (``harbour``), so nothing already stored moves.
"""
from __future__ import annotations

import threading

from app.config import settings
from app.db.firm_context import get_firm

_cache: dict[str, str] = {}
_lock = threading.Lock()


def current_tenant() -> str:
    firm = get_firm()
    if not firm:
        return settings.tenant_id  # outside a firm (a script with no firm named): the deployment's prefix
    hit = _cache.get(firm)
    if hit:
        return hit
    from app.db.connection import connect

    with connect("system") as conn:
        row = conn.execute("SELECT slug FROM firms WHERE firm_id = %s", (firm,)).fetchone()
    slug = row["slug"] if row else settings.tenant_id
    with _lock:
        _cache[firm] = slug
    return slug
