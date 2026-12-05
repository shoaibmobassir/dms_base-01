"""Opposing-team walls (plan 23, pile 1).

A standing rule with two sides, each a set of clients and matters: whoever has worked on one side cannot see
the other, however access to a matter would otherwise reach them. It covers matters opened later and people
who join later, because the database puts the screens up itself whenever a matter is staffed, a grant is made
or a matter opens (migration 20261014c). This module is the rule's administration: who is on which side,
what to do about someone who has worked on both, and ending the wall.

- **A side's people** are those staffed on its matters now or in the past, those granted access by name, and
  anyone Risk places on the side by name (a lawyer who acted for the other party at a previous firm).
- **Someone found on both sides** has to be given one side before the wall goes up. They leave the other
  side's matters; if they lead an open matter there, that matter is handed over first.
- **Ending a wall** takes two people when the firm requires two to lift a screen.

Access given to a whole team (an office, a practice group) does not put its members on a side: only being
staffed or granted by name does. A screen always wins over such access, so nobody behind the wall gets in.
"""
from __future__ import annotations

import uuid
from typing import Any

from app.access import AccessError, _one, _rows, has_permission, require_permission
from app.access.walls import _approvers, _need_reason
from app.audit import events as audit
from app.firm import settings as firm_settings

SIDES = ("a", "b")


def _other(side: str) -> str:
    return "b" if side == "a" else "a"


def _scope_rows(conn, wall_id: str) -> list[dict]:
    return _rows(conn, """
        SELECT s.side, s.scope, s.scope_id,
               CASE s.scope WHEN 'client' THEN (SELECT name FROM clients WHERE client_id = s.scope_id)
                            ELSE (SELECT title FROM matters WHERE matter_id = s.scope_id) END AS label,
               CASE s.scope WHEN 'client' THEN (SELECT client_number FROM clients WHERE client_id = s.scope_id)
                            ELSE (SELECT matter_number FROM matters WHERE matter_id = s.scope_id) END AS number
        FROM opposing_wall_sides s WHERE s.wall_id = %s ORDER BY s.side, s.scope, 4""", (wall_id,))


def _people(conn, wall_id: str) -> list[dict]:
    return _rows(conn, """
        SELECT p.side, p.member_id, m.name, m.active,
               EXISTS (SELECT 1 FROM opposing_wall_people e WHERE e.wall_id = %(w)s AND e.member_id = p.member_id) AS placed,
               (SELECT e.reason FROM opposing_wall_people e WHERE e.wall_id = %(w)s AND e.member_id = p.member_id) AS placed_reason
        FROM opposing_wall_members(%(w)s) p JOIN members m USING (member_id) ORDER BY p.side, m.name""", {"w": wall_id})


def _on_both(conn, wall_id: str) -> list[dict]:
    """People the wall finds on both sides, with the matters that put them there."""
    out = []
    for row in _rows(conn, """SELECT p.member_id, m.name FROM opposing_wall_members(%s) p JOIN members m USING (member_id)
                              GROUP BY p.member_id, m.name HAVING count(DISTINCT p.side) > 1 ORDER BY m.name""", (wall_id,)):
        matters = _rows(conn, """
            SELECT sm.side, mt.matter_id, mt.matter_number, mt.title, mt.status,
                   EXISTS (SELECT 1 FROM matter_members mm WHERE mm.matter_id = mt.matter_id AND mm.member_id = %(m)s AND lower(mm.role_on_matter) = 'lead'
                             AND (mm.ended_at IS NULL OR mm.ended_at >= current_date)) AS leads
            FROM opposing_wall_matters(%(w)s) sm JOIN matters mt USING (matter_id)
            WHERE EXISTS (SELECT 1 FROM matter_members mm WHERE mm.matter_id = mt.matter_id AND mm.member_id = %(m)s)
               OR EXISTS (SELECT 1 FROM matter_grants g WHERE g.matter_id = mt.matter_id AND g.principal_type = 'member' AND g.principal_id = %(m)s)
            ORDER BY sm.side, mt.title""", {"w": wall_id, "m": row["member_id"]})
        out.append({**row, "a": [m for m in matters if m["side"] == "a"], "b": [m for m in matters if m["side"] == "b"]})
    return out


def _view(conn, wall_id: str, actor: str | None = None) -> dict[str, Any]:
    wall = _one(conn, """
        SELECT w.*, cb.name AS created_by_name, rb.name AS end_requested_by_name, eb.name AS ended_by_name,
               (SELECT count(*) FROM matter_screens s WHERE s.via_wall = w.wall_id) AS screens
        FROM opposing_walls w LEFT JOIN members cb ON cb.member_id = w.created_by
        LEFT JOIN members rb ON rb.member_id = w.end_requested_by LEFT JOIN members eb ON eb.member_id = w.ended_by
        WHERE w.wall_id = %s""", (wall_id,))
    if wall is None:
        raise AccessError(404, "Wall not found")
    scopes, people = _scope_rows(conn, wall_id), ([] if wall["ended_at"] else _people(conn, wall_id))
    counts = {r["side"]: r["n"] for r in _rows(conn, "SELECT side, count(*) AS n FROM opposing_wall_matters(%s) GROUP BY side", (wall_id,))}
    wall["sides"] = {s: {"label": wall[f"label_{s}"], "scopes": [x for x in scopes if x["side"] == s],
                         "people": [p for p in people if p["side"] == s], "matters": counts.get(s, 0)} for s in SIDES}
    wall["status"] = "ended" if wall["ended_at"] else "ending" if wall["end_requested_by"] else "active"
    wall["can_approve_end"] = bool(wall["status"] == "ending" and actor and actor != wall["end_requested_by"]
                                   and actor in _approvers(conn, wall["end_requested_by"]))
    return wall


def listing(conn, actor: str | None, include_ended: bool = False) -> list[dict]:
    if not (has_permission(conn, actor, "walls.manage") or has_permission(conn, actor, "roles.manage")):
        raise AccessError(403, "Requires walls.manage")
    ids = _rows(conn, "SELECT wall_id FROM opposing_walls WHERE ended_at IS NULL OR %s ORDER BY ended_at NULLS FIRST, created_at DESC LIMIT 200",
                (include_ended,))
    return [_view(conn, r["wall_id"], actor) for r in ids]


# ── putting a wall up ────────────────────────────────────────────────────────

def _clean_scopes(conn, items: list[dict] | None, side: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for item in items or []:
        scope, scope_id = str(item.get("scope") or ""), str(item.get("id") or item.get("scope_id") or "").strip()
        if scope == "client":
            row = _one(conn, "SELECT client_id AS id, merged_into FROM clients WHERE client_id = %s", (scope_id,))
            if row and row.get("merged_into"):
                raise AccessError(409, "That client record was merged into another; put the client it became on the wall")
        elif scope == "matter":
            row = _one(conn, "SELECT matter_id AS id FROM matters WHERE matter_id = %s", (scope_id,))
        else:
            raise AccessError(422, "Each entry on a side is a client or a matter")
        if row is None:
            raise AccessError(404, f"{scope.capitalize()} not found")
        if (scope, row["id"]) not in out:
            out.append((scope, row["id"]))
    if not out:
        raise AccessError(422, f"Side {side.upper()} needs at least one client or matter")
    return out


def _put_on_side(conn, wall_id: str, member_id: str, side: str, reason: str, actor: str | None) -> None:
    """Place a person on one side by name. They leave the other side's matters, and any screen this wall had
    put between them and the side they are now on comes down. The caller syncs the wall and commits."""
    other = _other(side)
    name = (_one(conn, "SELECT name FROM members WHERE member_id = %s", (member_id,)) or {}).get("name") or "This person"
    led = _rows(conn, """
        SELECT mt.matter_number, mt.title FROM opposing_wall_matters(%s) sm JOIN matters mt USING (matter_id)
        JOIN matter_members mm ON mm.matter_id = mt.matter_id AND mm.member_id = %s
        WHERE sm.side = %s AND lower(mm.role_on_matter) = 'lead' AND (mm.ended_at IS NULL OR mm.ended_at >= current_date)
          AND mt.status NOT IN ('Closed', 'Archived') ORDER BY mt.title LIMIT 5""", (wall_id, member_id, other))
    if led:
        raise AccessError(409, f"{name} leads {', '.join(m['matter_number'] or m['title'] for m in led)} on the other side: hand the matter over first")
    conn.execute("""INSERT INTO opposing_wall_people (wall_id, member_id, side, reason, added_by) VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (wall_id, member_id) DO UPDATE SET side = EXCLUDED.side, reason = EXCLUDED.reason, added_by = EXCLUDED.added_by""",
                 (wall_id, member_id, side, reason[:500], actor))
    conn.execute("""UPDATE matter_members SET ended_at = current_date - 1 WHERE member_id = %s AND (ended_at IS NULL OR ended_at >= current_date)
                    AND matter_id IN (SELECT matter_id FROM opposing_wall_matters(%s) WHERE side = %s)""", (member_id, wall_id, other))
    conn.execute("""DELETE FROM matter_grants WHERE principal_type = 'member' AND principal_id = %s
                    AND matter_id IN (SELECT matter_id FROM opposing_wall_matters(%s) WHERE side = %s)""", (member_id, wall_id, other))
    conn.execute("""DELETE FROM matter_screens WHERE via_wall = %s AND member_id = %s
                    AND matter_id IN (SELECT matter_id FROM opposing_wall_matters(%s) WHERE side = %s)""", (wall_id, member_id, wall_id, side))


def _settle(conn, wall_id: str, keep: dict[str, str], actor: str | None, reason: str) -> list[dict]:
    """Give each person found on both sides the side chosen for them. Returns the people nothing was chosen for."""
    left = []
    for person in _on_both(conn, wall_id):
        side = keep.get(person["member_id"])
        if side in SIDES:
            _put_on_side(conn, wall_id, person["member_id"], side, reason, actor)
        else:
            left.append(person)
    return left


def _overlap(conn, wall_id: str) -> None:
    clash = _one(conn, """SELECT m.matter_number, m.title FROM opposing_wall_matters(%s) sm JOIN matters m USING (matter_id)
                          GROUP BY m.matter_id, m.matter_number, m.title HAVING count(DISTINCT sm.side) > 1 LIMIT 1""", (wall_id,))
    if clash:
        raise AccessError(409, f"{clash['matter_number'] or clash['title']} would be on both sides of the wall")


def _build(conn, actor: str | None, data: dict) -> tuple[str, list[dict]]:
    """Write the wall inside the open transaction. Returns its id and the people still on both sides."""
    name = " ".join(str(data.get("name") or "").split())[:160]
    if len(name) < 3:
        raise AccessError(422, "Give the wall a name people will recognise")
    why = _need_reason(str(data.get("reason") or ""), "the two sides must be kept apart")
    sides = {s: _clean_scopes(conn, data.get(f"side_{s}"), s) for s in SIDES}
    if set(sides["a"]) & set(sides["b"]):
        raise AccessError(409, "The same client or matter cannot be on both sides")
    wall_id = "OPW-" + uuid.uuid4().hex[:12].upper()
    conn.execute("INSERT INTO opposing_walls (wall_id, name, reason, label_a, label_b, created_by) VALUES (%s, %s, %s, %s, %s, %s)",
                 (wall_id, name, why, (str(data.get("label_a") or "").strip() or "Side A")[:80], (str(data.get("label_b") or "").strip() or "Side B")[:80], actor))
    for side, items in sides.items():
        for scope, scope_id in items:
            conn.execute("INSERT INTO opposing_wall_sides (wall_id, side, scope, scope_id, added_by) VALUES (%s, %s, %s, %s, %s)",
                         (wall_id, side, scope, scope_id, actor))
    _overlap(conn, wall_id)
    return wall_id, _settle(conn, wall_id, {k: str(v) for k, v in (data.get("keep") or {}).items()}, actor, f"Worked on both sides: {why}")


def preview(conn, actor: str | None, data: dict) -> dict[str, Any]:
    """What the wall would do: who is on each side, how many matters, and who is on both. Changes nothing."""
    require_permission(conn, actor, "walls.manage")
    try:
        wall_id, both = _build(conn, actor, {**data, "name": data.get("name") or "Preview", "reason": data.get("reason") or "Preview"})
        view = _view(conn, wall_id, actor)
        return {"sides": view["sides"], "on_both": both}
    finally:
        conn.rollback()


def create(conn, actor: str | None, data: dict) -> dict[str, Any]:
    require_permission(conn, actor, "walls.manage")
    try:
        wall_id, both = _build(conn, actor, data)
        if both:
            raise AccessError(409, {"message": f"{len(both)} people have worked on both sides. Choose a side for each before the wall goes up.",
                                    "on_both": [{"member_id": p["member_id"], "name": p["name"], "a": len(p["a"]), "b": len(p["b"])} for p in both]})
        screens = _one(conn, "SELECT opposing_wall_sync(%s) AS n", (wall_id,))["n"]
    except Exception:
        conn.rollback()
        raise
    view = _view(conn, wall_id, actor)
    audit.record_in(conn, "access.wall.created", member_id=actor, object_type="wall", object_id=wall_id,
                    detail={"name": view["name"], "reason": view["reason"], "screens": screens,
                            **{f"side_{s}": [f"{x['scope']}:{x['scope_id']}" for x in view["sides"][s]["scopes"]] for s in SIDES}})
    conn.commit()
    return view


def _active(conn, wall_id: str) -> dict:
    wall = _one(conn, "SELECT * FROM opposing_walls WHERE wall_id = %s FOR UPDATE", (wall_id,))
    if wall is None:
        raise AccessError(404, "Wall not found")
    if wall["ended_at"]:
        raise AccessError(409, "This wall has ended")
    return wall


def add_scope(conn, actor: str | None, wall_id: str, side: str, scope: str, scope_id: str, keep: dict[str, str] | None = None) -> dict[str, Any]:
    """Put another client or matter on a side (the client's new affiliate, a related matter)."""
    require_permission(conn, actor, "walls.manage")
    if side not in SIDES:
        raise AccessError(422, "side must be a or b")
    try:
        wall = _active(conn, wall_id)
        (scope, scope_id), = _clean_scopes(conn, [{"scope": scope, "id": scope_id}], side)
        if _one(conn, "SELECT 1 AS ok FROM opposing_wall_sides WHERE wall_id = %s AND scope = %s AND scope_id = %s", (wall_id, scope, scope_id)):
            raise AccessError(409, "That is already on this wall")
        conn.execute("INSERT INTO opposing_wall_sides (wall_id, side, scope, scope_id, added_by) VALUES (%s, %s, %s, %s, %s)", (wall_id, side, scope, scope_id, actor))
        _overlap(conn, wall_id)
        both = _settle(conn, wall_id, keep or {}, actor, f"Worked on both sides: {wall['reason']}")
        if both:
            raise AccessError(409, {"message": f"{len(both)} people have worked on both sides. Choose a side for each first.",
                                    "on_both": [{"member_id": p["member_id"], "name": p["name"], "a": len(p["a"]), "b": len(p["b"])} for p in both]})
        screens = _one(conn, "SELECT opposing_wall_sync(%s) AS n", (wall_id,))["n"]
    except Exception:
        conn.rollback()
        raise
    audit.record_in(conn, "access.wall.side_added", member_id=actor, object_type="wall", object_id=wall_id,
                          detail={"side": side, "scope": scope, "scope_id": scope_id, "screens": screens})
    conn.commit()
    return _view(conn, wall_id, actor)


def place_person(conn, actor: str | None, wall_id: str, member_id: str, side: str, reason: str) -> dict[str, Any]:
    """Put a person on a side by name; they are screened from the other side's matters at once."""
    require_permission(conn, actor, "walls.manage")
    if side not in SIDES:
        raise AccessError(422, "side must be a or b")
    why = _need_reason(reason, "this person belongs on that side")
    try:
        _active(conn, wall_id)
        if _one(conn, "SELECT 1 AS ok FROM members WHERE member_id = %s", (member_id,)) is None:
            raise AccessError(404, "Member not found")
        _put_on_side(conn, wall_id, member_id, side, why, actor)
        screens = _one(conn, "SELECT opposing_wall_sync(%s) AS n", (wall_id,))["n"]
    except Exception:
        conn.rollback()
        raise
    audit.record_in(conn, "access.wall.person_placed", member_id=actor, object_type="wall", object_id=wall_id,
                          detail={"member_id": member_id, "side": side, "reason": why, "screens": screens})
    conn.commit()
    return _view(conn, wall_id, actor)


# ── ending a wall ────────────────────────────────────────────────────────────

def end(conn, actor: str | None, wall_id: str, reason: str = "", approve: bool = True) -> dict[str, Any]:
    """End a wall: its screens come down. With the two-person rule one person asks and another approves (or refuses)."""
    if not (has_permission(conn, actor, "walls.manage") or has_permission(conn, actor, "roles.manage")):
        raise AccessError(403, "Requires walls.manage")
    try:
        wall = _active(conn, wall_id)
        asked_by = wall["end_requested_by"]
        two = bool(firm_settings.get(conn, "walls.two_person_removal")) and actor is not None
        if two and asked_by is None:
            require_permission(conn, actor, "walls.manage")
            why = _need_reason(reason, "the wall should end")
            if not _approvers(conn, actor):
                raise AccessError(409, "Ending a wall needs a second person, and nobody else manages walls or roles. Give someone the Risk role first.")
            conn.execute("UPDATE opposing_walls SET end_requested_by = %s, end_requested_at = now(), end_reason = %s WHERE wall_id = %s", (actor, why, wall_id))
            audit.record_in(conn, "access.wall.end_requested", member_id=actor, object_type="wall", object_id=wall_id, detail={"name": wall["name"], "reason": why})
            conn.commit()
            return {"ended": False, "wall": _view(conn, wall_id, actor)}
        if two and not approve:
            conn.execute("UPDATE opposing_walls SET end_requested_by = NULL, end_requested_at = NULL, end_reason = NULL WHERE wall_id = %s", (wall_id,))
            audit.record_in(conn, "access.wall.end_refused", member_id=actor, object_type="wall", object_id=wall_id,
                                  detail={"name": wall["name"], "requested_by": asked_by, "note": (reason or "").strip()[:500]})
            conn.commit()
            return {"ended": False, "wall": _view(conn, wall_id, actor)}
        if two:
            if actor == asked_by:
                raise AccessError(403, "The person who asked cannot also approve: a second person must decide")
            if actor not in _approvers(conn, asked_by):
                raise AccessError(403, "Only another person who manages walls can decide this")
            why = wall["end_reason"] or ""
        else:
            require_permission(conn, actor, "walls.manage")
            why = _need_reason(reason, "the wall should end")
        gone = len(conn.execute("DELETE FROM matter_screens WHERE via_wall = %s RETURNING 1", (wall_id,)).fetchall())
        conn.execute("UPDATE opposing_walls SET ended_by = %s, ended_at = now(), end_reason = %s WHERE wall_id = %s", (actor, why, wall_id))
        # A screen two walls both called for was held by this one: the walls still standing put theirs back.
        for other in _rows(conn, "SELECT wall_id FROM opposing_walls WHERE ended_at IS NULL", ()):
            conn.execute("SELECT opposing_wall_sync(%s)", (other["wall_id"],))
    except Exception:
        conn.rollback()
        raise
    audit.record_in(conn, "access.wall.ended", member_id=actor, object_type="wall", object_id=wall_id,
                          detail={"name": wall["name"], "reason": why, "requested_by": asked_by, "screens": gone})
    conn.commit()
    return {"ended": True, "wall": _view(conn, wall_id, actor)}


# ── what other parts of the product ask ──────────────────────────────────────

def kept_off_client(conn, client_id: str | None, member_ids: list[str]) -> list[dict]:
    """Which of these people an opposing-team wall keeps off this client's matters (asked before a matter opens)."""
    ids = [m for m in member_ids if m]
    if not client_id or not ids:
        return []
    return _rows(conn, """
        SELECT DISTINCT p.member_id, m.name, w.name AS wall
        FROM opposing_wall_sides s JOIN opposing_walls w ON w.wall_id = s.wall_id AND w.ended_at IS NULL
        JOIN LATERAL opposing_wall_members(s.wall_id) p ON p.side <> s.side
        JOIN members m ON m.member_id = p.member_id
        WHERE s.scope = 'client' AND s.scope_id = %s AND p.member_id = ANY(%s)""", (client_id, ids))


def between_clients(conn, first: str, second: str) -> dict | None:
    """The wall that has these two clients on opposite sides, if any (they cannot be merged into one)."""
    return _one(conn, """
        SELECT w.wall_id, w.name FROM opposing_walls w
        JOIN opposing_wall_sides x ON x.wall_id = w.wall_id AND x.scope = 'client' AND x.scope_id = %s
        JOIN opposing_wall_sides y ON y.wall_id = w.wall_id AND y.scope = 'client' AND y.scope_id = %s AND y.side <> x.side
        WHERE w.ended_at IS NULL LIMIT 1""", (first, second))


def client_merged(conn, from_id: str, into_id: str) -> None:
    """One client record became another: the walls the first stood behind now name the second. The caller commits."""
    touched = [r["wall_id"] for r in _rows(conn, "SELECT wall_id FROM opposing_wall_sides WHERE scope = 'client' AND scope_id = %s", (from_id,))]
    conn.execute("""UPDATE opposing_wall_sides s SET scope_id = %s WHERE s.scope = 'client' AND s.scope_id = %s
                    AND NOT EXISTS (SELECT 1 FROM opposing_wall_sides t WHERE t.wall_id = s.wall_id AND t.scope = 'client' AND t.scope_id = %s)""",
                 (into_id, from_id, into_id))
    conn.execute("DELETE FROM opposing_wall_sides WHERE scope = 'client' AND scope_id = %s", (from_id,))
    for wall_id in touched:
        conn.execute("SELECT opposing_wall_sync(%s)", (wall_id,))
