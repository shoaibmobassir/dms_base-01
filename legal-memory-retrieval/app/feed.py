"""Following, and what is new or waiting for a person (plan 21, S14).

A person follows a matter or a document. Their feed is then read from what already happened (document
history, matter events, filed email), never copied into a per-person inbox: so it always respects access as it
stands now, and following costs nothing when nobody is looking.

Beside the news sits **waiting on you**: the things only this person can move (a check-out overdue, a screen
or a disposal waiting for a second person, an access request, email that could not be filed).
"""
from __future__ import annotations

from typing import Any

from app import access
from app.api.acl import ACL_CLAUSE, doc_acl, doc_read

FOLLOW_TYPES = ("matter", "document")
DOCUMENT_ACTIONS = {
    "version.upload": "added a new version of", "checkin": "checked in", "checkout": "checked out", "checkout.cancel": "cancelled the check-out of",
    "checkout.release": "released the check-out of", "version.official": "marked a version official on", "record.declare": "declared a record:",
    "record.undeclare": "undeclared the record", "archive": "archived", "restore": "restored", "privacy.change": "changed who can see",
}
MATTER_TOPICS = {
    "matter.closed": "closed the matter", "matter.reopened": "reopened the matter", "matter.opened": "opened the matter",
    "matter.archived": "archived the matter", "matter.unarchived": "brought the matter back from the archive", "matter.team": "changed the team of",
    "matter.timeline": "added to the timeline of", "matter.updated": "changed the details of",
}


class FeedError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _me(member_id: str | None) -> str:
    if not member_id:
        raise FeedError(400, "Sign in first")
    return member_id


def _rows(conn, sql: str, params: dict) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


# ── following ────────────────────────────────────────────────────────────────

def _readable(conn, member_id: str, object_type: str, object_id: str) -> bool:
    if object_type == "matter":
        return access.matter_level(conn, member_id, object_id, frozen_ok=True) != "none"
    return access.document_access(conn, member_id, object_id)["level"] != "none"


def follow(conn, member_id: str | None, object_type: str, object_id: str, on: bool = True) -> dict:
    me = _me(member_id)
    if object_type not in FOLLOW_TYPES:
        raise FeedError(422, f"type must be one of {', '.join(FOLLOW_TYPES)}")
    if on:
        if not _readable(conn, me, object_type, object_id):
            raise FeedError(404, "Not found or access denied")
        conn.execute("INSERT INTO member_follows (member_id, object_type, object_id) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (me, object_type, object_id))
    else:
        conn.execute("DELETE FROM member_follows WHERE member_id = %s AND object_type = %s AND object_id = %s", (me, object_type, object_id))
    conn.commit()
    return {"object_type": object_type, "object_id": object_id, "following": on}


def is_following(conn, member_id: str | None, object_type: str, object_id: str) -> bool:
    if not member_id:
        return False
    return conn.execute("SELECT 1 FROM member_follows WHERE member_id = %s AND object_type = %s AND object_id = %s",
                        (member_id, object_type, object_id)).fetchone() is not None


def following(conn, member_id: str | None) -> dict[str, list[dict]]:
    """What the person follows and can still open."""
    me = _me(member_id)
    params = {"member_id": me}
    matters = _rows(conn, f"""
        SELECT m.matter_id, m.matter_number, m.title, m.client_name, m.status, f.created_at AS since
        FROM member_follows f JOIN matters m ON m.matter_id = f.object_id LEFT JOIN permissions p ON p.matter_id = m.matter_id
        WHERE f.member_id = %(member_id)s AND f.object_type = 'matter' AND {ACL_CLAUSE} ORDER BY f.created_at DESC""", params)
    documents = _rows(conn, f"""
        SELECT d.document_id, d.doc_number, d.title, d.matter_id, m.title AS matter_title, f.created_at AS since
        FROM member_follows f JOIN documents d ON d.document_id = f.object_id LEFT JOIN permissions p ON p.matter_id = d.matter_id
        LEFT JOIN matters m ON m.matter_id = d.matter_id
        WHERE f.member_id = %(member_id)s AND f.object_type = 'document' AND d.archived_at IS NULL AND {doc_read('d')} ORDER BY f.created_at DESC""", params)
    return {"matters": matters, "documents": documents}


# ── the news ─────────────────────────────────────────────────────────────────

def news(conn, member_id: str | None, limit: int = 60) -> list[dict]:
    """What others did on what the person follows (a matter's news includes its documents and email), newest
    first. Only what the person may read today; never their own actions."""
    me = _me(member_id)
    params = {"member_id": me, "limit": max(1, min(int(limit), 200)), "doc_actions": list(DOCUMENT_ACTIONS), "topics": list(MATTER_TOPICS)}
    followed_doc = "EXISTS (SELECT 1 FROM member_follows f WHERE f.member_id = %(member_id)s AND ((f.object_type = 'document' AND f.object_id = d.document_id) " \
                   "OR (f.object_type = 'matter' AND f.object_id = d.matter_id)) AND f.created_at <= {at})"
    readable_doc = f"d.archived_at IS NULL AND {ACL_CLAUSE} AND {doc_acl('d')}"
    rows = _rows(conn, f"""
        SELECT * FROM (
            SELECT e.occurred_at AS at, 'document' AS kind, e.action AS what, e.member_id AS actor, d.document_id, d.doc_number, d.title, d.matter_id
            FROM document_events e JOIN documents d USING (document_id) LEFT JOIN permissions p ON p.matter_id = d.matter_id
            WHERE e.action = ANY(%(doc_actions)s) AND e.member_id IS DISTINCT FROM %(member_id)s AND e.occurred_at > now() - interval '60 days'
              AND {followed_doc.format(at='e.occurred_at')} AND {readable_doc}
          UNION ALL
            SELECT d.ingested_at, 'document', CASE WHEN em.document_id IS NULL THEN 'new' ELSE 'email' END, coalesce(em.filed_by, d.author_id), d.document_id, d.doc_number, d.title, d.matter_id
            FROM documents d LEFT JOIN permissions p ON p.matter_id = d.matter_id LEFT JOIN emails em ON em.document_id = d.document_id
            WHERE d.ingested_at > now() - interval '60 days' AND coalesce(em.filed_by, d.author_id) IS DISTINCT FROM %(member_id)s
              AND EXISTS (SELECT 1 FROM member_follows f WHERE f.member_id = %(member_id)s AND f.object_type = 'matter' AND f.object_id = d.matter_id
                          AND f.created_at <= d.ingested_at)
              AND {readable_doc}
          UNION ALL
            SELECT ev.occurred_at, 'matter', ev.topic, ev.actor, NULL, NULL, m.title, m.matter_id
            FROM domain_events ev JOIN matters m ON m.matter_id = ev.matter_id LEFT JOIN permissions p ON p.matter_id = m.matter_id
            WHERE ev.topic = ANY(%(topics)s) AND ev.actor IS DISTINCT FROM %(member_id)s AND ev.occurred_at > now() - interval '60 days'
              AND EXISTS (SELECT 1 FROM member_follows f WHERE f.member_id = %(member_id)s AND f.object_type = 'matter' AND f.object_id = m.matter_id
                          AND f.created_at <= ev.occurred_at)
              AND {ACL_CLAUSE}
        ) x ORDER BY at DESC NULLS LAST LIMIT %(limit)s""", params)
    people = {r["member_id"]: r["name"] for r in _rows(conn, "SELECT member_id, name FROM members WHERE member_id = ANY(%(ids)s)",
                                                       {"ids": [r["actor"] for r in rows if r["actor"]]})}
    matters = {r["matter_id"]: r for r in _rows(conn, "SELECT matter_id, matter_number, title FROM matters WHERE matter_id = ANY(%(ids)s)",
                                                {"ids": [r["matter_id"] for r in rows if r["matter_id"]]})}
    seen = conn.execute("SELECT seen_at FROM member_feed_state WHERE member_id = %s", (me,)).fetchone()
    seen_at = seen["seen_at"] if seen else None
    out = []
    for r in rows:
        who = people.get(r["actor"]) or "Someone"
        matter = matters.get(r["matter_id"]) or {}
        if r["kind"] == "matter":
            text = f"{who} {MATTER_TOPICS[r['what']]}{'' if r['what'] in ('matter.closed', 'matter.reopened', 'matter.opened', 'matter.archived', 'matter.unarchived') else ' ' + r['title']}"
            link = f"/matters/{r['matter_id']}"
        else:
            verb = {"new": "added", "email": "filed the email"}.get(r["what"]) or DOCUMENT_ACTIONS[r["what"]]
            text = f"{who} {verb} {r['title']}"
            link = f"/documents/{r['document_id']}"
        out.append({"at": r["at"], "kind": r["kind"], "what": r["what"], "text": text, "link": link, "actor_name": who,
                    "matter_id": r["matter_id"], "matter_number": matter.get("matter_number"), "matter_title": matter.get("title"),
                    "document_id": r["document_id"], "doc_number": r["doc_number"],
                    "is_new": seen_at is None or (r["at"] is not None and r["at"] > seen_at)})
    return out


def mark_seen(conn, member_id: str | None) -> dict:
    me = _me(member_id)
    conn.execute("INSERT INTO member_feed_state (member_id, seen_at) VALUES (%s, now()) ON CONFLICT (member_id) DO UPDATE SET seen_at = now()", (me,))
    conn.commit()
    return {"seen": True}


# ── waiting on you ───────────────────────────────────────────────────────────

def waiting(conn, member_id: str | None) -> list[dict]:
    """The things this person, and often only this person, can move. Each is a count and where to go."""
    me = _me(member_id)
    out: list[dict[str, Any]] = []

    def add(kind: str, n: int, one: str, many: str, link: str) -> None:
        if n:
            out.append({"kind": kind, "count": n, "text": one if n == 1 else many.format(n=n), "link": link})

    def count(sql: str, params: tuple = ()) -> int:
        return conn.execute(sql, params).fetchone()["n"]

    add("checkout_overdue", count("SELECT count(*) AS n FROM document_checkouts WHERE member_id = %s AND due_at < now()", (me,)),
        "A document you checked out is overdue: check it in or cancel the check-out", "{n} documents you checked out are overdue", "/documents?checked_out=mine")
    add("filing_inbox", count("SELECT count(*) AS n FROM mail_inbox WHERE status = 'pending' AND sender_member_id = %s", (me,)),
        "An email you sent could not be filed", "{n} emails you sent could not be filed", "/documents")
    perms = access.member_permissions(conn, me)
    has = lambda p: access.ALL in perms or p in perms  # noqa: E731
    if has("walls.manage") or has("roles.manage"):
        from app.access import walls

        add("screen_removal", sum(1 for r in walls.removals(conn, me) if r["can_decide"]),
            "A request to lift a screen is waiting for you as the second person", "{n} requests to lift a screen are waiting for a second person", "/admin?tab=walls")
    if has("records.manage"):
        add("disposal", count("SELECT count(*) AS n FROM dispositions WHERE status = 'proposed' AND proposed_by <> %s", (me,)),
            "A disposal is waiting for your approval", "{n} disposals are waiting for approval", "/admin?tab=records")
    if has("access_requests.decide"):
        add("access_request", count("SELECT count(*) AS n FROM access_requests WHERE status = 'pending'"),
            "An access request is waiting for a decision", "{n} access requests are waiting for a decision", "/admin?tab=requests")
    if has("conflicts.decide"):
        add("conflict", count("SELECT count(*) AS n FROM conflict_checks WHERE decision IS NULL"),
            "A conflict check is waiting for a decision", "{n} conflict checks are waiting for a decision", "/clients")
    return out


def summary(conn, member_id: str | None) -> dict:
    """For the mark beside the bell: how much is new and how much is waiting."""
    items = news(conn, member_id, 100)
    queue = waiting(conn, member_id)
    return {"new": sum(1 for i in items if i["is_new"]), "waiting": sum(w["count"] for w in queue)}
