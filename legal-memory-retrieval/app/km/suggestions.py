"""Starter questions drawn from the caller's own open matters.

Shown on Ask the Firm and in the Assistant. They live here, with the knowledge desk, so
Ask the Firm keeps them in a build where the Assistant is switched off (plan 21).
"""
from __future__ import annotations

from app.api.acl import ACL_CLAUSE


def starter_questions(conn, member_id: str | None, limit: int = 4) -> list[str]:
    rows = conn.execute(
        f"""
        SELECT m.matter_code, m.title, m.court
        FROM matters m
        LEFT JOIN permissions p ON p.matter_id = m.matter_id
        WHERE m.status = 'Open' AND {ACL_CLAUSE}
        ORDER BY m.opened_date DESC NULLS LAST, m.matter_id DESC
        LIMIT 3
        """,
        {"member_id": member_id},
    ).fetchall()
    out: list[str] = []
    for r in rows:
        out.append(f"Summarise the arguments filed so far in {r['title']}.")
        if r["court"]:
            out.append(f"What relief has been sought before the {r['court']} in {r['matter_code']}?")
    return out[:limit]
