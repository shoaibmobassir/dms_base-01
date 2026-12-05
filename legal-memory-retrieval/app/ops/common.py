"""Shared rules for MatterOps: who may see and change billing, rate resolution, small validators."""
from __future__ import annotations

import math
from datetime import date
from typing import Any

from app import access
from app.firm import FirmError, one, settings as firm_settings

LEVELS = {"none": 0, "read": 1, "edit": 2, "manage": 3}


def as_date(value: Any, field: str) -> date:
    try:
        return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise FirmError(422, f"{field}: use a date like 2026-12-02") from exc


def money(value: Any, field: str, *, allow_none: bool = False) -> int | None:
    """Minor units (paise/cents) as a non-negative integer."""
    if value is None and allow_none:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise FirmError(422, f"{field}: give an amount in minor units (paise/cents) as a whole number")
    return value


def currency(value: Any) -> str:
    text = str(value or "").strip().upper()
    if len(text) != 3 or not text.isalpha():
        raise FirmError(422, "currency: use a three-letter code such as INR or USD")
    return text


def level(conn, member_id: str | None, matter_id: str, *, frozen_ok: bool = True) -> str:
    return access.matter_level(conn, member_id, matter_id, frozen_ok=frozen_ok)


def firm_view(conn, member_id: str | None) -> bool:
    return access.has_permission(conn, member_id, "ops.firm_view")


def screened(conn, member_id: str | None, matter_id: str) -> bool:
    return bool(one(conn, "SELECT 1 AS ok FROM matter_screens WHERE member_id = %s AND matter_id = %s",
                    (member_id, matter_id)))


def sees_billing(conn, member_id: str | None, matter_id: str) -> bool:
    """Matter economics, invoices and everyone's time on a matter: finance, or whoever manages the matter."""
    return not screened(conn, member_id, matter_id) and (firm_view(conn, member_id) or level(conn, member_id, matter_id) == "manage")


def require_billing(conn, member_id: str | None, matter_id: str) -> None:
    """Change billing terms or draft invoices: billing.manage plus either the whole-firm view or managing this matter."""
    if not access.has_permission(conn, member_id, "billing.manage"):
        raise FirmError(403, "Your role cannot set billing terms or draft invoices")
    if not sees_billing(conn, member_id, matter_id):
        raise FirmError(403, "Only the people who manage this matter, or finance, can change its billing")


def require_matter(conn, matter_id: str) -> dict:
    row = one(conn, """SELECT matter_id, matter_code, matter_number, title, client_id, client_name, status, practice_area,
                              opposing_party, office, opened_date
                       FROM matters WHERE matter_id = %s""", (matter_id,))
    if row is None:
        raise FirmError(404, "Matter not found or access denied")
    return row


def billing_terms(conn, matter_id: str) -> dict:
    """The matter's billing arrangement, or the firm defaults when none was set."""
    row = one(conn, "SELECT * FROM matter_billing WHERE matter_id = %s", (matter_id,))
    if row:
        return row
    return {"matter_id": matter_id, "arrangement": "hourly", "currency": firm_settings.get(conn, "ops.currency"),
            "fixed_fee_minor": None, "retainer_minor": None, "cap_minor": None, "success_fee_minor": None,
            "success_terms": "", "estimated_value_minor": None, "tax_bps": firm_settings.get(conn, "ops.tax_bps"),
            "payment_terms_days": firm_settings.get(conn, "ops.payment_terms_days"), "frequency": "monthly",
            "instructions": "", "engagement_status": "none", "engagement_document_id": None, "billing_active": True,
            "row_version": 0, "is_default": True}


def resolve_rate(conn, member_id: str, matter_id: str | None, cur: str) -> tuple[int, int]:
    """(hourly, cost) in minor units: matter+person > matter+seniority > firm+person > firm+seniority > 0."""
    seniority = (one(conn, "SELECT role FROM members WHERE member_id = %s", (member_id,)) or {}).get("role") or ""
    row = one(conn, """SELECT hourly_minor, cost_hourly_minor FROM billing_rates
                       WHERE currency = %(cur)s
                         AND (matter_id = %(matter)s OR matter_id IS NULL)
                         AND (member_id = %(member)s OR (member_id IS NULL AND lower(seniority) = lower(%(sen)s)))
                       ORDER BY (matter_id IS NOT NULL) DESC, (member_id IS NOT NULL) DESC
                       LIMIT 1""", {"cur": cur, "matter": matter_id, "member": member_id, "sen": seniority})
    return (row["hourly_minor"], row["cost_hourly_minor"]) if row else (0, 0)


def round_minutes(conn, minutes: int) -> int:
    step = int(firm_settings.get(conn, "ops.time_increment_minutes") or 1)
    return int(math.ceil(minutes / step) * step) if minutes > 0 else 0


def fee_for(minutes: int, rate_minor: int) -> int:
    """Fee for ``minutes`` at an hourly rate, rounded half up to the minor unit."""
    return (minutes * rate_minor + 30) // 60


def member_name(conn, member_id: str | None) -> str:
    return (one(conn, "SELECT name FROM members WHERE member_id = %s", (member_id,)) or {}).get("name", "") if member_id else ""


def notify(conn, member_id: str, kind: str, title: str, body: str = "", link: str = "",
           entity_type: str | None = None, entity_id: str | None = None) -> None:
    from app.firm import new_id

    conn.execute("""INSERT INTO ops_notifications (notification_id, member_id, kind, title, body, link, entity_type, entity_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                 (new_id("NTF"), member_id, kind, title[:300], body[:2000], link[:500], entity_type, entity_id))


def matter_leads(conn, matter_id: str) -> list[str]:
    return [r["member_id"] for r in conn.execute(
        "SELECT member_id FROM matter_members WHERE matter_id = %s AND lower(role_on_matter) = 'lead' AND ended_at IS NULL",
        (matter_id,)).fetchall()]


def finance_people(conn) -> list[str]:
    """Who does finance work: people in the Finance role first, then others whose role allows it (administrators)."""
    return [r["member_id"] for r in conn.execute(
        """SELECT mr.member_id, bool_or(mr.role_key = 'finance') AS fin FROM member_roles mr
           JOIN role_permissions rp ON rp.firm_id = mr.firm_id AND rp.role_key = mr.role_key
           JOIN members m ON m.member_id = mr.member_id
           WHERE rp.permission = 'finance.manage' AND m.active AND NOT coalesce(m.is_service, false)
             AND mr.firm_id = current_firm_id()
           GROUP BY mr.member_id ORDER BY fin DESC, mr.member_id""").fetchall()]
