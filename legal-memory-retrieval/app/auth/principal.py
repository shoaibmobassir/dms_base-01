"""How the current request proved who it is, when that matters to the record (plan 25 S3).

Set by ``resolve_member``; read by the audit trail, so an action taken with a key says which key, and so on
behalf of whom. The firm lives in ``app.db.firm_context``; this is only the means of sign-in.
"""
from __future__ import annotations

import contextvars

_key_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("precentis_key", default=None)


def set_key(key_id: str | None) -> None:
    _key_id.set(key_id)


def current_key() -> str | None:
    return _key_id.get()
