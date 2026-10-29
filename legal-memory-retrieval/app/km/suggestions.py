"""Starter questions drawn from the caller's own open matters.

Shown on Ask the Firm and in the Assistant. They live here, with the knowledge desk, so
Ask the Firm keeps them in a build where the Assistant is switched off (plan 21).
"""
from __future__ import annotations

import re

from app.api.acl import ACL_CLAUSE

_DISPUTE = re.compile(r"litigation|arbitration|dispute|investigation|white collar|enforcement|v\.|defen[cs]e of|claim", re.I)
_DEAL = re.compile(r"acquisition|merger|financing|credit|loan|offering|ipo|notes|lease|joint venture|fund|securiti|purchase|sale", re.I)


def _short(title: str) -> str:
    """The matter as people say it: before "in connection with", a dash or a bracket, at most about 70 characters."""
    t = re.split(r"\s+in connection with\s+|\s+[—–]\s+|\s+\(|,\s+Case No", title, maxsplit=1, flags=re.I)[0].strip(" ,.;:")
    if len(t) < 25:  # "Acme Technologies — Series B Financing": the part after the dash is the matter
        t = title
    return t if len(t) <= 70 else t[:70].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def starter_questions(conn, member_id: str | None, limit: int = 4) -> list[str]:
    rows = conn.execute(
        f"""
        SELECT m.matter_code, m.title, m.court, m.practice_area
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
        # The question fits the work: arguments for a dispute, open points for a deal, the advice for the rest.
        kind = f"{r['title']} {r.get('practice_area') or ''}"
        name = _short(r["title"])
        if r["court"] or _DISPUTE.search(kind):
            out.append(f"Summarise the arguments filed so far in {name}.")
        elif _DEAL.search(kind):
            out.append(f"What is still open before closing on {name}?")
        else:
            out.append(f"What have we advised on {name}, and when?")
        if r["court"]:
            out.append(f"What relief has been sought before the {r['court']} in {r['matter_code']}?")
    return out[:limit]
