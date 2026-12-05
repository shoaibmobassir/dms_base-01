"""Append-only audit stream: who did what, to which record, when, with what outcome.

Rows go to ``audit_events`` (hash-chained, UPDATE/DELETE rejected by triggers — see
migration 20260924f). Prompts are recorded because a firm must be able to answer
"who asked what about this matter"; answers are recorded as metadata (cited
documents, abstention), not text.

``record`` never raises into the caller: a failed audit write is logged at ERROR
with the request id so operations can alert on it. That suits reads, searches and
chat turns. An action that changes a document or who may see it uses ``record_in``
instead (plan 38): the row is written in the caller's transaction, so the change
and its audit row commit together or not at all.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from psycopg.rows import dict_row

from app.db.connection import connect
from app.observability.request_id import current_client_ip, current_request_id

log = logging.getLogger(__name__)

MAX_TEXT = 4000  # cap free text (prompts) stored per event


def _clip(value: Any) -> Any:
    if isinstance(value, str) and len(value) > MAX_TEXT:
        return value[:MAX_TEXT] + "…"
    return value


def _insert(conn, action: str, member_id: str | None, outcome: str, object_type: str | None, object_id: str | None,
            matter_id: str | None, detail: dict[str, Any] | None) -> None:
    payload = {k: _clip(v) for k, v in (detail or {}).items()}
    from app.auth.principal import current_key

    if (key_id := current_key()) and "via_key" not in payload:
        payload["via_key"] = key_id  # done with a key: the record says which, and so on whose behalf
    conn.execute(
        """
        INSERT INTO audit_events
            (member_id, action, outcome, object_type, object_id, matter_id, request_id, ip, detail)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
        """,
        (
            member_id, action, outcome, object_type, object_id, matter_id,
            current_request_id() or None, current_client_ip() or None,
            json.dumps(payload, default=str),
        ),
    )


def record(
    action: str,
    *,
    member_id: str | None,
    outcome: str = "success",
    object_type: str | None = None,
    object_id: str | None = None,
    matter_id: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    from app.db.firm_context import get_firm

    try:
        # An event with no firm yet (a refused key, a request that named nobody) is the system's: the request login
        # could not write it (no firm to match), so the sign-in login does, and it lands under FIRM-SYSTEM.
        with connect("firm" if get_firm() else "auth") as conn:
            _insert(conn, action, member_id, outcome, object_type, object_id, matter_id, detail)
            conn.commit()
    except Exception:  # noqa: BLE001 — never break the request; alert on this log line
        log.error("AUDIT WRITE FAILED action=%s member=%s request_id=%s", action, member_id, current_request_id(), exc_info=True)


def record_in(
    conn,
    action: str,
    *,
    member_id: str | None,
    outcome: str = "success",
    object_type: str | None = None,
    object_id: str | None = None,
    matter_id: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    """Write the audit row in ``conn``'s open transaction; a failure raises, so the change it records rolls back.

    Call it as the last statement before the commit: the chain trigger holds one lock for every firm's audit writes
    until the transaction ends, and the shorter that is, the less other requests wait.
    """
    _insert(conn, action, member_id, outcome, object_type, object_id, matter_id, detail)


def matter_of_document(document_id: str) -> str | None:
    try:
        with connect() as conn:
            row = conn.execute("SELECT matter_id FROM documents WHERE document_id = %s", (document_id,)).fetchone()
        return row["matter_id"] if row else None
    except Exception:  # noqa: BLE001
        return None


def has_permission(member_id: str | None, permission: str) -> bool:
    """Whether the member's roles grant ``permission``. No member means no: the stream never answers an
    anonymous caller, whatever the server's sign-in mode."""
    if not member_id:
        return False
    from app import access

    with connect() as conn:
        perms = access.member_permissions(conn, member_id)
    return access.ALL in perms or permission in perms


def verify_chain(conn=None, firm_id: str | None = None) -> dict[str, Any]:
    """Recompute every hash in SQL (same expression as the insert trigger) and report the first row whose
    hash or link to its predecessor is wrong. Each firm has its own chain; the sequence number is shared by
    all firms, so it is only required to increase. Run as a request, the database shows this firm's rows only;
    ``firm_id`` narrows a cross-firm (system) check to one firm."""
    sql = """
        WITH c AS (
            SELECT seq, hash, prev_hash,
                   lag(hash) OVER (PARTITION BY firm_id ORDER BY seq) AS expected_prev,
                   encode(sha256(convert_to(
                       COALESCE(lag(hash) OVER (PARTITION BY firm_id ORDER BY seq), '') || '|' || seq || '|' ||
                       to_char(occurred_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US') || '|' ||
                       COALESCE(member_id, '') || '|' || action || '|' || outcome || '|' ||
                       COALESCE(object_type, '') || '|' || COALESCE(object_id, '') || '|' ||
                       COALESCE(matter_id, '') || '|' || detail::text, 'UTF8')), 'hex') AS expected_hash
            FROM audit_events
            WHERE %(firm)s::text IS NULL OR firm_id = %(firm)s
        )
        SELECT
            (SELECT count(*) FROM c) AS events,
            (SELECT min(seq) FROM c
              WHERE hash <> expected_hash
                 OR prev_hash IS DISTINCT FROM expected_prev) AS first_broken_seq
    """
    if conn is None:
        with connect() as own:
            return verify_chain(own, firm_id)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, {"firm": firm_id})
        row = cur.fetchone()
    return {"events": row["events"], "intact": row["first_broken_seq"] is None, "first_broken_seq": row["first_broken_seq"]}
