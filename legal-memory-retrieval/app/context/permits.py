"""Why this person may use this document (plan 32, phase 5).

Access is decided in SQL by the compiled ``permissions`` row, narrowed by document privacy (``app.api.acl``). That
is a yes or no. An agent acting for someone needs the reason as well, so that it can tell the person (or its own
log) "you are on the matter team" rather than just "allowed". The reasons are read from the same tables the compile
step reads, after the yes/no has been decided by the one shared predicate: this module never grants anything.

A document the person may not read gets ``None``, exactly as a document that does not exist does. A reason is never
given for something the caller cannot already open, and nothing says that a wall is the cause.
"""
from __future__ import annotations

from app.api.acl import doc_read

REASONS = ("unrestricted", "firm_wide", "matter_team", "named_grant", "team_grant", "document_shared", "author", "library_owner", "project_member")


def may_read(conn, member_id: str | None, document_id: str) -> bool:
    """The one yes/no: the same predicate the document page uses."""
    row = conn.execute(
        f"""SELECT 1 FROM documents d LEFT JOIN permissions p ON p.matter_id = d.matter_id
             WHERE d.document_id = %(id)s AND d.archived_at IS NULL AND {doc_read('d')}""",
        {"id": document_id, "member_id": member_id}).fetchone()
    return row is not None


def explain(conn, member_id: str | None, document_id: str) -> dict | None:
    """``{"document_id", "reasons": [{"code", "text"}]}`` for a document the person may read, else None."""
    if not may_read(conn, member_id, document_id):
        return None
    doc = conn.execute(
        "SELECT document_id, matter_id, home_kind, home_id, author_id, visible_to FROM documents WHERE document_id = %s", (document_id,)).fetchone()
    if doc is None:
        return None
    reasons: list[dict] = []

    def add(code: str, text: str) -> None:
        reasons.append({"code": code, "text": text})

    if member_id is None:
        add("unrestricted", "No person is named (development sign-in), so nothing narrows what is read.")
        return {"document_id": document_id, "reasons": reasons}

    home = doc["home_kind"]
    if home == "matter" and doc["matter_id"]:
        mid = doc["matter_id"]
        mode = (conn.execute("SELECT mode FROM matter_access WHERE matter_id = %s", (mid,)).fetchone() or {}).get("mode") or "open"
        if mode == "open":
            add("firm_wide", "The matter is open to everyone in the firm.")
        else:
            on_team = conn.execute(
                """SELECT role_on_matter FROM matter_members WHERE matter_id = %s AND member_id = %s
                      AND (ended_at IS NULL OR ended_at >= current_date) LIMIT 1""", (mid, member_id)).fetchone()
            if on_team and mode == "team":
                add("matter_team", f"You are on the matter team{' as ' + on_team['role_on_matter'] if on_team['role_on_matter'] else ''}.")
            grant = conn.execute(
                """SELECT level FROM matter_grants WHERE matter_id = %s AND principal_type = 'member' AND principal_id = %s
                      AND (expires_at IS NULL OR expires_at > now()) LIMIT 1""", (mid, member_id)).fetchone()
            if grant:
                add("named_grant", f"You were given {grant['level']} access to the matter by name.")
            via_team = conn.execute(
                """SELECT t.name FROM matter_grants g JOIN team_members tm ON tm.team_id = g.principal_id JOIN teams t ON t.team_id = g.principal_id
                    WHERE g.matter_id = %s AND g.principal_type = 'team' AND tm.member_id = %s
                      AND (g.expires_at IS NULL OR g.expires_at > now()) LIMIT 1""", (mid, member_id)).fetchone()
            if via_team:
                add("team_grant", f"Your team “{via_team['name']}” was given access to the matter.")
    elif home == "library":
        add("library_owner", "It is in your own library.")
    elif home == "project":
        add("project_member", "You belong to the project it is kept in.")
    elif home == "firm":
        add("firm_wide", "It is firm material open to everyone in the firm.")

    if doc["visible_to"] is not None:
        add("document_shared", "The document is private and was shared with you." if doc["author_id"] != member_id else "The document is private and is yours.")
    if doc["author_id"] == member_id and not any(r["code"] == "document_shared" for r in reasons):
        add("author", "You wrote or filed it.")
    if not reasons:
        add("unrestricted", "Nothing narrows who may read it.")
    return {"document_id": document_id, "reasons": reasons}
