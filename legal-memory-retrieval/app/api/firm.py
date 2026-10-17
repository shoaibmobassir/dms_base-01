"""Firm identity, read from the single-row ``firm_profile`` table."""
from __future__ import annotations

from psycopg.rows import dict_row

from app.config import settings
from app.storage.tenant import current_tenant


def firm_profile(conn) -> dict:
    """Return the firm profile of the firm being acted for, or a neutral placeholder (before seeding, or on a
    sign-in page that does not know the firm yet)."""
    with conn.cursor(row_factory=dict_row) as cur:
        try:
            # Filtered by firm as well as by row-level security: the owner login (development) sees every profile.
            cur.execute("SELECT name, descriptor, office, tenant_id FROM firm_profile"
                        " WHERE firm_id = coalesce(current_firm_id(), firm_id) ORDER BY firm_id LIMIT 1")
            row = cur.fetchone()
        except Exception:
            # Table missing (migrations not applied yet): don't fail the caller.
            conn.rollback()
            row = None
    return row or {
        "name": "Precentis",
        "descriptor": None,
        "office": None,
        "tenant_id": current_tenant(),
    }
