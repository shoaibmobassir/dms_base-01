"""Signing in to outside systems and bringing their files into matters (plan 26).

Mailboxes have their own module (plan 25: they sync on their own). Everything else on the catalogue that Precentis can
read goes through here: a person connects once (Nango holds the tokens), browses the system's folders as themselves, and
picks files. Each pick is downloaded through Nango and filed through the same path as an upload: the matter must be open
and the person must have edit access at that moment, the upload policy applies, and the file is recorded with where it
came from. Nothing is written back to the outside system.
"""
from __future__ import annotations

import io
import logging
import re
import secrets
from typing import Any

from app import access
from app.audit import events as audit
from app.config import settings
from app.connectors import ConnectorError, catalog, nango
from app.connectors.sources import ADAPTERS

log = logging.getLogger(__name__)

IMPORT_CAP = 25     # files per request


def _new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(6).upper()}"


def _connection(conn, member_id: str | None, connection_id: str, *, connected: bool = True) -> dict:
    row = conn.execute("SELECT * FROM connector_connections WHERE connection_id = %s", (connection_id,)).fetchone()
    if row is None or (member_id is not None and row["member_id"] != member_id):
        raise ConnectorError(404, "No such connection")
    if connected and row["status"] != "connected":
        raise ConnectorError(409, "That connection is not made")
    return dict(row)


# ── the catalogue, with what is ready on this server ─────────────────────────

def catalogue(conn, member_id: str | None) -> dict[str, Any]:
    """Every system on the list, how far Precentis goes with it, and whether this server's Nango has it set up."""
    ready_keys: set[str] | None = None
    available: set[str] = set()
    if nango.configured():
        try:
            listed = nango.integrations()
            ready_keys = {i["unique_key"] for i in listed}
            available = {i["provider"] for i in listed}
        except ConnectorError:
            ready_keys = None
    mine = {r["connector"]: r["n"] for r in conn.execute(
        "SELECT connector, count(*) AS n FROM connector_connections WHERE member_id = %s AND status = 'connected' GROUP BY 1",
        (member_id,)).fetchall()} if member_id else {}
    items = []
    for e in catalog.ENTRIES:
        if ready_keys is None or e.nango_provider is None:
            ready = None if e.use == "elsewhere" else False
        elif e.use == "mail":
            ready = (settings.nango_microsoft_integration if e.key == "outlook" else settings.nango_google_integration) in ready_keys
        else:
            ready = e.nango_provider in available
        items.append({"key": e.key, "label": e.label, "category": e.category, "use": e.use, "blurb": e.blurb, "verified": e.verified,
                      "ready": ready, "needs": list(e.needs), "scopes": e.scopes, "route": e.route,
                      "nango_provider": e.nango_provider, "guide": catalog.nango_provider_doc(e.nango_provider) if e.nango_provider and e.use != "mail" else None,
                      "connected": mine.get(e.key, 0)})
    public = (settings.nango_public_url or settings.nango_url).rstrip("/")
    return {"nango": nango.configured(), "callback_url": f"{public}/oauth/callback" if public else None,
            "categories": [{"key": k, "label": v} for k, v in catalog.CATEGORIES], "items": items}


# ── connecting ───────────────────────────────────────────────────────────────

def start_connection(conn, member_id: str | None, key: str) -> dict[str, Any]:
    if not member_id:
        raise ConnectorError(401, "Sign in to connect an account")
    known = catalog.entry(key)
    if known is None or known.use not in ("browse", "by_id"):
        raise ConnectorError(422, "That system cannot be connected from here yet")
    person = conn.execute("SELECT email FROM members WHERE member_id = %s", (member_id,)).fetchone()
    connection_id = _new_id("CXN")
    session = nango.connect_session(member_id=member_id, email=person["email"] if person else None, provider=key,
                                    connection_ref=connection_id)
    conn.execute("INSERT INTO connector_connections (connection_id, member_id, connector) VALUES (%s, %s, %s)",
                 (connection_id, member_id, key))
    conn.commit()
    audit.record("connector.connect_started", member_id=member_id, object_type="connector_connection", object_id=connection_id,
                 detail={"connector": key})
    return {"connection_id": connection_id, "connector": key, **session}


def handle_webhook(conn, payload: dict[str, Any]) -> dict[str, Any]:
    """Nango's signed notice about one of these connections: creation completes the pending row, a failure marks it."""
    if payload.get("type") != "auth":
        return {"handled": False}
    tags = payload.get("tags") or {}
    nango_id = payload.get("connectionId")
    row = None
    if tags.get("precentis_connection"):
        row = conn.execute("SELECT * FROM connector_connections WHERE connection_id = %s", (tags["precentis_connection"],)).fetchone()
    if row is None and nango_id:
        row = conn.execute("SELECT * FROM connector_connections WHERE nango_connection_id = %s", (nango_id,)).fetchone()
    if row is None:
        return {"handled": False, "reason": "unknown connection"}
    if tags.get("end_user_id") and tags["end_user_id"] != row["member_id"]:
        audit.record("connector.webhook", member_id=None, outcome="denied", object_type="connector_connection",
                     object_id=row["connection_id"], detail={"reason": "end user does not match"})
        return {"handled": False, "reason": "end user does not match"}
    operation, success = payload.get("operation"), bool(payload.get("success"))
    if operation == "creation" and success and nango_id:
        conn.execute("""UPDATE connector_connections SET nango_connection_id = %s, status = 'connected', connected_at = now(), error = NULL
                        WHERE connection_id = %s""", (nango_id, row["connection_id"]))
        conn.commit()
        audit.record("connector.connected", member_id=row["member_id"], object_type="connector_connection",
                     object_id=row["connection_id"], detail={"connector": row["connector"]})
        return {"handled": True, "status": "connected"}
    if not success:
        err = payload.get("error")
        reason = (err.get("description") if isinstance(err, dict) else err) or operation
        conn.execute("UPDATE connector_connections SET status = 'error', error = %s WHERE connection_id = %s",
                     (str(reason)[:500], row["connection_id"]))
        conn.commit()
        audit.record("connector.error", member_id=row["member_id"], outcome="denied", object_type="connector_connection",
                     object_id=row["connection_id"], detail={"operation": operation, "reason": str(reason)[:200]})
        return {"handled": True, "status": "error"}
    return {"handled": False}


def _settle_pending(conn, member_id: str | None) -> None:
    """Ask Nango about this person's recent pending connections, for when its webhook is late, lost, or cannot reach us."""
    if not nango.configured():
        return
    pending = conn.execute(
        """SELECT connection_id FROM connector_connections WHERE member_id = %s AND status = 'pending'
           AND created_at > now() - interval '1 hour' ORDER BY created_at DESC LIMIT 5""", (member_id,)).fetchall()
    for row in pending:
        try:
            made = nango.find_connection(row["connection_id"])
        except ConnectorError:
            return
        nid = made and (made.get("connection_id") or made.get("connectionId"))
        if nid:
            handle_webhook(conn, {"type": "auth", "operation": "creation", "success": True, "connectionId": nid,
                                  "tags": {"end_user_id": member_id, "precentis_connection": row["connection_id"]}})


def my_connections(conn, member_id: str | None) -> list[dict]:
    _settle_pending(conn, member_id)
    rows = conn.execute(
        """SELECT connection_id, connector, status, error, created_at, connected_at FROM connector_connections
           WHERE member_id = %s AND status <> 'disconnected' ORDER BY created_at DESC""", (member_id,)).fetchall()
    out = []
    for r in rows:
        known = catalog.entry(r["connector"])
        out.append({**dict(r), "label": known.label if known else r["connector"], "use": known.use if known else "browse",
                    "searchable": bool(ADAPTERS.get(r["connector"]) and ADAPTERS[r["connector"]].searchable)})
    return out


def disconnect(conn, member_id: str | None, connection_id: str) -> dict:
    row = _connection(conn, member_id, connection_id, connected=False)
    if row["nango_connection_id"]:
        try:
            nango.delete_connection(provider=row["connector"], nango_connection_id=row["nango_connection_id"])
        except ConnectorError as exc:
            log.warning("Nango delete failed for %s: %s", connection_id, exc)
    conn.execute("UPDATE connector_connections SET status = 'disconnected', disconnected_at = now() WHERE connection_id = %s", (connection_id,))
    conn.commit()
    audit.record("connector.disconnected", member_id=member_id, object_type="connector_connection", object_id=connection_id)
    return {"connection_id": connection_id, "status": "disconnected"}


# ── browsing and bringing files in ───────────────────────────────────────────

def browse(conn, member_id: str | None, connection_id: str, folder_id: str | None, query: str | None) -> dict[str, Any]:
    row = _connection(conn, member_id, connection_id)
    adapter = ADAPTERS.get(row["connector"])
    if adapter is None:
        raise ConnectorError(422, "Browsing is not available for that system yet")
    q = (query or "").strip()[:200] or None
    try:
        items = adapter.browse(row["nango_connection_id"], folder_id or None, q)
    except ConnectorError as exc:
        if exc.status == 409:
            conn.execute("UPDATE connector_connections SET status = 'error', error = %s WHERE connection_id = %s", (str(exc)[:500], connection_id))
            conn.commit()
        raise
    return {"connector": row["connector"], "folder_id": folder_id or None, "query": q, "items": items,
            "by_id": row["connector"] == "netdocuments"}


def _file_name(name: str, taken: set[str]) -> str:
    base = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", "_", name).strip(" .") or "file"
    candidate, n = base, 1
    stem, dot, ext = base.rpartition(".")
    while candidate.lower() in taken:
        n += 1
        candidate = f"{stem} ({n}).{ext}" if dot and stem else f"{base} ({n})"
    taken.add(candidate.lower())
    return candidate


def import_items(conn, member_id: str | None, connection_id: str, matter_id: str, item_ids: list[str]) -> dict[str, Any]:
    """Download the chosen files and file them into the matter as this person. Each file gets its own outcome."""
    from app.firm.matters import filing_block
    from app.ingest.upload_batch import create_upload_batch, process_upload_batch
    from app.ingest.upload_policy import UploadRejected

    row = _connection(conn, member_id, connection_id)
    adapter = ADAPTERS.get(row["connector"])
    if adapter is None:
        raise ConnectorError(422, "Bringing files in is not available for that system yet")
    if access.LEVELS.index(access.matter_level(conn, member_id, matter_id)) < access.LEVELS.index("edit"):
        raise ConnectorError(403, "You can bring files only into a matter you can add documents to")
    block = filing_block(conn, matter_id)
    if block:
        raise ConnectorError(409, f"This matter is not taking documents: {block}")
    ids = list(dict.fromkeys(adapter.normalize(i) for i in item_ids if i and i.strip()))
    if not ids:
        raise ConnectorError(422, "Choose at least one file")
    if len(ids) > IMPORT_CAP:
        raise ConnectorError(422, f"Bring in at most {IMPORT_CAP} files at a time")

    outcomes: dict[str, dict] = {}
    files: list[tuple[str, io.BytesIO]] = []
    sources: dict[str, tuple[str, str]] = {}    # stored name -> (outside id, outside name)
    taken: set[str] = set()
    for ref in ids:
        had = conn.execute(
            """SELECT i.document_id FROM connector_imports i JOIN documents d ON d.document_id = i.document_id
               WHERE i.matter_id = %s AND i.connector = %s AND i.source_ref = %s""", (matter_id, row["connector"], ref)).fetchone()
        if had:
            outcomes[ref] = {"id": ref, "outcome": "already_imported", "document_id": had["document_id"]}
            continue
        try:
            name, data = adapter.fetch(row["nango_connection_id"], ref)
        except ConnectorError as exc:
            if exc.status == 409:
                conn.execute("UPDATE connector_connections SET status = 'error', error = %s WHERE connection_id = %s", (str(exc)[:500], connection_id))
                conn.commit()
            outcomes[ref] = {"id": ref, "outcome": "failed", "message": str(exc)}
            continue
        if not data:
            outcomes[ref] = {"id": ref, "outcome": "failed", "message": f"{name} is empty"}
            continue
        stored = _file_name(name, taken)
        files.append((stored, io.BytesIO(data)))
        sources[stored] = (ref, name)

    if files:
        try:
            batch = create_upload_batch(matter_id=matter_id, files=files, created_by=member_id, profile={"connector": row["connector"]})
            process_upload_batch(batch["batch_id"], created_by=member_id)
            results = {r["relative_path"]: r for r in conn.execute(
                "SELECT relative_path, status, document_id, error FROM upload_batch_files WHERE batch_id = %s", (batch["batch_id"],)).fetchall()}
        except (UploadRejected, ValueError) as exc:
            results = {}
            for stored, (ref, _name) in sources.items():
                outcomes[ref] = {"id": ref, "outcome": "refused", "message": str(exc)}
        for stored, (ref, name) in sources.items():
            if ref in outcomes:
                continue
            res = results.get(stored)
            if res and res["document_id"] and res["status"] in ("indexed", "skipped"):
                conn.execute(
                    """INSERT INTO connector_imports (import_id, matter_id, connector, source_ref, source_name, document_id, imported_by)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)
                       ON CONFLICT (matter_id, connector, source_ref) DO UPDATE SET document_id = EXCLUDED.document_id,
                           imported_by = EXCLUDED.imported_by, imported_at = now()""",
                    (_new_id("IMP"), matter_id, row["connector"], ref, name[:300], res["document_id"], member_id))
                outcomes[ref] = {"id": ref, "outcome": "imported", "name": name, "document_id": res["document_id"]}
            else:
                outcomes[ref] = {"id": ref, "outcome": "refused", "name": name, "message": (res or {}).get("error") or "The file was not accepted"}
        conn.commit()

    done = [o for o in outcomes.values() if o["outcome"] == "imported"]
    audit.record("connector.imported", member_id=member_id, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"connector": row["connector"], "connection_id": connection_id, "imported": len(done), "asked": len(ids)})
    return {"matter_id": matter_id, "items": [outcomes[i] for i in ids if i in outcomes], "imported": len(done)}
