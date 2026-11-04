"""Web snapshots the Assistant read (plan 38, phase 4): what a web citation opens.

A snapshot is the page as the Assistant saw it, with its live address beside it. It is shown to the person whose
turn read it and to people who can open the matter it was read for.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.acl import ACL_CLAUSE
from app.auth.deps import resolve_member
from app.db.connection import connect

router = APIRouter(tags=["web"])


@router.get("/health")
def web_health() -> dict:
    return {"status": "ok", "service": "web"}


@router.get("/snapshots/{snapshot_id}")
def get_snapshot(snapshot_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    from app.research.web import snapshots

    with connect() as conn:
        row = conn.execute("SELECT * FROM web_snapshots WHERE snapshot_id = %s", (snapshot_id.upper(),)).fetchone()
        allowed = row is not None and (row["fetched_by_member"] == member_id or (row["matter_id"] and conn.execute(
            f"""SELECT 1 FROM matters m LEFT JOIN permissions p ON p.matter_id = m.matter_id
                WHERE m.matter_id = %(mid)s AND {ACL_CLAUSE}""",
            {"mid": row["matter_id"], "member_id": member_id}).fetchone()))
        if not allowed:
            raise HTTPException(status_code=404, detail="Snapshot not found")
        text = snapshots.text_of(row)
    return {"snapshot_id": row["snapshot_id"], "url": row["url"], "final_url": row["final_url"],
            "title": row["title"], "publisher": row["publisher"], "fetched_at": row["fetched_at"],
            "official": row["official"], "content_sha256": row["content_sha256"], "text": text,
            "label": "Official publisher" if row["official"] else "Web source — not a verified authority"}
