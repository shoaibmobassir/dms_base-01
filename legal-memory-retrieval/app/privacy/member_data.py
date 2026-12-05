"""A person's data: everything Precentis holds about them as one download, and erasing what is theirs while the
firm's records stay (plan 38, R8.6/R8.7).

Both are driven by ``app.privacy.registry``, which a test keeps complete against the database catalogue.

Export: a ZIP with one JSON file per table that names the person, the files they made, and ``manifest.json`` saying
what is included, what is deliberately not (sign-in secrets, the firm's records) and why.

Erasure: one database transaction. The person's own content and settings are deleted, except anything tied to a
matter under an active legal hold, which is kept and listed. Sign-in is removed and keys are switched off. The
firm's records keep the person's id; the person row itself is pseudonymised and deactivated, so that id no longer
names anyone. The audit row is written inside the same transaction. Files are removed from storage after the
commit, and the report says how many.
"""
from __future__ import annotations

import io
import json
import logging
import uuid
import zipfile
from datetime import UTC, datetime
from typing import Any

from psycopg import sql

from app import access
from app.audit import events as audit
from app.privacy import registry

log = logging.getLogger(__name__)
SECRET_WORDS = ("hash", "secret", "token", "password", "embedding", "key_enc", "secret_enc")


class PrivacyError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _person(conn, member_id: str) -> dict:
    row = conn.execute("SELECT member_id, name, email, role, office, active, is_service, firm_id FROM members WHERE member_id = %s",
                       (member_id,)).fetchone()
    if row is None:
        raise PrivacyError(404, "Person not found")
    return dict(row)


def _can_export(conn, actor: str | None, member_id: str) -> None:
    if actor != member_id:
        access.require_permission(conn, actor, "users.manage")


def _cond(ref: registry.Ref) -> sql.Composable:
    col = sql.Identifier(ref.column)
    if ref.array:
        return sql.SQL("%(m)s = ANY(t.{})").format(col)
    return sql.SQL("t.{} = %(m)s").format(col)


def _clean(row: dict, omit: tuple[str, ...]) -> dict:
    out = {}
    for k, v in row.items():
        if k in omit or any(w in k.lower() for w in SECRET_WORDS):
            continue
        if isinstance(v, (bytes, bytearray, memoryview)):
            continue
        out[k] = v
    return out


def _table_exists(conn, table: str) -> bool:
    return conn.execute("SELECT to_regclass(%s) IS NOT NULL AS ok", (f"public.{table}",)).fetchone()["ok"]


# ── export ───────────────────────────────────────────────────────────────────

def export(conn, actor: str | None, member_id: str) -> tuple[bytes, str]:
    """The person's data as a ZIP (bytes, file name). The person themselves, or someone who manages people."""
    _can_export(conn, actor, member_id)
    person = _person(conn, member_id)
    tables: dict[str, list[dict]] = {}
    included: list[dict] = []
    not_included: list[dict] = []
    for ref in registry.entries():
        if not _table_exists(conn, ref.table):
            continue
        if not ref.export:
            n = conn.execute(sql.SQL("SELECT count(*) AS n FROM {} t WHERE ").format(sql.Identifier(ref.table)) + _cond(ref),
                             {"m": member_id}).fetchone()["n"]
            not_included.append({"table": ref.table, "column": ref.column, "rows": n, "why": ref.why,
                                 "reason": "a sign-in secret" if ref.erase == "delete" else "the firm's record"})
            continue
        rows = conn.execute(sql.SQL("SELECT * FROM {} t WHERE ").format(sql.Identifier(ref.table)) + _cond(ref)
                            + sql.SQL(" LIMIT 100000"), {"m": member_id}).fetchall()
        cleaned = [_clean(dict(r), ref.omit) for r in rows]
        tables.setdefault(ref.table, []).extend(cleaned)
        included.append({"table": ref.table, "column": ref.column, "rows": len(cleaned), "what": ref.why})
    # Rows that belong to exported rows (messages of the person's conversations).
    for child, (col, parent, pkey) in registry.CHILDREN.items():
        parents = [r[pkey] for r in tables.get(parent, []) if pkey in r]
        if not parents or not _table_exists(conn, child):
            continue
        rows = conn.execute(sql.SQL("SELECT * FROM {} WHERE {} = ANY(%s)").format(sql.Identifier(child), sql.Identifier(col)),
                            (parents,)).fetchall()
        tables[child] = [_clean(dict(r), ()) for r in rows]
        included.append({"table": child, "column": col, "rows": len(rows), "what": f"belongs to {parent}"})

    files: list[tuple[str, bytes]] = []
    missing_files = 0
    from app.storage.object_store import get_object_store

    store = get_object_store()
    for r in tables.get("generated_artifacts", []):
        try:
            files.append((f"files/assistant/{r['artifact_id']}-{r['filename']}", store.get(r["storage_path"])))
        except Exception:  # noqa: BLE001 - listed as missing, the export still completes
            missing_files += 1
    for r in tables.get("feedback_messages", []):
        if r.get("screenshot_uri"):
            try:
                files.append((f"files/feedback/{r['feedback_id']}", store.get(r["screenshot_uri"])))
            except Exception:  # noqa: BLE001
                missing_files += 1

    now = datetime.now(UTC)
    manifest = {
        "kind": "precentis.member_data_export", "version": 1, "generated_at": now.isoformat(),
        "person": {k: person[k] for k in ("member_id", "name", "email", "role", "office", "active")},
        "requested_by": actor, "included": included, "not_included": not_included,
        "files": [name for name, _ in files], "files_missing": missing_files,
        "completeness": "Every database column that names a person is listed in app/privacy/registry.py and checked by a test; "
                        "this export covers every listed column marked for export.",
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2, default=str, ensure_ascii=False))
        z.writestr("person.json", json.dumps(person, indent=2, default=str, ensure_ascii=False))
        for table, rows in sorted(tables.items()):
            z.writestr(f"data/{table}.json", json.dumps(rows, indent=2, default=str, ensure_ascii=False))
        for name, data in files:
            z.writestr(name, data)
    audit.record("member.data_export", member_id=actor, object_type="member", object_id=member_id,
                 detail={"tables": len(tables), "files": len(files), "self": actor == member_id})
    return out.getvalue(), f"precentis-data-{member_id}-{now:%Y%m%d}.zip"


# ── erasure ──────────────────────────────────────────────────────────────────

def _held_matters(conn) -> list[str]:
    return [r["matter_id"] for r in conn.execute(
        """SELECT DISTINCT lhm.matter_id FROM legal_hold_matters lhm JOIN legal_holds h USING (hold_id)
           WHERE h.released_at IS NULL""").fetchall()]


def _plan(conn, member_id: str, *, apply: bool) -> tuple[dict[str, Any], list[str]]:
    """Count (and, when ``apply``, carry out) what an erasure does. Returns (report, storage addresses to remove)."""
    held = _held_matters(conn)
    params = {"m": member_id, "held": held}
    removed: dict[str, int] = {}
    kept_held: dict[str, list[dict]] = {}
    revoked: dict[str, int] = {}
    kept: dict[str, int] = {}
    uris: list[str] = []
    for ref in registry.entries():
        if not _table_exists(conn, ref.table):
            continue
        tname = sql.Identifier(ref.table)
        own = _cond(ref) + (sql.SQL(" AND (" + ref.where + ")") if ref.where else sql.SQL(""))
        if ref.erase == "keep":
            n = conn.execute(sql.SQL("SELECT count(*) AS n FROM {} t WHERE ").format(tname) + _cond(ref), params).fetchone()["n"]
            if n:
                kept[f"{ref.table}.{ref.column}"] = n
            continue
        if ref.erase == "revoke":
            q = sql.SQL("UPDATE {} t SET revoked_at = now() WHERE ").format(tname) + own + sql.SQL(" AND t.revoked_at IS NULL")
            n = conn.execute(q, params).rowcount if apply else conn.execute(
                sql.SQL("SELECT count(*) AS n FROM {} t WHERE ").format(tname) + own + sql.SQL(" AND t.revoked_at IS NULL"), params).fetchone()["n"]
            if n:
                revoked[ref.table] = n
            continue
        held_sql = sql.SQL("coalesce(" + ref.matter_sql + " = ANY(%(held)s), false)") if ref.matter_sql else sql.SQL("false")
        if ref.matter_sql:
            rows = conn.execute(sql.SQL("SELECT " + ref.matter_sql + " AS matter_id, count(*) AS n FROM {} t WHERE ").format(tname)
                                + own + sql.SQL(" AND ") + held_sql + sql.SQL(" GROUP BY 1"), params).fetchall()
            if rows:
                kept_held[ref.table] = [{"matter_id": r["matter_id"], "rows": r["n"]} for r in rows]
        if ref.table == "generated_artifacts":
            uris += [r["storage_path"] for r in conn.execute(
                sql.SQL("SELECT t.storage_path FROM {} t WHERE ").format(tname) + own, params).fetchall() if r["storage_path"]]
        if ref.table == "feedback_messages":
            uris += [r["screenshot_uri"] for r in conn.execute(
                sql.SQL("SELECT t.screenshot_uri FROM {} t WHERE ").format(tname) + own, params).fetchall() if r["screenshot_uri"]]
        if ref.table == "document_docx_drafts":
            uris += [r["storage_uri"] for r in conn.execute(
                sql.SQL("SELECT t.storage_uri FROM {} t WHERE ").format(tname) + own + sql.SQL(" AND NOT ") + held_sql, params).fetchall()
                if r["storage_uri"]]
        where = own + sql.SQL(" AND NOT ") + held_sql
        if apply:
            n = conn.execute(sql.SQL("DELETE FROM {} t WHERE ").format(tname) + where, params).rowcount
        else:
            n = conn.execute(sql.SQL("SELECT count(*) AS n FROM {} t WHERE ").format(tname) + where, params).fetchone()["n"]
        if n:
            removed[f"{ref.table}" if ref.table not in removed else f"{ref.table}.{ref.column}"] = n
    report = {"removed": removed, "kept_under_legal_hold": kept_held, "revoked": revoked,
              "kept_as_firm_records": kept, "held_matters_checked": len(held),
              "names_in_firm_records": "Names typed into documents, versions and comments stay with those records."}
    return report, uris


def preview(conn, actor: str | None, member_id: str) -> dict[str, Any]:
    """What erasing this person would remove, keep and switch off — nothing is changed."""
    access.require_permission(conn, actor, "users.manage")
    person = _person(conn, member_id)
    report, uris = _plan(conn, member_id, apply=False)
    conn.rollback()
    return {"person": {"member_id": person["member_id"], "name": person["name"]}, **report, "files": len(uris)}


def start(conn, actor: str | None, member_id: str, reason: str) -> dict[str, Any]:
    """Queue an erasure. The caller runs ``run`` (in the background) with the returned id."""
    access.require_permission(conn, actor, "users.manage")
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise PrivacyError(422, "Say why (for the record), for example the person's request and its date")
    if actor == member_id:
        raise PrivacyError(409, "Another administrator must erase your own data")
    person = _person(conn, member_id)
    if person["is_service"]:
        raise PrivacyError(409, "A service account holds no personal data; remove it under Admin → Keys")
    if conn.execute("SELECT 1 FROM member_erasures WHERE member_id = %s AND status = 'done'", (member_id,)).fetchone():
        raise PrivacyError(409, "This person's data has already been erased")
    erasure_id = f"ER-{uuid.uuid4().hex[:12]}"
    try:
        conn.execute("INSERT INTO member_erasures (erasure_id, member_id, requested_by, reason) VALUES (%s, %s, %s, %s)",
                     (erasure_id, member_id, actor, reason[:1000]))
        conn.commit()
    except Exception as exc:  # the unique index: one at a time
        conn.rollback()
        if "uq_member_erasures_active" in str(exc):
            raise PrivacyError(409, "An erasure for this person is already running") from exc
        raise
    audit.record("member.erase_requested", member_id=actor, object_type="member", object_id=member_id,
                 detail={"erasure_id": erasure_id})
    return status(conn, actor, erasure_id)


def run(erasure_id: str, firm_id: str | None) -> None:
    """Carry out a queued erasure in one transaction; then end sign-ins and remove files. Records failure, never raises."""
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    with use_firm(firm_id), connect() as conn:
        job = conn.execute("UPDATE member_erasures SET status = 'running' WHERE erasure_id = %s AND status = 'queued'"
                           " RETURNING member_id, requested_by, reason", (erasure_id,)).fetchone()
        conn.commit()
        if job is None:
            return
        member_id, actor = job["member_id"], job["requested_by"]
        try:
            with conn.transaction():
                report, uris = _plan(conn, member_id, apply=True)
                conn.execute(
                    """UPDATE members SET name = 'Former member ' || member_id, email = NULL, office = NULL, joined_year = NULL,
                              practice_areas = '{}', specializations = '{}', scim_external_id = NULL, active = false,
                              deactivated_at = coalesce(deactivated_at, now()), deactivated_by = coalesce(deactivated_by, %s)
                       WHERE member_id = %s""", (actor, member_id))
                report["person"] = "pseudonymised and deactivated"
                report["files_to_remove"] = len(uris)
                conn.execute("UPDATE member_erasures SET status = 'done', report = %s, finished_at = now() WHERE erasure_id = %s",
                             (json.dumps(report, default=str), erasure_id))
                audit.record_in(conn, "member.erase", member_id=actor, object_type="member", object_id=member_id,
                                detail={"erasure_id": erasure_id, "removed": report["removed"],
                                        "kept_under_legal_hold": {k: len(v) for k, v in report["kept_under_legal_hold"].items()}})
        except Exception as exc:  # noqa: BLE001 - the transaction rolled back; record why
            log.exception("erasure %s failed", erasure_id)
            conn.execute("UPDATE member_erasures SET status = 'failed', error = %s, finished_at = now() WHERE erasure_id = %s",
                         (str(exc)[:1000], erasure_id))
            conn.commit()
            return
    # After the commit: forget cached sign-in answers and remove the files.
    from app.auth import deps

    deps.forget_active(member_id)
    removed = failed = 0
    if uris:
        from app.storage.object_store import get_object_store

        store = get_object_store()
        for uri in uris:
            try:
                store.delete(uri)
                removed += 1
            except Exception:  # noqa: BLE001 - counted in the report
                failed += 1
    with use_firm(firm_id), connect() as conn:
        conn.execute("UPDATE member_erasures SET report = report || %s WHERE erasure_id = %s",
                     (json.dumps({"files_removed": removed, "files_not_removed": failed}), erasure_id))
        conn.commit()


def status(conn, actor: str | None, erasure_id: str) -> dict[str, Any]:
    access.require_permission(conn, actor, "users.manage")
    row = conn.execute("SELECT * FROM member_erasures WHERE erasure_id = %s", (erasure_id,)).fetchone()
    if row is None:
        raise PrivacyError(404, "No such erasure")
    return dict(row)


def listing(conn, actor: str | None) -> list[dict[str, Any]]:
    access.require_permission(conn, actor, "users.manage")
    return [dict(r) for r in conn.execute(
        "SELECT erasure_id, member_id, requested_by, reason, status, created_at, finished_at FROM member_erasures ORDER BY created_at DESC LIMIT 200").fetchall()]
