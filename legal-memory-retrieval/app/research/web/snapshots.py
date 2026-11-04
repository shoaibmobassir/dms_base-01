"""Every web page the Assistant reads is saved as it was read (plan 38, phase 4): citations to it are checked
against this text, and the lawyer can open exactly what the Assistant saw, with the live address beside it."""
from __future__ import annotations

import hashlib
import uuid

from app.research.web.provider import WebPage, publisher

MAX_CHARS = 400_000
REUSE_HOURS = 24


def recent(conn, url: str) -> dict | None:
    """A snapshot of this page from the last day (the page is not fetched again)."""
    row = conn.execute(
        """SELECT * FROM web_snapshots WHERE (final_url = %s OR url = %s)
             AND fetched_at > now() - make_interval(hours => %s) ORDER BY fetched_at DESC LIMIT 1""",
        (url, url, REUSE_HOURS)).fetchone()
    return dict(row) if row else None


def save(conn, page: WebPage, *, member_id: str | None, matter_id: str | None, provider: str, official: bool) -> dict:
    from app.storage.blobs import store_file

    text = page.text[:MAX_CHARS]
    data = text.encode("utf-8")
    sha = hashlib.sha256(data).hexdigest()
    stored = store_file(f"web-{sha[:16]}.md", data, "text/markdown")
    row = {"snapshot_id": f"WEB-{uuid.uuid4().hex[:12].upper()}", "url": page.url, "final_url": page.final_url,
           "title": (page.title or publisher(page.final_url))[:300], "publisher": publisher(page.final_url),
           "content_sha256": sha, "storage_uri": stored.storage_uri, "official": official,
           "fetched_by_member": member_id, "matter_id": matter_id, "provider": provider}
    conn.execute(
        """INSERT INTO web_snapshots (snapshot_id, url, final_url, title, publisher, content_sha256, storage_uri,
                                      official, fetched_by_member, matter_id, provider)
           VALUES (%(snapshot_id)s, %(url)s, %(final_url)s, %(title)s, %(publisher)s, %(content_sha256)s,
                   %(storage_uri)s, %(official)s, %(fetched_by_member)s, %(matter_id)s, %(provider)s)""", row)
    conn.commit()
    return {**row, "text": text}


def text_of(snapshot: dict) -> str:
    from app.storage.object_store import get_object_store

    return get_object_store().get(snapshot["storage_uri"]).decode("utf-8")
