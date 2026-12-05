"""Access changes that reach further than one matter or one document (plan 21, S11b).

- view-only: people who can only read a matter may not download its documents
- put a matter's documents back on the matter's own access (drop per-document privacy)
- the same grant or screen on many matters at once
- hand one person's matters to another (someone leaves, or moves team)

Each is built from the single-matter operations in ``app.access``, so the same rules and the same audit
entries apply; nothing here writes the compiled access list directly.
"""
from __future__ import annotations

from typing import Any

from app import access
from app.access import AccessError, _one, _rows, has_permission, require_access_manager, require_permission
from app.audit import events as audit

MAX_MATTERS = 500


# ── view-only ────────────────────────────────────────────────────────────────

def set_view_only(conn, actor: str | None, matter_id: str, on: bool) -> dict[str, Any]:
    """People who can only read this matter read its documents on screen and cannot download them."""
    require_access_manager(conn, actor, matter_id)
    before = _one(conn, "SELECT readers_view_only FROM matter_access WHERE matter_id = %s FOR UPDATE", (matter_id,))
    if before is None:
        raise AccessError(404, "Matter not found")
    conn.execute("UPDATE matter_access SET readers_view_only = %s, updated_by = %s, updated_at = now(), row_version = row_version + 1 "
                 "WHERE matter_id = %s", (bool(on), actor, matter_id))
    audit.record_in(conn, "access.view_only", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                          detail={"from": before["readers_view_only"], "to": bool(on)})
    conn.commit()
    return {"matter_id": matter_id, "readers_view_only": bool(on)}


def may_download(conn, member_id: str | None, document_id: str) -> bool:
    """False when the document sits in a view-only matter and this person can only read it."""
    if member_id is None:
        return True
    row = _one(conn, """SELECT a.readers_view_only FROM documents d JOIN matter_access a ON a.matter_id = d.matter_id
                        WHERE d.document_id = %s AND d.home_kind = 'matter'""", (document_id,))
    if not row or not row["readers_view_only"]:
        return True
    return access.document_access(conn, member_id, document_id)["level"] in ("edit", "manage")


def require_download(conn, member_id: str | None, document_id: str) -> None:
    if not may_download(conn, member_id, document_id):
        audit.record("document.download", member_id=member_id, outcome="denied", object_type="document", object_id=document_id,
                     detail={"reason": "view_only"})
        raise AccessError(403, "This matter is view-only for you: its documents can be read here but not downloaded.")


# ── a matter's documents back on the matter's access ─────────────────────────

def documents_with_own_access(conn, actor: str | None, matter_id: str) -> list[dict]:
    require_access_manager(conn, actor, matter_id)
    return _rows(conn, """
        SELECT d.document_id, d.doc_number, d.title, da.visibility, m.name AS owner_name,
               (SELECT count(*) FROM document_shares s WHERE s.document_id = d.document_id) AS shares
        FROM documents d JOIN document_access da USING (document_id) LEFT JOIN members m ON m.member_id = da.owner_member_id
        WHERE d.matter_id = %s AND d.home_kind = 'matter' ORDER BY d.doc_number""", (matter_id,))


def reset_documents(conn, actor: str | None, matter_id: str, reason: str, include_private: bool = False) -> dict[str, Any]:
    """Drop per-document privacy so the matter's documents follow the matter again.

    Restricted documents are reset. Private ones (a person's own working papers) are left alone unless
    ``include_private``, which only Risk may ask for.
    """
    require_access_manager(conn, actor, matter_id)
    why = (reason or "").strip()
    if len(why) < 3:
        raise AccessError(422, "Say why the documents are being put back on the matter's access")
    if include_private and actor is not None and not has_permission(conn, actor, "walls.manage"):
        raise AccessError(403, "Only Risk can open up documents their owners made private")
    kinds = ["restricted", "private"] if include_private else ["restricted"]
    docs = [r["document_id"] for r in _rows(conn, """
        SELECT d.document_id FROM documents d JOIN document_access da USING (document_id)
        WHERE d.matter_id = %s AND d.home_kind = 'matter' AND da.visibility = ANY(%s)""", (matter_id, kinds))]
    if docs:
        conn.execute("DELETE FROM document_shares WHERE document_id = ANY(%s)", (docs,))
        conn.execute("DELETE FROM document_access WHERE document_id = ANY(%s)", (docs,))
    audit.record_in(conn, "access.documents_reset", member_id=actor, object_type="matter", object_id=matter_id, matter_id=matter_id,
                          detail={"documents": docs[:200], "count": len(docs), "include_private": include_private, "reason": why[:500]})
    conn.commit()
    if docs:
        from app.documents.privacy import _refresh_matter_profile

        _refresh_matter_profile(matter_id)
    return {"matter_id": matter_id, "reset": len(docs)}


# ── many matters at once ─────────────────────────────────────────────────────

def _each(conn, matter_ids: list[str], fn) -> list[dict]:
    ids = list(dict.fromkeys(m for m in matter_ids if m))
    if not ids:
        raise AccessError(422, "Choose at least one matter")
    if len(ids) > MAX_MATTERS:
        raise AccessError(422, f"At most {MAX_MATTERS} matters at a time")
    out = []
    for mid in ids:
        try:
            fn(mid)
            out.append({"matter_id": mid, "ok": True})
        except AccessError as exc:
            conn.rollback()
            out.append({"matter_id": mid, "ok": False, "error": exc.detail})
    return out


def bulk(conn, actor: str | None, matter_ids: list[str], action: str, *, principal_type: str = "member", principal_id: str = "",
         level: str = "read", reason: str = "", expires_at: str | None = None) -> dict[str, Any]:
    """The same access change on many matters. Risk only; each matter gets its own audit entry, and one
    matter failing (a screen in the way, a matter gone) does not stop the rest."""
    require_permission(conn, actor, "walls.manage")
    why = (reason or "").strip()
    if len(why) < 3:
        raise AccessError(422, "Say why this change is being made")
    if action == "grant":
        results = _each(conn, matter_ids, lambda m: access.add_grant(conn, actor, m, principal_type, principal_id, level, why, expires_at))
    elif action == "revoke":
        def revoke(m: str) -> None:
            g = _one(conn, "SELECT grant_id FROM matter_grants WHERE matter_id = %s AND principal_type = %s AND principal_id = %s",
                     (m, principal_type, principal_id))
            if g is None:
                raise AccessError(404, "No such grant on this matter")
            access.remove_grant(conn, actor, m, g["grant_id"])
        results = _each(conn, matter_ids, revoke)
    elif action == "screen":
        results = _each(conn, matter_ids, lambda m: access.add_screen(conn, actor, m, principal_id, why))
    elif action == "unscreen":
        results = _each(conn, matter_ids, lambda m: access.remove_screen(conn, actor, m, principal_id))
    else:
        raise AccessError(422, "action must be grant, revoke, screen or unscreen")
    done = sum(1 for r in results if r["ok"])
    audit.record("access.bulk", member_id=actor, object_type="member" if principal_type == "member" else "team", object_id=principal_id,
                 detail={"action": action, "level": level if action == "grant" else None, "matters": len(results), "done": done, "reason": why[:500]})
    return {"action": action, "done": done, "failed": len(results) - done, "results": results}


# ── one person's matters to another ──────────────────────────────────────────

def handover_plan(conn, actor: str | None, from_member: str, to_member: str, matter_ids: list[str] | None = None) -> list[dict]:
    """What handing over would change: every matter the first person is on the team of, or holds a personal
    grant on, with what the second person has there now."""
    require_permission(conn, actor, "walls.manage")
    if from_member == to_member:
        raise AccessError(422, "Choose two different people")
    for who in (from_member, to_member):
        if not _one(conn, "SELECT 1 AS ok FROM members WHERE member_id = %s", (who,)):
            raise AccessError(404, "Member not found")
    rows = _rows(conn, """
        SELECT m.matter_id, m.matter_number, m.title, m.status,
               mm.role_on_matter AS team_role, g.level AS grant_level, g.grant_id,
               tm.role_on_matter AS other_team_role, tg.level AS other_grant_level,
               EXISTS (SELECT 1 FROM matter_screens s WHERE s.matter_id = m.matter_id AND s.member_id = %(to)s) AS other_screened
        FROM matters m
        LEFT JOIN matter_members mm ON mm.matter_id = m.matter_id AND mm.member_id = %(from)s
                                   AND (mm.ended_at IS NULL OR mm.ended_at >= current_date)
        LEFT JOIN matter_grants g ON g.matter_id = m.matter_id AND g.principal_type = 'member' AND g.principal_id = %(from)s
        LEFT JOIN matter_members tm ON tm.matter_id = m.matter_id AND tm.member_id = %(to)s
                                   AND (tm.ended_at IS NULL OR tm.ended_at >= current_date)
        LEFT JOIN matter_grants tg ON tg.matter_id = m.matter_id AND tg.principal_type = 'member' AND tg.principal_id = %(to)s
        WHERE (mm.member_id IS NOT NULL OR g.grant_id IS NOT NULL)
          AND (%(ids)s::text[] IS NULL OR m.matter_id = ANY(%(ids)s::text[]))
        ORDER BY m.matter_number NULLS LAST, m.matter_id LIMIT 2000""",
                 {"from": from_member, "to": to_member, "ids": matter_ids or None})
    return rows


def handover(conn, actor: str | None, from_member: str, to_member: str, reason: str, matter_ids: list[str] | None = None,
             keep_from: bool = False) -> dict[str, Any]:
    """Give the second person the first person's place on each matter (team role and personal grant), then end
    the first person's place there unless ``keep_from``. A matter the second person is screened from is skipped."""
    why = (reason or "").strip()
    if len(why) < 3:
        raise AccessError(422, "Say why these matters are being handed over")
    plan = handover_plan(conn, actor, from_member, to_member, matter_ids)
    order = {"read": 1, "edit": 2, "manage": 3}
    moved, skipped = [], []
    for row in plan:
        mid = row["matter_id"]
        if row["other_screened"]:
            skipped.append({"matter_id": mid, "reason": "screened from this matter"})
            continue
        if row["team_role"]:
            lead = (row["team_role"] or "").lower() == "lead"
            if lead and not keep_from:
                # One lead per matter: the old lead steps down in the same step the new one steps up.
                conn.execute("UPDATE matter_members SET role_on_matter = 'Associate' WHERE matter_id = %s AND member_id = %s", (mid, from_member))
            role = row["team_role"] if (not lead or not keep_from) else "Associate"
            conn.execute(
                """INSERT INTO matter_members (matter_id, member_id, role_on_matter, started_at) VALUES (%s, %s, %s, current_date)
                   ON CONFLICT (matter_id, member_id) DO UPDATE SET ended_at = NULL,
                       role_on_matter = CASE WHEN lower(matter_members.role_on_matter) = 'lead' THEN matter_members.role_on_matter ELSE EXCLUDED.role_on_matter END""",
                (mid, to_member, role))
            if not keep_from:
                conn.execute("UPDATE matter_members SET ended_at = current_date - 1 WHERE matter_id = %s AND member_id = %s", (mid, from_member))
        if row["grant_level"] and order[row["grant_level"]] > order.get(row["other_grant_level"] or "", 0):
            conn.execute(
                """INSERT INTO matter_grants (grant_id, matter_id, principal_type, principal_id, level, reason, granted_by)
                   VALUES (%s, %s, 'member', %s, %s, %s, %s)
                   ON CONFLICT (matter_id, principal_type, principal_id) DO UPDATE SET level = EXCLUDED.level, reason = EXCLUDED.reason,
                       granted_by = EXCLUDED.granted_by, granted_at = now()""",
                (f"GRT-{__import__('uuid').uuid4().hex[:12].upper()}", mid, to_member, row["grant_level"], f"Handed over: {why}"[:500], actor))
        if row["grant_id"] and not keep_from:
            conn.execute("DELETE FROM matter_grants WHERE grant_id = %s", (row["grant_id"],))
        audit.record_in(conn, "access.handover", member_id=actor, object_type="matter", object_id=mid, matter_id=mid,
                              detail={"from": from_member, "to": to_member, "team_role": row["team_role"], "grant_level": row["grant_level"],
                                      "kept": keep_from, "reason": why[:500]})
        conn.commit()
        moved.append(mid)
    return {"from": from_member, "to": to_member, "moved": len(moved), "skipped": skipped, "matters": moved}
