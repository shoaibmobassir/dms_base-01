"""The Library (plan 43): prompts, skills and workflows in one list with the same search, ownership and actions.

Everything lives in the playbooks table (kind ``prompt``, ``instructions`` = skill, ``columns`` = review table,
``workflow``), so sharing, firm publishing, lawyer review and versions work the same for all of them. The shipped
declarative workflows (``app/workflows/catalog``) are listed beside them as built-in workflows.

Discovery is never ranked by popularity alone: the default order puts firm-approved (lawyer-reviewed) resources first,
then what the person used recently, then the rest by name. Use counts are shown, not used to promote.
"""
from __future__ import annotations

from typing import Any

from app.firm import FirmError, guard, one
from app.playbooks import _diff, _playbook, get_playbook, get_version, list_playbooks, update_playbook
from app.workspaces import rows

TABS = ("all", "prompts", "skills", "workflows", "mine", "shared", "firm")
_KIND_TAB = {"prompts": ("prompt",), "skills": ("instructions", "columns"), "workflows": ("workflow",)}


def _builtin_workflows() -> list[dict]:
    from app.workflows.catalog_loader import get_catalog_loader

    out = []
    for w in get_catalog_loader().list_workflows():
        out.append({"playbook_id": f"WF:{w.id}", "kind": "workflow", "source": "shipped", "title": w.title,
                    "summary": w.description, "practice_area": w.category, "jurisdiction": None, "language": None,
                    "owner_member_id": None, "owner_name": None, "version": 1, "row_version": 1, "updated_at": None,
                    "my_level": "read", "column_count": 0, "positions": [], "forum": [], "origin_version": None,
                    "origin_playbook_id": None, "update_available": None, "review": {"status": "unreviewed"},
                    "asks": [{"id": i["name"], "question": i.get("label") or i["name"], "kind": "text",
                              "required": bool(i.get("required"))} for i in w.inputs],
                    "steps": [{"id": s.id, "type": {"retrieve": "search", "ask": "analyze", "compose": "output",
                                                    "extract_entities": "analyze"}.get(s.type, s.type),
                               "title": s.title or s.id.replace("_", " ").capitalize()} for s in w.steps],
                    "when_to_use": None, "builtin_workflow": True, "use_count": 0, "my_last_used": None,
                    "shared_with_me": False, "pinned": False})
    return out


@guard
def library(conn, actor: str | None, *, tab: str = "all", q: str | None = None, practice_area: str | None = None,
            jurisdiction: str | None = None, creator: str | None = None, sort: str = "recommended") -> dict:
    if tab not in TABS:
        raise FirmError(422, f"tab must be one of {', '.join(TABS)}")
    items = list_playbooks(conn, actor, q=q)
    owners = {r["member_id"]: r["name"] for r in rows(conn, "SELECT member_id, name FROM members WHERE member_id = ANY(%s)",
                                                       (list({p["owner_member_id"] for p in items if p["owner_member_id"]}),))}
    ids = [p["playbook_id"] for p in items]
    uses = {r["playbook_id"]: r for r in rows(conn, """
        SELECT playbook_id, count(*) AS n, max(used_at) FILTER (WHERE member_id = %(u)s) AS mine
        FROM playbook_uses WHERE playbook_id = ANY(%(ids)s) AND used_at > now() - interval '180 days'
        GROUP BY playbook_id""", {"ids": ids, "u": actor})}
    pins = {r["playbook_id"] for r in rows(conn, "SELECT playbook_id FROM playbook_pins WHERE member_id = %s", (actor,))} \
        if actor else set()
    for p in items:
        p["owner_name"] = owners.get(p["owner_member_id"])
        p["use_count"] = int(uses.get(p["playbook_id"], {}).get("n") or 0)
        p["my_last_used"] = uses.get(p["playbook_id"], {}).get("mine")
        p["shared_with_me"] = p["source"] == "personal" and bool(actor) and p["owner_member_id"] != actor
        p["pinned"] = p["playbook_id"] in pins
        p["builtin_workflow"] = False
    if tab in ("all", "workflows"):
        needle = (q or "").strip().lower()
        items += [w for w in _builtin_workflows()
                  if not needle or needle in f"{w['title']} {w['summary']} {w['practice_area']}".lower()]
    facets = {"practice_areas": sorted({p["practice_area"] for p in items if p.get("practice_area")}),
              "jurisdictions": sorted({p["jurisdiction"] for p in items if p.get("jurisdiction")}),
              "creators": sorted({(p["owner_member_id"], p["owner_name"]) for p in items if p.get("owner_name")},
                                 key=lambda x: x[1] or "")}
    if tab in _KIND_TAB:
        items = [p for p in items if p["kind"] in _KIND_TAB[tab]]
    elif tab == "mine":
        items = [p for p in items if p["source"] == "personal" and p["owner_member_id"] == actor]
    elif tab == "shared":
        items = [p for p in items if p["shared_with_me"]]
    elif tab == "firm":
        items = [p for p in items if p["source"] in ("firm", "shipped")]
    if practice_area:
        items = [p for p in items if (p.get("practice_area") or "").lower() == practice_area.lower()]
    if jurisdiction:
        items = [p for p in items if (p.get("jurisdiction") or "").lower() == jurisdiction.lower()]
    if creator:
        items = [p for p in items if p.get("owner_member_id") == creator]

    def recommended(p: dict) -> tuple:
        approved = p["review"].get("status") == "approved"
        firmwide = p["source"] in ("firm", "shipped")
        last = p.get("my_last_used")
        return (not p["pinned"], not approved, last is None, -(last.timestamp() if last else 0), not firmwide,
                p["title"].lower())

    key = {"recommended": recommended,
           "recent": lambda p: (p.get("my_last_used") is None, -(p["my_last_used"].timestamp() if p.get("my_last_used") else 0)),
           "popular": lambda p: (-p["use_count"], p["title"].lower()),
           "name": lambda p: p["title"].lower()}.get(sort, recommended)
    items.sort(key=key)
    return {"items": items, "facets": {**facets, "creators": [{"member_id": m, "name": n} for m, n in facets["creators"]]}}


@guard
def record_use(conn, actor: str | None, playbook_id: str, surface: str = "assistant") -> dict:
    """A person used a prompt, skill or workflow (only one they can read). Feeds 'recently used' and use counts."""
    if not actor:
        return {"recorded": False}
    pb = _playbook(conn, actor, playbook_id, "read")
    conn.execute("INSERT INTO playbook_uses (playbook_id, version, member_id, surface) VALUES (%s, %s, %s, %s)",
                 (playbook_id, pb["version"], actor, (surface or "assistant")[:30]))
    conn.commit()
    return {"recorded": True, "version": pb["version"]}


@guard
def compare_versions(conn, actor: str | None, playbook_id: str, a: int, b: int) -> dict:
    """What changed between two kept versions (instructions as a line diff, the rest as before/after)."""
    va, vb = get_version(conn, actor, playbook_id, a), get_version(conn, actor, playbook_id, b)
    return {"from_version": a, "to_version": b, **_diff(va, vb)}


@guard
def revert(conn, actor: str | None, playbook_id: str, version: int) -> dict:
    """Make a kept version current again (as a new version, so nothing is lost)."""
    v = get_version(conn, actor, playbook_id, version)
    cur = get_playbook(conn, actor, playbook_id)
    changes: dict[str, Any] = {k: v.get(k) for k in ("title", "summary", "body_md", "columns", "positions", "asks",
                                                       "forum", "steps", "when_to_use")}
    return update_playbook(conn, actor, playbook_id, changes, cur["row_version"])


def recent_for(conn, actor: str | None, limit: int = 6) -> list[dict]:
    """The person's recently used prompts and skills (for the composer's suggestions)."""
    if not actor:
        return []
    return rows(conn, """
        SELECT u.playbook_id, max(u.used_at) AS last_used FROM playbook_uses u
        JOIN playbooks p ON p.playbook_id = u.playbook_id AND p.archived_at IS NULL
        WHERE u.member_id = %s GROUP BY u.playbook_id ORDER BY last_used DESC LIMIT %s""", (actor, limit))


def resource_exists(conn, playbook_id: str) -> bool:
    return one(conn, "SELECT 1 AS ok FROM playbooks WHERE playbook_id = %s", (playbook_id,)) is not None
