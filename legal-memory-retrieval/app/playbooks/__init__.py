"""Playbooks (plan 22, W5): reusable ways of doing a job.

Two kinds: *instructions* (Markdown the Assistant reads and follows, within the system rules) and *columns* (a set of
review questions that starts a tabular review). Three sources:

- shipped  — files in ``app/playbooks/catalog`` (front matter + Markdown), synced into the table by content hash;
             everyone reads them, nobody edits them (duplicate to change one)
- firm     — published by people with ``km.publish``; everyone reads them, publishers edit them
- personal — the owner's; shared with people or teams to view or edit
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any

import yaml

from app import access
from app.api.acl import doc_read
from app.audit import events as audit
from app.config import settings
from app.db.firm_context import get_firm
from app.firm import FirmError, check_version, guard, one
from app.workspaces import rows

CATALOG = Path(__file__).parent / "catalog"
KINDS = ("instructions", "columns", "prompt", "workflow")
# A workflow step: what it does. search reads the firm's records (or one named document), analyze and draft write with the
# Assistant's contract and checks, skill writes following a saved skill, review stops for a lawyer, output assembles.
STEP_KINDS = ("search", "analyze", "skill", "draft", "review", "output")
LEVELS = access.LEVELS
_synced: dict[str, float] = {}
_sync_lock = threading.Lock()


def _parse(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise ValueError(f"{path.name}: front matter missing")
    _, front, body = text.split("---\n", 2)
    meta = yaml.safe_load(front) or {}
    return {"meta": meta, "body": body.strip(), "sha": hashlib.sha256(text.encode()).hexdigest()}


def sync_shipped(conn, force: bool = False) -> int:
    """Bring the shipped catalog into the table: new files added, changed files updated (version + 1), removed files
    archived. Personal and firm copies of a shipped playbook are never touched. Returns rows changed."""
    stamp = max((p.stat().st_mtime for p in CATALOG.glob("*.md")), default=0.0)
    firm = get_firm() or settings.default_firm_id
    # Ids are global but rows are per firm, so every firm after the default one gets ids of its own; otherwise its
    # insert collides with a row it cannot see and row-level security refuses it. The default firm keeps the plain ids.
    suffix = "" if firm == settings.default_firm_id else "-" + firm.removeprefix("FIRM-")
    with _sync_lock:
        if not force and _synced.get(firm) == stamp:
            return 0
        changed = 0
        seen = []
        for path in sorted(CATALOG.glob("*.md")):
            parsed = _parse(path)
            meta = parsed["meta"]
            pid = "PBK-" + path.name.removesuffix(".md").replace(".", "-").upper() + suffix
            seen.append(pid)
            kind = meta.get("kind") or ("columns" if path.name.endswith(".columns.md") else "instructions")
            columns = _clean_columns(meta.get("columns") or []) if kind == "columns" else []
            row = one(conn, "SELECT content_sha256, archived_at FROM playbooks WHERE playbook_id = %s", (pid,))
            if row and row["content_sha256"] == parsed["sha"]:
                if row["archived_at"] is not None:
                    # Still in the catalog but archived (e.g. by a sync that ran under another default firm): restore.
                    conn.execute("UPDATE playbooks SET archived_at = NULL WHERE playbook_id = %s", (pid,))
                    changed += 1
                continue
            conn.execute(
                """INSERT INTO playbooks (playbook_id, kind, source, title, summary, practice_area, jurisdiction, language,
                                         body_md, columns, content_sha256, positions, asks, forum, steps, when_to_use)
                   VALUES (%(id)s, %(kind)s, 'shipped', %(title)s, %(summary)s, %(pa)s, %(jur)s, %(lang)s, %(body)s,
                           %(cols)s::jsonb, %(sha)s, %(pos)s::jsonb, %(asks)s::jsonb, %(forum)s, %(steps)s::jsonb,
                           %(when)s)
                   ON CONFLICT (playbook_id) DO UPDATE SET kind = EXCLUDED.kind, title = EXCLUDED.title,
                       summary = EXCLUDED.summary, practice_area = EXCLUDED.practice_area,
                       jurisdiction = EXCLUDED.jurisdiction, language = EXCLUDED.language, body_md = EXCLUDED.body_md,
                       columns = EXCLUDED.columns, content_sha256 = EXCLUDED.content_sha256,
                       positions = EXCLUDED.positions, asks = EXCLUDED.asks, forum = EXCLUDED.forum,
                       steps = EXCLUDED.steps, when_to_use = EXCLUDED.when_to_use,
                       version = playbooks.version + 1, updated_at = now(), archived_at = NULL""",
                {"id": pid, "kind": kind, "title": meta.get("title") or path.stem, "summary": meta.get("summary"),
                 "pa": meta.get("practice_area"), "jur": meta.get("jurisdiction"), "lang": meta.get("language"),
                 "body": parsed["body"], "cols": json.dumps(columns), "sha": parsed["sha"],
                 "pos": json.dumps(_positions(meta.get("positions"))), "asks": json.dumps(_asks(meta.get("asks"))),
                 "forum": _forum(meta.get("forum")), "when": meta.get("when_to_use"),
                 "steps": json.dumps([{**st, "playbook_id": st["playbook_id"] + suffix} if st.get("playbook_id") else st
                                      for st in _steps(meta.get("steps"))] if kind == "workflow" else [])})
            _snapshot(conn, pid, None)
            changed += 1
        gone = conn.execute("""UPDATE playbooks SET archived_at = now() WHERE source = 'shipped' AND archived_at IS NULL
                               AND NOT (playbook_id = ANY(%s)) RETURNING playbook_id""", (seen,)).fetchall()
        conn.commit()
        _synced[firm] = stamp
        return changed + len(gone)


def _clean_columns(columns: list) -> list[dict]:
    from app.tabular import _column_input

    try:
        return [_column_input(dict(c)) for c in columns]
    except FirmError as exc:
        raise FirmError(422, f"Columns: {exc.detail}") from exc


_SYSTEMS = ("international", "india")


def _positions(raw: Any) -> list[dict]:
    """The firm's stance per topic: what is standard, what it will accept, where it walks away."""
    out = []
    for p in raw or []:
        if not isinstance(p, dict) or not str(p.get("topic") or "").strip():
            raise FirmError(422, "Each position needs a topic")
        item = {"topic": str(p["topic"]).strip()[:120]}
        for k in ("standard", "fallback", "walk_away"):
            if str(p.get(k) or "").strip():
                item[k] = " ".join(str(p[k]).split())[:500]
        if "standard" not in item:
            raise FirmError(422, f"Position {item['topic']}: state the firm's standard")
        out.append(item)
    return out[:40]


def _asks(raw: Any) -> list[dict]:
    """Facts to get from the lawyer before following the playbook (asked with a form that continues the answer)."""
    out, seen = [], set()
    for a in raw or []:
        if not isinstance(a, dict) or not str(a.get("question") or "").strip():
            raise FirmError(422, "Each ask needs a question")
        aid = re.sub(r"[^a-z0-9_]+", "_", str(a.get("id") or a["question"]).lower()).strip("_")[:40] or f"ask_{len(out) + 1}"
        if aid in seen:
            raise FirmError(422, f"Two asks share the id {aid}")
        seen.add(aid)
        kind = a.get("kind") if a.get("kind") in ("text", "choice", "documents") else "text"
        item = {"id": aid, "question": str(a["question"]).strip()[:300], "kind": kind}
        if kind == "choice":
            item["options"] = [str(o).strip()[:80] for o in a.get("options") or [] if str(o).strip()][:10]
        out.append(item)
    return out[:12]


def _steps(raw: Any) -> list[dict]:
    """A workflow's steps, in order. Each has a kind, a title and an instruction (a skill step names its skill)."""
    out, seen = [], set()
    for i, st in enumerate(raw or []):
        if not isinstance(st, dict):
            raise FirmError(422, "Each step must be an object")
        kind = st.get("type")
        if kind not in STEP_KINDS:
            raise FirmError(422, f"Step {i + 1}: type must be one of {', '.join(STEP_KINDS)}")
        title = " ".join(str(st.get("title") or "").split())[:120] or kind.capitalize()
        sid = re.sub(r"[^a-z0-9_]+", "_", str(st.get("id") or f"{kind}_{i + 1}").lower()).strip("_")[:40] or f"step_{i + 1}"
        if sid in seen:
            sid = f"{sid}_{i + 1}"
        seen.add(sid)
        item = {"id": sid, "type": kind, "title": title,
                "instruction": str(st.get("instruction") or "").strip()[:6000]}
        if kind in ("analyze", "draft", "skill") and not item["instruction"]:
            raise FirmError(422, f"Step {i + 1} ({title}): say what it should do")
        if kind == "skill":
            if not str(st.get("playbook_id") or "").strip():
                raise FirmError(422, f"Step {i + 1} ({title}): choose the skill it applies")
            item["playbook_id"] = str(st["playbook_id"]).strip()[:40]
        if kind == "search" and st.get("document_input"):
            item["document_input"] = re.sub(r"[^a-z0-9_]+", "_", str(st["document_input"]).lower())[:40]
        out.append(item)
    return out[:20]


def _forum(raw: Any) -> list[str]:
    systems = [str(x).strip().lower() for x in raw or [] if str(x).strip()]
    bad = [x for x in systems if x not in _SYSTEMS]
    if bad:
        raise FirmError(422, f"forum must name legal systems from: {', '.join(_SYSTEMS)}")
    return sorted(set(systems))


def _snapshot(conn, playbook_id: str, actor: str | None) -> None:
    """Keep this version of the playbook (every create, edit, sync, copy and update taken)."""
    conn.execute(
        """INSERT INTO playbook_versions (playbook_id, version, title, summary, body_md, columns, positions, asks, forum,
                                          steps, when_to_use, saved_by)
           SELECT playbook_id, version, title, summary, body_md, columns, positions, asks, forum, steps, when_to_use, %s
           FROM playbooks
           WHERE playbook_id = %s ON CONFLICT (playbook_id, version) DO NOTHING""", (actor, playbook_id))


def _shared_level(conn, actor: str, playbook_id: str) -> int:
    row = one(conn, """
        SELECT max(CASE s.level WHEN 'edit' THEN 2 ELSE 1 END) AS lvl FROM playbook_shares s
        LEFT JOIN team_members tm ON s.principal_type = 'team' AND tm.team_id = s.principal_id
        WHERE s.playbook_id = %(p)s AND ((s.principal_type = 'member' AND s.principal_id = %(u)s) OR tm.member_id = %(u)s)
        """, {"p": playbook_id, "u": actor})
    return int(row["lvl"] or 0) if row else 0


def level_of(conn, actor: str | None, pb: dict) -> str:
    """none | read | edit | manage for one playbook."""
    if pb["archived_at"] is not None and pb["source"] != "personal":
        return "none"
    if actor is None:
        return "manage"
    if pb["source"] == "shipped":
        return "read"
    if pb["source"] == "firm":
        return "manage" if access.has_permission(conn, actor, "km.publish") else "read"
    if pb["owner_member_id"] == actor:
        return "manage"
    return LEVELS[_shared_level(conn, actor, pb["playbook_id"])]


def _playbook(conn, actor: str | None, playbook_id: str, needed: str) -> dict:
    pb = one(conn, "SELECT * FROM playbooks WHERE playbook_id = %s", (playbook_id,))
    if pb is None:
        raise FirmError(404, "Playbook not found")
    level = level_of(conn, actor, pb)
    if level == "none":
        raise FirmError(404, "Playbook not found")
    if LEVELS.index(level) < LEVELS.index(needed):
        if pb["source"] == "shipped":
            raise FirmError(403, "Shipped playbooks cannot be changed; duplicate it to make your own")
        raise FirmError(403, f"Requires {needed} access to this playbook")
    return {**pb, "my_level": level}


def _text(value: Any, field: str, limit: int, required: bool = False) -> str | None:
    text = str(value or "").strip()
    if required and not text:
        raise FirmError(422, f"{field} is required")
    if len(text) > limit:
        raise FirmError(422, f"{field} is limited to {limit} characters")
    return text or None


def _input(data: dict, kind: str) -> dict:
    out = {"title": _text(data.get("title"), "title", 200, required=True),
           "summary": _text(data.get("summary"), "summary", 500),
           "practice_area": _text(data.get("practice_area"), "practice_area", 100),
           "jurisdiction": _text(data.get("jurisdiction"), "jurisdiction", 100),
           "language": _text(data.get("language"), "language", 50),
           "body_md": _text(data.get("body_md"), "body_md", 60000) or "",
           "when_to_use": _text(data.get("when_to_use"), "when_to_use", 1000)}
    out["columns"] = _clean_columns(data.get("columns") or []) if kind == "columns" else []
    out["positions"] = _positions(data.get("positions"))
    out["asks"] = _asks(data.get("asks"))
    out["forum"] = _forum(data.get("forum"))
    out["steps"] = _steps(data.get("steps")) if kind == "workflow" else []
    if kind == "prompt" and not out["body_md"]:
        raise FirmError(422, "Write the prompt")
    if kind == "workflow" and not out["steps"]:
        raise FirmError(422, "A workflow needs at least one step")
    if kind == "workflow":
        fields = {a["id"] for a in out["asks"]}
        for st in out["steps"]:
            if st.get("document_input") and st["document_input"] not in fields:
                raise FirmError(422, f"Step {st['title']}: the document comes from an input the workflow does not ask for")
    if kind == "columns" and not out["columns"]:
        raise FirmError(422, "A column set needs at least one column")
    if kind == "instructions" and not out["body_md"]:
        raise FirmError(422, "Write the instructions")
    return out


def _out(conn, actor: str | None, pb: dict, full: bool = False) -> dict:
    base = {k: pb[k] for k in ("playbook_id", "kind", "source", "title", "summary", "practice_area", "jurisdiction", "language",
                               "owner_member_id", "origin_playbook_id", "version", "row_version", "updated_at", "archived_at")}
    base["my_level"] = pb.get("my_level") or level_of(conn, actor, pb)
    base["column_count"] = len(pb["columns"] or [])
    base["positions"], base["asks"], base["forum"] = pb.get("positions") or [], pb.get("asks") or [], pb.get("forum") or []
    base["origin_version"] = pb.get("origin_version")
    base["steps"], base["when_to_use"] = pb.get("steps") or [], pb.get("when_to_use")
    base["review"] = review_status(conn, pb)
    base["update_available"] = None
    if pb.get("origin_playbook_id") and pb.get("origin_version"):
        origin = one(conn, "SELECT version, title, archived_at FROM playbooks WHERE playbook_id = %s",
                     (pb["origin_playbook_id"],))
        if origin and origin["archived_at"] is None and origin["version"] > pb["origin_version"]:
            base["update_available"] = {"from_version": pb["origin_version"], "to_version": origin["version"],
                                        "origin_title": origin["title"]}
    if full:
        base["body_md"] = pb["body_md"]
        base["columns"] = pb["columns"]
        base["files"] = rows(conn, f"""
            SELECT d.document_id, d.title FROM playbook_files f JOIN documents d USING (document_id)
            LEFT JOIN permissions p ON p.matter_id = d.matter_id
            WHERE f.playbook_id = %(p)s AND d.archived_at IS NULL AND {doc_read('d')} ORDER BY f.position""",
            {"p": pb["playbook_id"], "member_id": actor})
        base["shares"] = rows(conn, """
            SELECT s.principal_type, s.principal_id, s.level, coalesce(m.name, t.name) AS name FROM playbook_shares s
            LEFT JOIN members m ON s.principal_type = 'member' AND m.member_id = s.principal_id
            LEFT JOIN teams t ON s.principal_type = 'team' AND t.team_id = s.principal_id
            WHERE s.playbook_id = %s ORDER BY name""", (pb["playbook_id"],)) if base["my_level"] == "manage" else []
    return base


# ── read ─────────────────────────────────────────────────────────────────────

@guard
def list_playbooks(conn, actor: str | None, *, kind: str | None = None, q: str | None = None,
                   source: str | None = None) -> list[dict]:
    sync_shipped(conn)
    params: dict[str, Any] = {"u": actor, "kind": kind, "source": source, "q": f"%{q.strip()}%" if q and q.strip() else None}
    found = rows(conn, """
        SELECT pb.* FROM playbooks pb
        WHERE pb.archived_at IS NULL
          AND (%(kind)s::text IS NULL OR pb.kind = %(kind)s)
          AND (%(source)s::text IS NULL OR pb.source = %(source)s)
          AND (%(q)s::text IS NULL OR pb.title ILIKE %(q)s OR pb.summary ILIKE %(q)s OR pb.practice_area ILIKE %(q)s)
          AND (pb.source <> 'personal' OR %(u)s::text IS NULL OR pb.owner_member_id = %(u)s
               OR EXISTS (SELECT 1 FROM playbook_shares s
                          LEFT JOIN team_members tm ON s.principal_type = 'team' AND tm.team_id = s.principal_id
                          WHERE s.playbook_id = pb.playbook_id
                            AND ((s.principal_type = 'member' AND s.principal_id = %(u)s) OR tm.member_id = %(u)s)))
        ORDER BY CASE pb.source WHEN 'personal' THEN 0 WHEN 'firm' THEN 1 ELSE 2 END, lower(pb.title)""", params)
    return [_out(conn, actor, pb) for pb in found]


@guard
def get_playbook(conn, actor: str | None, playbook_id: str) -> dict:
    sync_shipped(conn)
    return _out(conn, actor, _playbook(conn, actor, playbook_id, "read"), full=True)


# ── write ────────────────────────────────────────────────────────────────────

def _set_files(conn, actor: str | None, playbook_id: str, document_ids: list[str]) -> None:
    """Reference documents: only ones the editor can read; others who open the playbook see those they can read."""
    ids = list(dict.fromkeys(i.upper() for i in document_ids if i))[:20]
    ok = {r["document_id"] for r in rows(conn, f"""
        SELECT d.document_id FROM documents d LEFT JOIN permissions p ON p.matter_id = d.matter_id
        WHERE d.document_id = ANY(%(ids)s) AND {doc_read('d')}""", {"ids": ids, "member_id": actor})}
    conn.execute("DELETE FROM playbook_files WHERE playbook_id = %s", (playbook_id,))
    for i, d in enumerate(x for x in ids if x in ok):
        conn.execute("INSERT INTO playbook_files (playbook_id, document_id, position) VALUES (%s, %s, %s)", (playbook_id, d, i))


@guard
def create_playbook(conn, actor: str | None, data: dict) -> dict:
    kind = data.get("kind")
    if kind not in KINDS:
        raise FirmError(422, "kind must be one of " + ", ".join(KINDS))
    clean = _input(data, kind)
    pid = f"PBK-{uuid.uuid4().hex[:10].upper()}"
    conn.execute(
        """INSERT INTO playbooks (playbook_id, kind, source, title, summary, practice_area, jurisdiction, language, body_md,
                                  columns, owner_member_id, positions, asks, forum, steps, when_to_use)
           VALUES (%(id)s, %(kind)s, 'personal', %(title)s, %(summary)s, %(practice_area)s, %(jurisdiction)s, %(language)s,
                   %(body_md)s, %(columns)s::jsonb, %(owner)s, %(positions)s::jsonb, %(asks)s::jsonb, %(forum)s,
                   %(steps)s::jsonb, %(when_to_use)s)""",
        {**clean, "columns": json.dumps(clean["columns"]), "positions": json.dumps(clean["positions"]),
         "asks": json.dumps(clean["asks"]), "steps": json.dumps(clean["steps"]), "id": pid, "kind": kind, "owner": actor})
    _set_files(conn, actor, pid, data.get("document_ids") or [])
    _snapshot(conn, pid, actor)
    conn.commit()
    audit.record("playbook.create", member_id=actor, object_type="playbook", object_id=pid, detail={"kind": kind})
    return get_playbook(conn, actor, pid)


@guard
def update_playbook(conn, actor: str | None, playbook_id: str, changes: dict, row_version: int | None) -> dict:
    pb = _playbook(conn, actor, playbook_id, "edit")
    check_version(pb["row_version"], row_version, "playbook")
    keep = ("title", "summary", "practice_area", "jurisdiction", "language", "body_md", "columns", "positions", "asks", "forum",
            "steps", "when_to_use")
    merged = _input({**{k: pb[k] for k in keep}, **{k: v for k, v in changes.items() if k != "document_ids"}}, pb["kind"])
    conn.execute(
        """UPDATE playbooks SET title = %(title)s, summary = %(summary)s, practice_area = %(practice_area)s,
                  jurisdiction = %(jurisdiction)s, language = %(language)s, body_md = %(body_md)s, columns = %(columns)s::jsonb,
                  positions = %(positions)s::jsonb, asks = %(asks)s::jsonb, forum = %(forum)s,
                  steps = %(steps)s::jsonb, when_to_use = %(when_to_use)s,
                  version = version + 1, row_version = row_version + 1, updated_at = now()
           WHERE playbook_id = %(id)s""",
        {**merged, "columns": json.dumps(merged["columns"]), "positions": json.dumps(merged["positions"]),
         "asks": json.dumps(merged["asks"]), "steps": json.dumps(merged["steps"]), "id": playbook_id})
    if "document_ids" in changes:
        _set_files(conn, actor, playbook_id, changes["document_ids"] or [])
    _snapshot(conn, playbook_id, actor)
    conn.commit()
    audit.record("playbook.update", member_id=actor, object_type="playbook", object_id=playbook_id)
    return get_playbook(conn, actor, playbook_id)


@guard
def duplicate_playbook(conn, actor: str | None, playbook_id: str, title: str | None = None) -> dict:
    pb = _playbook(conn, actor, playbook_id, "read")
    pid = f"PBK-{uuid.uuid4().hex[:10].upper()}"
    conn.execute(
        """INSERT INTO playbooks (playbook_id, kind, source, title, summary, practice_area, jurisdiction, language, body_md,
                                  columns, owner_member_id, origin_playbook_id, origin_version, positions, asks, forum,
                                  steps, when_to_use)
           SELECT %s, kind, 'personal', %s, summary, practice_area, jurisdiction, language, body_md, columns, %s, playbook_id,
                  version, positions, asks, forum, steps, when_to_use
           FROM playbooks WHERE playbook_id = %s""",
        (pid, (title or "").strip()[:200] or f"{pb['title']} (my copy)", actor, playbook_id))
    _snapshot(conn, pid, actor)
    conn.execute("""INSERT INTO playbook_files (playbook_id, document_id, position)
                    SELECT %s, document_id, position FROM playbook_files WHERE playbook_id = %s""", (pid, playbook_id))
    conn.commit()
    audit.record("playbook.duplicate", member_id=actor, object_type="playbook", object_id=pid, detail={"from": playbook_id})
    return get_playbook(conn, actor, pid)


@guard
def list_versions(conn, actor: str | None, playbook_id: str) -> list[dict]:
    _playbook(conn, actor, playbook_id, "read")
    return rows(conn, """SELECT version, title, saved_by, saved_at FROM playbook_versions WHERE playbook_id = %s
                         ORDER BY version DESC""", (playbook_id,))


@guard
def get_version(conn, actor: str | None, playbook_id: str, version: int) -> dict:
    _playbook(conn, actor, playbook_id, "read")
    row = one(conn, "SELECT * FROM playbook_versions WHERE playbook_id = %s AND version = %s", (playbook_id, version))
    if row is None:
        raise FirmError(404, "Version not found")
    return {k: row.get(k) for k in ("playbook_id", "version", "title", "summary", "body_md", "columns", "positions",
                                    "asks", "forum", "steps", "when_to_use", "saved_by", "saved_at")}


def _diff(before: dict, after: dict) -> dict:
    """What changed between two versions: the instructions as a line diff, the other parts as before/after."""
    lines = list(difflib.unified_diff((before.get("body_md") or "").splitlines(), (after.get("body_md") or "").splitlines(),
                                      "before", "after", lineterm="", n=2))
    parts = {k: {"before": before.get(k), "after": after.get(k)}
             for k in ("title", "summary", "columns", "positions", "asks", "forum", "steps", "when_to_use")
             if before.get(k) != after.get(k)}
    return {"instructions": lines, "changed": parts}


@guard
def update_diff(conn, actor: str | None, playbook_id: str) -> dict:
    """For a copy whose origin has moved on: what changed in the origin since the copy was made or last updated."""
    pb = _playbook(conn, actor, playbook_id, "read")
    if not pb.get("origin_playbook_id") or not pb.get("origin_version"):
        raise FirmError(404, "This playbook is not a copy")
    origin = _playbook(conn, actor, pb["origin_playbook_id"], "read")
    base = one(conn, "SELECT * FROM playbook_versions WHERE playbook_id = %s AND version = %s",
               (origin["playbook_id"], pb["origin_version"])) or {}
    return {"from_version": pb["origin_version"], "to_version": origin["version"], "origin_title": origin["title"],
            "origin_changes": _diff(dict(base), dict(origin)), "your_changes": _diff(dict(base), dict(pb))}


@guard
def take_update(conn, actor: str | None, playbook_id: str) -> dict:
    """The copy takes its origin's current content (its own edits are replaced; the copy's history keeps them)."""
    pb = _playbook(conn, actor, playbook_id, "edit")
    if not pb.get("origin_playbook_id"):
        raise FirmError(404, "This playbook is not a copy")
    origin = _playbook(conn, actor, pb["origin_playbook_id"], "read")
    conn.execute(
        """UPDATE playbooks c SET summary = o.summary, body_md = o.body_md, columns = o.columns, positions = o.positions,
                  asks = o.asks, forum = o.forum, steps = o.steps, when_to_use = o.when_to_use,
                  origin_version = o.version, version = c.version + 1,
                  row_version = c.row_version + 1, updated_at = now()
           FROM playbooks o WHERE c.playbook_id = %s AND o.playbook_id = %s""", (playbook_id, origin["playbook_id"]))
    _snapshot(conn, playbook_id, actor)
    audit.record_in(conn, "playbook.update_taken", member_id=actor, object_type="playbook", object_id=playbook_id,
                    detail={"origin": origin["playbook_id"], "from_version": pb.get("origin_version"),
                            "to_version": origin["version"]})
    conn.commit()
    return get_playbook(conn, actor, playbook_id)


@guard
def quick_actions(conn, actor: str | None) -> list[dict]:
    """The empty thread's tiles: the firm's quick actions, then the member's pinned playbooks (only ones they can use)."""
    usable = {p["playbook_id"]: p for p in list_playbooks(conn, actor)}
    pinned = [r["playbook_id"] for r in rows(conn, "SELECT playbook_id FROM playbook_pins WHERE member_id = %s "
                                                   "ORDER BY pinned_at", (actor,))] if actor else []
    firm = [r["playbook_id"] for r in rows(conn, "SELECT playbook_id FROM playbooks WHERE quick_action AND archived_at IS NULL "
                                                 "ORDER BY lower(title)")]
    out = []
    for pid, origin in [(p, "firm") for p in firm] + [(p, "pinned") for p in pinned]:
        if pid in usable and all(o["playbook_id"] != pid for o in out):
            row = one(conn, "SELECT quick_prompt, needs_documents FROM playbooks WHERE playbook_id = %s", (pid,))
            p = usable[pid]
            out.append({"playbook_id": pid, "title": p["title"], "summary": p["summary"], "kind": p["kind"],
                        "version": p["version"], "origin": origin, "prompt": row["quick_prompt"] or p["title"],
                        "needs_documents": bool(row["needs_documents"])})
    return out[:12]


@guard
def pin_playbook(conn, actor: str | None, playbook_id: str, pinned: bool) -> dict:
    _playbook(conn, actor, playbook_id, "read")
    if pinned:
        conn.execute("INSERT INTO playbook_pins (member_id, playbook_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                     (actor, playbook_id))
    else:
        conn.execute("DELETE FROM playbook_pins WHERE member_id = %s AND playbook_id = %s", (actor, playbook_id))
    conn.commit()
    return {"playbook_id": playbook_id, "pinned": pinned}


# ── lawyer review (plan 38, 5.6) ─────────────────────────────────────────────

def review_status(conn, pb: dict) -> dict:
    """Whether a lawyer of the firm has reviewed this playbook as it stands: ``approved`` (the current version was
    approved), ``changes_requested``, ``changed_since_review`` (an earlier version was approved), or ``unreviewed``."""
    last = one(conn, """SELECT r.version, r.decision, r.note, r.reviewed_at, m.name AS reviewer
                          FROM playbook_reviews r JOIN members m ON m.member_id = r.reviewer_member_id
                         WHERE r.playbook_id = %s ORDER BY r.reviewed_at DESC LIMIT 1""", (pb["playbook_id"],))
    if last is None:
        return {"status": "unreviewed"}
    out = {"version": last["version"], "reviewer": last["reviewer"], "reviewed_at": last["reviewed_at"], "note": last["note"]}
    if last["version"] != pb["version"]:
        approved = one(conn, """SELECT version FROM playbook_reviews WHERE playbook_id = %s AND decision = 'approved'
                                 ORDER BY version DESC LIMIT 1""", (pb["playbook_id"],))
        return {**out, "status": "changed_since_review" if approved else "unreviewed"}
    return {**out, "status": last["decision"]}


@guard
def review_playbook(conn, actor: str | None, playbook_id: str, decision: str, note: str) -> dict:
    """A lawyer records a review of the playbook's current version. Not the person who saved that version."""
    if decision not in ("approved", "changes_requested"):
        raise FirmError(422, "decision must be approved or changes_requested")
    pb = _playbook(conn, actor, playbook_id, "read")
    me = one(conn, "SELECT is_lawyer FROM members WHERE member_id = %s", (actor,))
    if not me or not me["is_lawyer"]:
        raise FirmError(403, "Only a lawyer of the firm can review a playbook")
    saved = one(conn, "SELECT saved_by FROM playbook_versions WHERE playbook_id = %s AND version = %s",
                (playbook_id, pb["version"]))
    if saved and saved["saved_by"] == actor:
        raise FirmError(409, "You saved this version: another lawyer reviews it")
    note = (note or "").strip()[:2000]
    if decision == "changes_requested" and not note:
        raise FirmError(422, "Say what should change")
    review_id = "PBR-" + uuid.uuid4().hex[:12].upper()
    conn.execute("""INSERT INTO playbook_reviews (review_id, playbook_id, version, reviewer_member_id, decision, note)
                    VALUES (%s, %s, %s, %s, %s, %s)""", (review_id, playbook_id, pb["version"], actor, decision, note))
    audit.record_in(conn, "playbook.reviewed", member_id=actor, object_type="playbook", object_id=playbook_id,
                    detail={"version": pb["version"], "decision": decision})
    conn.commit()
    return _out(conn, actor, _playbook(conn, actor, playbook_id, "read"), full=True)


@guard
def set_quick_action(conn, actor: str | None, playbook_id: str, on: bool, prompt: str | None,
                     needs_documents: bool) -> dict:
    """A firm tile for everyone: people who may publish for the firm (km.publish), on shipped or firm playbooks."""
    pb = _playbook(conn, actor, playbook_id, "read")
    if not access.has_permission(conn, actor, "km.publish"):
        raise FirmError(403, "Only people who publish for the firm can choose its quick actions")
    if pb["source"] == "personal":
        raise FirmError(422, "Publish the playbook for the firm first")
    conn.execute("UPDATE playbooks SET quick_action = %s, quick_prompt = %s, needs_documents = %s WHERE playbook_id = %s",
                 (on, " ".join((prompt or "").split())[:300] or None, needs_documents, playbook_id))
    audit.record_in(conn, "playbook.quick_action", member_id=actor, object_type="playbook", object_id=playbook_id,
                    detail={"on": on})
    conn.commit()
    return {"playbook_id": playbook_id, "quick_action": on}


@guard
def publish_playbook(conn, actor: str | None, playbook_id: str) -> dict:
    """A personal playbook becomes a firm playbook everyone can use (km.publish)."""
    access.require_permission(conn, actor, "km.publish")
    pb = _playbook(conn, actor, playbook_id, "manage")
    if pb["source"] != "personal":
        raise FirmError(409, "Only a personal playbook can be published")
    conn.execute("UPDATE playbooks SET source = 'firm', updated_at = now(), row_version = row_version + 1 WHERE playbook_id = %s",
                 (playbook_id,))
    conn.execute("DELETE FROM playbook_shares WHERE playbook_id = %s", (playbook_id,))
    conn.commit()
    audit.record("playbook.publish", member_id=actor, object_type="playbook", object_id=playbook_id)
    return get_playbook(conn, actor, playbook_id)


@guard
def share_playbook(conn, actor: str | None, playbook_id: str, principal_type: str, principal_id: str, level: str | None) -> dict:
    """Share a personal playbook (view or edit), or stop sharing (level None). Owner only."""
    pb = _playbook(conn, actor, playbook_id, "manage")
    if pb["source"] != "personal":
        raise FirmError(409, "Firm and shipped playbooks are already available to everyone")
    if principal_type not in ("member", "team"):
        raise FirmError(422, "principal_type must be member or team")
    if level is None:
        conn.execute("DELETE FROM playbook_shares WHERE playbook_id = %s AND principal_type = %s AND principal_id = %s",
                     (playbook_id, principal_type, principal_id))
    else:
        if level not in ("view", "edit"):
            raise FirmError(422, "level must be view or edit")
        table = "members" if principal_type == "member" else "teams"
        key = "member_id" if principal_type == "member" else "team_id"
        if one(conn, f"SELECT 1 AS ok FROM {table} WHERE {key} = %s", (principal_id,)) is None:
            raise FirmError(422, f"Unknown {principal_type} {principal_id}")
        conn.execute("""INSERT INTO playbook_shares (playbook_id, principal_type, principal_id, level, added_by)
                        VALUES (%s, %s, %s, %s, %s) ON CONFLICT (playbook_id, principal_type, principal_id)
                        DO UPDATE SET level = EXCLUDED.level""", (playbook_id, principal_type, principal_id, level, actor))
    conn.commit()
    audit.record("playbook.share", member_id=actor, object_type="playbook", object_id=playbook_id,
                 detail={"principal_type": principal_type, "principal_id": principal_id, "level": level})
    return get_playbook(conn, actor, playbook_id)


@guard
def archive_playbook(conn, actor: str | None, playbook_id: str) -> dict:
    pb = _playbook(conn, actor, playbook_id, "manage")
    if pb["source"] == "shipped":
        raise FirmError(403, "Shipped playbooks cannot be removed")
    conn.execute("UPDATE playbooks SET archived_at = now() WHERE playbook_id = %s", (playbook_id,))
    conn.commit()
    audit.record("playbook.archive", member_id=actor, object_type="playbook", object_id=playbook_id)
    return {"playbook_id": playbook_id, "archived": True}


# ── for the Assistant ────────────────────────────────────────────────────────

def for_assistant_list(conn, actor: str | None) -> list[dict]:
    return [{"id": p["playbook_id"], "title": p["title"], "summary": p["summary"], "kind": p["kind"], "source": p["source"],
             "practice_area": p["practice_area"]} for p in list_playbooks(conn, actor)
            if p["kind"] in ("instructions", "columns")]   # prompts are requests and workflows run on their own


def for_assistant_read(conn, actor: str | None, playbook_id: str, nonce: str, version: int | None = None) -> dict:
    """The playbook to follow, fenced as user-selected instructions (the system prompt's workflow policy). ``version``
    reads a kept version (the one the user picked) instead of the current one."""
    from app.chat.spotlight import spotlight_workflow

    pb = get_playbook(conn, actor, playbook_id)
    if version and version != pb["version"]:
        kept = get_version(conn, actor, playbook_id, int(version))
        pb = {**pb, **{k: kept[k] for k in ("title", "body_md", "columns", "positions", "asks", "forum")},
              "version": kept["version"]}
    out = {"id": pb["playbook_id"], "title": pb["title"], "kind": pb["kind"],
           "instructions": spotlight_workflow(pb["body_md"], nonce) if pb["body_md"] else "",
           "reference_documents": [{"document_id": f["document_id"], "title": f["title"]} for f in pb["files"]]}
    out["version"] = pb["version"]
    # Whether a lawyer of the firm approved this very version (plan 38, 5.6): the answer says so when it leans on it.
    approved = one(conn, """SELECT m.name, r.reviewed_at FROM playbook_reviews r JOIN members m ON m.member_id = r.reviewer_member_id
                             WHERE r.playbook_id = %s AND r.version = %s AND r.decision = 'approved'
                             ORDER BY r.reviewed_at DESC LIMIT 1""", (pb["playbook_id"], pb["version"]))
    if approved:
        out["lawyer_review"] = f"Approved by {approved['name']} on {approved['reviewed_at']:%d %B %Y}."
    else:
        out["lawyer_review"] = ("Not yet approved by a lawyer of the firm in this version. When the answer relies on its "
                                "positions, say that they have not been reviewed.")
    if pb["positions"]:
        out["positions"] = pb["positions"]
        out["how_to_use_positions"] = ("Judge the document against each position: say whether it meets the standard, "
                                       "falls back within the fallback, or reaches the walk-away point.")
    if pb["asks"]:
        out["asks"] = pb["asks"]
        out["before_you_start"] = "Ask the user for any of these you do not know yet, with ask_inputs, before following it."
    if pb["forum"]:
        out["forum"] = pb["forum"]
    if pb["kind"] == "columns":
        out["columns"] = pb["columns"]
        out["how_to_use"] = "This is a set of review questions: offer to start a tabular review with them, or use review_documents."
    return out
