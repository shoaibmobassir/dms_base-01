"""Mailboxes, folders linked to matters, and the sync that files what arrives (plan 25, part B).

The shape follows what lawyers already do in Outlook: make a folder for a matter, drag mail into it. A person connects
their mailbox once (through Nango), links a folder or a Gmail label to a matter they can add documents to, and from
then on every message that lands there is filed into the matter as that person:

- through the same path as an upload or the filing address (``app.mail.inbound._file_into``): the matter must be open,
  the person must still have edit access *at the moment of filing* (a wall raised later stops the link), the message is
  filed once per matter by its Message-ID, attachments are filed beside it;
- the message is marked in the mailbox ("Filed in Precentis": an Outlook category, a Gmail label), the way the
  vendors' green tick works, and nothing is ever deleted from the mailbox;
- each provider message is fetched once per link (``mail_synced_messages``).
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import threading
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse

from app import access
from app.audit import events as audit
from app.config import settings
from app.connectors import ConnectorError, nango
from app.db.connection import connect

log = logging.getLogger(__name__)

FILED_MARK = "Filed in Precentis"
PROVIDERS = ("microsoft", "google")
# What each outcome means for the link; "retry" outcomes are not remembered, so the message is tried again later.
TERMINAL = ("filed", "already_filed", "unreadable", "refused")
RETRY = ("no_access", "matter_not_open")


def _new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(6).upper()}"


def _connection(conn, member_id: str | None, connection_id: str, *, connected: bool = True) -> dict:
    row = conn.execute("SELECT * FROM mail_connections WHERE connection_id = %s", (connection_id,)).fetchone()
    if row is None or (member_id is not None and row["member_id"] != member_id):
        raise ConnectorError(404, "No such mailbox connection")
    if connected and row["status"] != "connected":
        raise ConnectorError(409, "That mailbox is not connected")
    return dict(row)


# ── connecting a mailbox ─────────────────────────────────────────────────────

def start_connection(conn, member_id: str | None, provider: str) -> dict[str, Any]:
    """A pending connection and the Nango link to open; the connection is made when Nango's webhook says so."""
    if not member_id:
        raise ConnectorError(401, "Sign in to connect a mailbox")
    if provider not in PROVIDERS:
        raise ConnectorError(422, "provider must be microsoft or google")
    person = conn.execute("SELECT email FROM members WHERE member_id = %s", (member_id,)).fetchone()
    connection_id = _new_id("MCN")
    session = nango.connect_session(member_id=member_id, email=person["email"] if person else None, provider=provider,
                                    connection_ref=connection_id)
    conn.execute("INSERT INTO mail_connections (connection_id, member_id, provider) VALUES (%s, %s, %s)",
                 (connection_id, member_id, provider))
    conn.commit()
    audit.record("mailbox.connect_started", member_id=member_id, object_type="mail_connection", object_id=connection_id,
                 detail={"provider": provider})
    return {"connection_id": connection_id, "provider": provider, **session}


def _mailbox_address(provider: str, nango_connection_id: str) -> str | None:
    try:
        if provider == "microsoft":
            me = nango.proxy("GET", "/v1.0/me", provider=provider, nango_connection_id=nango_connection_id,
                             params={"$select": "mail,userPrincipalName"})
            return (me.get("mail") or me.get("userPrincipalName") or "").lower() or None
        profile = nango.proxy("GET", "/gmail/v1/users/me/profile", provider=provider, nango_connection_id=nango_connection_id)
        return (profile.get("emailAddress") or "").lower() or None
    except ConnectorError:
        return None


def handle_webhook(conn, payload: dict[str, Any]) -> dict[str, Any]:
    """Nango's notice about a connection (already signature-checked). Creation completes our pending row;
    a failed refresh marks the mailbox as needing to be connected again."""
    if payload.get("type") != "auth":
        return {"handled": False}
    tags = payload.get("tags") or {}
    nango_id = payload.get("connectionId")
    ref = tags.get("precentis_connection")
    row = None
    if ref:
        row = conn.execute("SELECT * FROM mail_connections WHERE connection_id = %s", (ref,)).fetchone()
    if row is None and nango_id:
        row = conn.execute("SELECT * FROM mail_connections WHERE nango_connection_id = %s", (nango_id,)).fetchone()
    if row is None:
        return {"handled": False, "reason": "unknown connection"}
    if tags.get("end_user_id") and tags["end_user_id"] != row["member_id"]:
        # The notice must be about the person who started the connection.
        audit.record("mailbox.webhook", member_id=None, outcome="denied", object_type="mail_connection",
                     object_id=row["connection_id"], detail={"reason": "end user does not match"})
        return {"handled": False, "reason": "end user does not match"}
    operation, success = payload.get("operation"), bool(payload.get("success"))
    if operation == "creation" and success and nango_id:
        address = _mailbox_address(row["provider"], nango_id)
        conn.execute(
            """UPDATE mail_connections SET nango_connection_id = %s, status = 'connected', connected_at = now(), error = NULL,
                      mailbox_address = coalesce(%s, mailbox_address) WHERE connection_id = %s""",
            (nango_id, address, row["connection_id"]))
        conn.commit()
        audit.record("mailbox.connected", member_id=row["member_id"], object_type="mail_connection",
                     object_id=row["connection_id"], detail={"provider": row["provider"], "mailbox": address})
        return {"handled": True, "status": "connected"}
    if not success:
        reason = ((payload.get("error") or {}).get("description") if isinstance(payload.get("error"), dict) else payload.get("error")) or operation
        conn.execute("UPDATE mail_connections SET status = 'error', error = %s WHERE connection_id = %s",
                     (str(reason)[:500], row["connection_id"]))
        conn.commit()
        audit.record("mailbox.error", member_id=row["member_id"], outcome="denied", object_type="mail_connection",
                     object_id=row["connection_id"], detail={"operation": operation, "reason": str(reason)[:200]})
        return {"handled": True, "status": "error"}
    return {"handled": False}


def _settle_pending(conn, member_id: str | None) -> None:
    """Ask Nango about this person's recent pending connections (the webhook may be late, lost, or unable to reach
    us), and complete the ones it has made, exactly as the webhook would."""
    if not nango.configured():
        return
    pending = conn.execute(
        """SELECT connection_id FROM mail_connections WHERE member_id = %s AND status = 'pending'
           AND created_at > now() - interval '1 hour' ORDER BY created_at DESC LIMIT 5""", (member_id,)).fetchall()
    for row in pending:
        try:
            made = nango.find_connection(row["connection_id"])
        except ConnectorError:
            return
        if made and (made.get("connection_id") or made.get("connectionId")):
            handle_webhook(conn, {"type": "auth", "operation": "creation", "success": True,
                                  "connectionId": made.get("connection_id") or made.get("connectionId"),
                                  "tags": {"end_user_id": member_id, "precentis_connection": row["connection_id"]}})


def my_connections(conn, member_id: str | None) -> list[dict]:
    _settle_pending(conn, member_id)
    rows = conn.execute(
        """SELECT c.connection_id, c.provider, c.mailbox_address, c.status, c.error, c.created_at, c.connected_at,
                  (SELECT count(*) FROM mail_folder_links l WHERE l.connection_id = c.connection_id AND l.active) AS links
           FROM mail_connections c WHERE c.member_id = %s AND c.status <> 'disconnected' ORDER BY c.created_at DESC""",
        (member_id,)).fetchall()
    return [dict(r) for r in rows]


def disconnect(conn, member_id: str | None, connection_id: str) -> dict:
    row = _connection(conn, member_id, connection_id, connected=False)
    if row["nango_connection_id"]:
        try:
            nango.delete_connection(provider=row["provider"], nango_connection_id=row["nango_connection_id"])
        except ConnectorError as exc:
            log.warning("Nango delete failed for %s: %s", connection_id, exc)
    conn.execute("UPDATE mail_folder_links SET active = false, ended_at = now() WHERE connection_id = %s AND active", (connection_id,))
    conn.execute("UPDATE mail_connections SET status = 'disconnected', disconnected_at = now() WHERE connection_id = %s", (connection_id,))
    conn.commit()
    audit.record("mailbox.disconnected", member_id=member_id, object_type="mail_connection", object_id=connection_id)
    return {"connection_id": connection_id, "status": "disconnected"}


# ── folders and links ────────────────────────────────────────────────────────

def folders(conn, member_id: str | None, connection_id: str) -> list[dict]:
    """The mailbox's folders (Outlook, two levels) or labels (Gmail), to choose one to link."""
    row = _connection(conn, member_id, connection_id)
    nid, provider = row["nango_connection_id"], row["provider"]
    if provider == "microsoft":
        top = nango.proxy("GET", "/v1.0/me/mailFolders", provider=provider, nango_connection_id=nid,
                          params={"$top": "100", "$select": "id,displayName,childFolderCount,totalItemCount"}).get("value", [])
        out = []
        for f in top:
            out.append({"id": f["id"], "name": f["displayName"], "path": f["displayName"], "count": f.get("totalItemCount")})
            if f.get("childFolderCount"):
                kids = nango.proxy("GET", f"/v1.0/me/mailFolders/{f['id']}/childFolders", provider=provider, nango_connection_id=nid,
                                   params={"$top": "100", "$select": "id,displayName,totalItemCount"}).get("value", [])
                out += [{"id": k["id"], "name": k["displayName"], "path": f"{f['displayName']} / {k['displayName']}",
                         "count": k.get("totalItemCount")} for k in kids]
        return out
    labels = nango.proxy("GET", "/gmail/v1/users/me/labels", provider=provider, nango_connection_id=nid).get("labels", [])
    keep = [lb for lb in labels if lb.get("type") == "user" or lb.get("id") in ("INBOX", "SENT")]
    keep = [lb for lb in keep if lb.get("name") != FILED_MARK]
    return [{"id": lb["id"], "name": lb["name"], "path": lb["name"].replace("/", " / "), "count": None}
            for lb in sorted(keep, key=lambda lb: lb["name"].lower())]


def link_folder(conn, member_id: str | None, connection_id: str, folder_id: str, folder_name: str, matter_id: str) -> dict:
    from app.firm.matters import filing_block

    row = _connection(conn, member_id, connection_id)
    if access.LEVELS.index(access.matter_level(conn, member_id, matter_id)) < access.LEVELS.index("edit"):
        raise ConnectorError(403, "You can link a folder only to a matter you can add documents to")
    block = filing_block(conn, matter_id)
    if block:
        raise ConnectorError(409, f"This matter is not taking documents: {block}")
    taken = conn.execute("SELECT link_id, matter_id FROM mail_folder_links WHERE connection_id = %s AND folder_id = %s AND active",
                         (connection_id, folder_id)).fetchone()
    if taken:
        raise ConnectorError(409, "That folder is already linked to a matter")
    link_id = _new_id("MFL")
    conn.execute(
        """INSERT INTO mail_folder_links (link_id, connection_id, folder_id, folder_name, matter_id, created_by)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (link_id, connection_id, folder_id, folder_name.strip()[:300] or folder_id, matter_id, row["member_id"]))
    conn.commit()
    audit.record("mailbox.folder_linked", member_id=member_id, object_type="matter", object_id=matter_id, matter_id=matter_id,
                 detail={"link_id": link_id, "folder": folder_name, "provider": row["provider"]})
    return link(conn, member_id, link_id)


def link(conn, member_id: str | None, link_id: str) -> dict:
    row = conn.execute(
        """SELECT l.link_id, l.folder_id, l.folder_name, l.matter_id, l.created_by, m.name AS created_by_name, l.active,
                  l.last_synced_at, l.last_error, l.filed_count, l.created_at, c.provider, c.mailbox_address, c.status AS connection_status
           FROM mail_folder_links l JOIN mail_connections c USING (connection_id) JOIN members m ON m.member_id = l.created_by
           WHERE l.link_id = %s""", (link_id,)).fetchone()
    if row is None or access.matter_level(conn, member_id, row["matter_id"]) == "none":
        raise ConnectorError(404, "No such folder link")
    out = dict(row)
    out["mine"] = row["created_by"] == member_id
    return out


def matter_links(conn, member_id: str | None, matter_id: str) -> list[dict]:
    if access.matter_level(conn, member_id, matter_id) == "none":
        raise ConnectorError(404, "Matter not found")
    ids = [r["link_id"] for r in conn.execute(
        "SELECT link_id FROM mail_folder_links WHERE matter_id = %s AND active ORDER BY created_at", (matter_id,)).fetchall()]
    return [link(conn, member_id, i) for i in ids]


def unlink(conn, member_id: str | None, link_id: str) -> dict:
    current = link(conn, member_id, link_id)
    if not current["mine"] and access.matter_level(conn, member_id, current["matter_id"]) != "manage":
        raise ConnectorError(403, "Only the person who linked the folder, or the matter's managers, can unlink it")
    conn.execute("UPDATE mail_folder_links SET active = false, ended_at = now() WHERE link_id = %s", (link_id,))
    conn.commit()
    audit.record("mailbox.folder_unlinked", member_id=member_id, object_type="matter", object_id=current["matter_id"],
                 matter_id=current["matter_id"], detail={"link_id": link_id, "folder": current["folder_name"]})
    return {"link_id": link_id, "active": False}


# ── sync ─────────────────────────────────────────────────────────────────────

def _relative(url: str) -> tuple[str, dict[str, str]]:
    """Graph returns absolute next/delta links; the proxy wants the path and the query separately."""
    parts = urlparse(url)
    return parts.path, dict(parse_qsl(parts.query, keep_blank_values=True))


def _seen(conn, link_id: str, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    return {r["provider_message_id"] for r in conn.execute(
        "SELECT provider_message_id FROM mail_synced_messages WHERE link_id = %s AND provider_message_id = ANY(%s)",
        (link_id, ids)).fetchall()}


def _file(conn, row: dict, raw: bytes) -> tuple[str, str | None]:
    """File one message's MIME source into the link's matter as the person who linked it."""
    from app.mail.inbound import _file_into
    from app.mail.parse import parse_eml

    try:
        message = parse_eml(raw)
    except Exception:  # noqa: BLE001
        return "unreadable", None
    from app.mail import filing

    already = filing.already_filed(conn, row["matter_id"], message)
    document_id, reason = _file_into(conn, row["matter_id"], row["created_by"], message, raw, "sync")
    if document_id:
        if not already:
            audit.record("email.filed", member_id=row["created_by"], object_type="document", object_id=document_id,
                         matter_id=row["matter_id"], detail={"via": "mailbox", "link_id": row["link_id"], "message_id": message.message_id})
        return ("already_filed" if already else "filed"), document_id
    return reason or "refused", None


def _mark_microsoft(nid: str, message: dict) -> None:
    categories = list(message.get("categories") or [])
    if FILED_MARK in categories:
        return
    try:
        nango.proxy("PATCH", f"/v1.0/me/messages/{message['id']}", provider="microsoft", nango_connection_id=nid,
                    json={"categories": [*categories, FILED_MARK]})
    except ConnectorError as exc:  # marking is a courtesy; filing already happened
        log.info("could not mark message filed: %s", exc)


_gmail_labels: dict[str, str] = {}


def _gmail_filed_label(nid: str) -> str | None:
    if nid in _gmail_labels:
        return _gmail_labels[nid]
    try:
        labels = nango.proxy("GET", "/gmail/v1/users/me/labels", provider="google", nango_connection_id=nid).get("labels", [])
        found = next((lb["id"] for lb in labels if lb.get("name") == FILED_MARK), None)
        if not found:
            found = nango.proxy("POST", "/gmail/v1/users/me/labels", provider="google", nango_connection_id=nid,
                                json={"name": FILED_MARK, "labelListVisibility": "labelShow", "messageListVisibility": "show"})["id"]
    except (ConnectorError, KeyError) as exc:
        log.info("could not find or make the Gmail label: %s", exc)
        return None
    _gmail_labels[nid] = found
    return found


def _record(conn, link_id: str, provider_id: str, outcome: str, document_id: str | None) -> None:
    conn.execute(
        """INSERT INTO mail_synced_messages (link_id, provider_message_id, document_id, outcome) VALUES (%s, %s, %s, %s)
           ON CONFLICT (link_id, provider_message_id) DO NOTHING""", (link_id, provider_id, document_id, outcome))


def _sync_microsoft(conn, row: dict, nid: str) -> dict[str, int]:
    counts = {"filed": 0, "already_filed": 0, "skipped": 0, "held": 0}
    if row["cursor"]:
        path, params = _relative(row["cursor"])
    else:
        path = f"/v1.0/me/mailFolders/{row['folder_id']}/messages/delta"
        params = {"$select": "id,internetMessageId,subject,categories", "$top": str(settings.mail_sync_batch)}
    handled = 0
    cursor = row["cursor"]
    while True:
        page = nango.proxy("GET", path, provider="microsoft", nango_connection_id=nid, params=params)
        items = [m for m in page.get("value", []) if "@removed" not in m]
        seen = _seen(conn, row["link_id"], [m["id"] for m in items])
        stop = False
        for m in items:
            if m["id"] in seen:
                counts["skipped"] += 1
                continue
            raw = nango.proxy("GET", f"/v1.0/me/messages/{m['id']}/$value", provider="microsoft", nango_connection_id=nid, raw=True)
            outcome, document_id = _file(conn, row, raw)
            if outcome in RETRY:
                counts["held"] += 1
                row["last_error"] = outcome
                stop = True  # the matter or the person's access changed: try this page again next round
                break
            _record(conn, row["link_id"], m["id"], outcome, document_id)
            conn.commit()
            counts["filed" if outcome == "filed" else "already_filed" if outcome == "already_filed" else "skipped"] += 1
            if outcome in ("filed", "already_filed"):
                _mark_microsoft(nid, m)
            handled += 1
        if stop:
            break
        nxt, delta = page.get("@odata.nextLink"), page.get("@odata.deltaLink")
        if delta:
            cursor = delta
            break
        if not nxt:
            break
        cursor = nxt  # resume here if the round ends early
        path, params = _relative(nxt)
        if handled >= settings.mail_sync_batch:
            break
    row["cursor"] = cursor
    return counts


def _sync_google(conn, row: dict, nid: str) -> dict[str, int]:
    """Gmail: the label's messages, newest first, a page per round; seen ones are skipped. While the first pass
    through an older label is unfinished, the page token is kept as the cursor."""
    counts = {"filed": 0, "already_filed": 0, "skipped": 0, "held": 0}
    params = {"labelIds": row["folder_id"], "maxResults": str(settings.mail_sync_batch)}
    if row["cursor"] and row["cursor"].startswith("page:"):
        params["pageToken"] = row["cursor"][5:]
    page = nango.proxy("GET", "/gmail/v1/users/me/messages", provider="google", nango_connection_id=nid, params=params)
    items = page.get("messages", [])
    seen = _seen(conn, row["link_id"], [m["id"] for m in items])
    label = None
    for m in items:
        if m["id"] in seen:
            counts["skipped"] += 1
            continue
        full = nango.proxy("GET", f"/gmail/v1/users/me/messages/{m['id']}", provider="google", nango_connection_id=nid,
                           params={"format": "raw"})
        raw = base64.urlsafe_b64decode(full.get("raw", "") + "=" * (-len(full.get("raw", "")) % 4))
        outcome, document_id = _file(conn, row, raw)
        if outcome in RETRY:
            counts["held"] += 1
            row["last_error"] = outcome
            return counts
        _record(conn, row["link_id"], m["id"], outcome, document_id)
        conn.commit()
        counts["filed" if outcome == "filed" else "already_filed" if outcome == "already_filed" else "skipped"] += 1
        if outcome in ("filed", "already_filed"):
            label = label or _gmail_filed_label(nid)
            if label:
                try:
                    nango.proxy("POST", f"/gmail/v1/users/me/messages/{m['id']}/modify", provider="google",
                                nango_connection_id=nid, json={"addLabelIds": [label]})
                except ConnectorError as exc:
                    log.info("could not label message filed: %s", exc)
    token = page.get("nextPageToken")
    row["cursor"] = f"page:{token}" if token else "recent"
    return counts


def sync_link(link_id: str) -> dict[str, Any]:
    """One round for one link. Each link runs in its own transaction; a failure is kept on the link, not raised."""
    with connect() as conn:
        row = conn.execute(
            """SELECT l.*, c.provider, c.nango_connection_id, c.status AS connection_status, c.member_id AS owner
               FROM mail_folder_links l JOIN mail_connections c USING (connection_id) WHERE l.link_id = %s""",
            (link_id,)).fetchone()
        if row is None or not row["active"]:
            return {"link_id": link_id, "skipped": "inactive"}
        row = dict(row)
        if row["connection_status"] != "connected" or not row["nango_connection_id"]:
            return {"link_id": link_id, "skipped": "mailbox not connected"}
        row["last_error"] = None
        try:
            sync = _sync_microsoft if row["provider"] == "microsoft" else _sync_google
            counts = sync(conn, row, row["nango_connection_id"])
        except ConnectorError as exc:
            conn.rollback()
            conn.execute("UPDATE mail_folder_links SET last_error = %s, last_synced_at = now() WHERE link_id = %s", (str(exc)[:500], link_id))
            if exc.status in (401, 403, 409):
                conn.execute("UPDATE mail_connections SET status = 'error', error = %s WHERE connection_id = %s",
                             (str(exc)[:500], row["connection_id"]))
            conn.commit()
            return {"link_id": link_id, "error": str(exc)}
        explain = {"no_access": f"{row['created_by']} can no longer add documents to this matter",
                   "matter_not_open": "The matter is not open, so nothing is being filed"}
        conn.execute(
            """UPDATE mail_folder_links SET cursor = %s, last_synced_at = now(), last_error = %s,
                      filed_count = filed_count + %s WHERE link_id = %s""",
            (row["cursor"], explain.get(row["last_error"] or "", row["last_error"]), counts["filed"], link_id))
        conn.commit()
    return {"link_id": link_id, **counts}


def sync_now(conn, member_id: str | None, link_id: str) -> dict[str, Any]:
    current = link(conn, member_id, link_id)
    if access.LEVELS.index(access.matter_level(conn, member_id, current["matter_id"])) < access.LEVELS.index("edit"):
        raise ConnectorError(403, "You need to be able to add documents to this matter")
    return sync_link(link_id)


def sync_all() -> list[dict]:
    with connect() as conn:
        ids = [r["link_id"] for r in conn.execute(
            """SELECT l.link_id FROM mail_folder_links l JOIN mail_connections c USING (connection_id)
               WHERE l.active AND c.status = 'connected' ORDER BY l.last_synced_at NULLS FIRST""").fetchall()]
    return [sync_link(i) for i in ids]


_stop = threading.Event()


def _loop() -> None:
    while not _stop.wait(max(30, settings.mail_sync_interval_seconds)):
        try:
            from app.db.firm_context import for_each_firm

            for_each_firm(sync_all)  # one firm at a time, under that firm's row-level security
        except Exception:  # noqa: BLE001 — a bad round must not end the loop
            log.exception("mailbox sync round failed")


def start() -> None:
    """Run the sync in the background when mailbox sync is switched on and Nango is set up."""
    if settings.feature_mail_sync and nango.configured():
        threading.Thread(target=_loop, name="mailbox-sync", daemon=True).start()


# ── the firm's IT administrator approving the app (blocker 1 in plan 25) ─────

def consent_status(conn) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for provider in PROVIDERS:
        row = conn.execute(
            """SELECT c.status, c.tenant_id, c.decided_at, c.requested_at, m.name AS requested_by, c.detail
               FROM integration_consents c LEFT JOIN members m ON m.member_id = c.requested_by
               WHERE c.provider = %s ORDER BY (c.status = 'granted') DESC, coalesce(c.decided_at, c.requested_at) DESC LIMIT 1""",
            (provider,)).fetchone()
        out[provider] = dict(row) if row else {"status": "not_requested"}
    out["microsoft_ready"] = bool(settings.microsoft_client_id and settings.microsoft_consent_redirect_uri)
    out["nango_ready"] = nango.configured()
    return out


def microsoft_consent_url(conn, member_id: str | None) -> dict[str, str]:
    """The link the firm's Microsoft 365 administrator opens once to approve the app for everyone in the tenant."""
    access.require_permission(conn, member_id, "integrations.manage")
    if not (settings.microsoft_client_id and settings.microsoft_consent_redirect_uri):
        raise ConnectorError(503, "Set MICROSOFT_CLIENT_ID and MICROSOFT_CONSENT_REDIRECT_URI first")
    state = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO integration_consents (consent_id, provider, state_hash, requested_by) VALUES (%s, 'microsoft', %s, %s)",
        (_new_id("CNS"), hashlib.sha256(state.encode()).hexdigest(), member_id))
    conn.commit()
    tenant = settings.oidc_tenant_id or "organizations"
    query = urlencode({"client_id": settings.microsoft_client_id, "scope": "https://graph.microsoft.com/.default",
                       "redirect_uri": settings.microsoft_consent_redirect_uri, "state": state})
    audit.record("integration.consent_requested", member_id=member_id, detail={"provider": "microsoft", "tenant": tenant})
    return {"url": f"https://login.microsoftonline.com/{tenant}/v2.0/adminconsent?{query}"}


def microsoft_consent_returned(conn, params: dict[str, str]) -> str:
    """Microsoft sends the administrator back here. Returns where to send the browser next."""
    state = params.get("state") or ""
    row = conn.execute(
        "SELECT consent_id, requested_by FROM integration_consents WHERE state_hash = %s AND status = 'requested'",
        (hashlib.sha256(state.encode()).hexdigest(),)).fetchone()
    if row is None:
        return "/ui/admin?section=integrations&consent=unknown"
    granted = (params.get("admin_consent") or "").lower() == "true" and not params.get("error")
    conn.execute(
        """UPDATE integration_consents SET status = %s, tenant_id = %s, decided_at = now(), state_hash = NULL,
                  detail = %s::jsonb WHERE consent_id = %s""",
        ("granted" if granted else "refused", params.get("tenant"),
         json.dumps({k: params.get(k) for k in ("error", "error_description", "scope") if params.get(k)}),
         row["consent_id"]))
    conn.commit()
    audit.record("integration.consent_" + ("granted" if granted else "refused"), member_id=row["requested_by"],
                 detail={"provider": "microsoft", "tenant": params.get("tenant"), "error": params.get("error")})
    return f"/ui/admin?section=integrations&consent={'granted' if granted else 'refused'}"


def google_trusted(conn, member_id: str | None, domain: str) -> dict[str, Any]:
    """Google has no consent link to follow back: the Workspace administrator trusts the app in the Admin console
    (Security → API controls → App access control) and Precentis records that it was done, by whom and when."""
    access.require_permission(conn, member_id, "integrations.manage")
    domain = domain.strip().lower()
    if not domain or "." not in domain:
        raise ConnectorError(422, "Give the firm's Google Workspace domain, e.g. firm.example")
    conn.execute(
        """INSERT INTO integration_consents (consent_id, provider, tenant_id, status, requested_by, decided_at, detail)
           VALUES (%s, 'google', %s, 'granted', %s, %s, '{"recorded": "by hand"}'::jsonb)""",
        (_new_id("CNS"), domain, member_id, datetime.now(UTC)))
    conn.commit()
    audit.record("integration.consent_granted", member_id=member_id, detail={"provider": "google", "domain": domain})
    return consent_status(conn)
