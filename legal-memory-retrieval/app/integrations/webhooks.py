"""Webhooks: tell another system when something happens here (plan 23, pile 2).

The source is the audit trail. Every change in the product already writes one entry there, in one order,
so an announcer that reads the trail from where it last stopped misses nothing and announces nothing twice.

- An **endpoint** is an address an administrator registers, with the events it wants (exact names such as
  ``matter.create``, or a group such as ``document.*``) and a secret.
- A **delivery** is one event for one endpoint: an HTTPS POST of a small JSON body, signed with the
  endpoint's secret so the receiver can tell it is from us and has not been altered.
- A delivery that fails is tried again, further apart each time, for about a day; then it is marked dead
  and can be sent again by hand. An endpoint that keeps failing is paused and says why. While it is paused
  (by that, or by a person) what happens is kept for it for a week and sent when it is switched back on.

What is sent is deliberately thin: what happened, to which record, when, by whom. The receiver reads the
record itself through the API under its own key, so access rules apply there too. An endpoint can ask for the
audit entry's detail as well (titles, reasons); that is a choice the administrator makes per endpoint.

Signatures (plan 35 C6, owner decision R4): every delivery carries the Standard Webhooks headers — ``webhook-id`` (the
same on every retry), ``webhook-timestamp`` and ``webhook-signature`` (``v1,<base64 HMAC-SHA256 of id.timestamp.body>``,
two of them, space-separated, while a replaced secret is still honoured) — and, for one released version, the older
``X-Precentis-Signature`` beside them (``WEBHOOKS_LEGACY_SIGNATURE``). ``verify`` is the receiver's side, for our tests
and the documentation. Implemented from the Standard Webhooks specification's text; no signing library.

Things people read or ask (document views, searches, questions and answers, sign-ins) are never announced.
Addresses on private networks are refused, so an endpoint cannot be pointed at the firm's own servers.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import logging
import secrets
import socket
import ssl
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from app import access
from app.audit import events as audit
from app.config import settings
from app.db.connection import connect

log = logging.getLogger(__name__)

PERMISSION = "integrations.manage"
# What an endpoint may subscribe to: (group, what it covers). A group "x" is written "x.*".
GROUPS: tuple[tuple[str, str], ...] = (
    ("matter", "Matters: opened, changed, closed, reopened, deleted, team and notes"),
    ("client", "Clients: added, changed, merged, contacts"),
    ("document", "Documents: versions, check-out and check-in, moves, profile, sharing inside the firm"),
    ("upload", "Uploads: files added and indexed"),
    ("email", "Email: filed, held for a person, discarded"),
    ("access", "Access: grants, screens, walls, hand-overs"),
    ("records", "Records: holds, retention, declared records, disposal"),
    ("share", "Sharing outside the firm: links made, used and withdrawn"),
    ("person", "People: added, deactivated, reactivated"),
    ("deadline", "Court deadlines"),
    ("conflict", "Conflict checks and their decisions"),
)
_GROUP_KEYS = {g for g, _ in GROUPS}
# Never announced, whatever an endpoint asks for: these are people reading and asking, not changes to the record.
PRIVATE_PREFIXES = ("auth.", "chat.", "audit.", "admin.", "calendar.feed.", "tabular.", "playbook.", "mcp.", "retrieval", "ask")
PRIVATE_ACTIONS = {"document.view", "document.download", "document.download.zip", "document.privileged_read", "share.download",
                   "access.report", "records.export", "export.bundle", "import.archive.plan", "agent.proposal.provenance"}
RETRY_AFTER = (30, 120, 600, 3600, 6 * 3600, 18 * 3600)   # seconds before attempts 2, 3, ... ; then dead
PAUSE_AFTER = 25                                           # consecutive failures before an endpoint is paused
TIMEOUT = 8
MAX_ENDPOINTS = 20


class WebhookError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _may(conn, actor: str | None) -> None:
    if not access.has_permission(conn, actor, PERMISSION):
        raise WebhookError(403, f"Requires {PERMISSION}")


def announced(action: str) -> bool:
    return bool(action) and action not in PRIVATE_ACTIONS and not action.startswith(PRIVATE_PREFIXES)


def matches(patterns: list[str], action: str) -> bool:
    return any(p == "*" or p == action or (p.endswith(".*") and action.startswith(p[:-1])) for p in patterns)


# ── where a delivery may go ──────────────────────────────────────────────────

def _addresses(url: str) -> tuple[str, int, str, bool, list[str]]:
    """Host, port, path, whether TLS, and the addresses the host resolves to. Refuses what must not be called."""
    parts = urlsplit((url or "").strip())
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise WebhookError(422, "The address must start with https://")
    if parts.username or parts.password:
        raise WebhookError(422, "Do not put a user name or password in the address; the delivery is signed instead")
    secure = parts.scheme == "https"
    if not secure and not settings.webhooks_allow_private:
        raise WebhookError(422, "The address must start with https://")
    port = parts.port or (443 if secure else 80)
    try:
        found = sorted({info[4][0] for info in socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)})
    except (socket.gaierror, UnicodeError) as exc:
        raise WebhookError(422, f"{parts.hostname} could not be found") from exc
    if not settings.webhooks_allow_private:
        for ip in found:
            a = ipaddress.ip_address(ip.split("%")[0])
            if a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_multicast or a.is_unspecified:
                raise WebhookError(422, "That address is on a private network; a webhook goes to a public HTTPS address")
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return parts.hostname, port, path, secure, found


class _Pinned(http.client.HTTPSConnection):
    """An HTTPS connection to an address already checked, still verified against the host's own certificate.
    (Looking the name up again at connect time could give a different, unchecked address.)"""

    def __init__(self, host: str, ip: str, port: int, timeout: float):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self) -> None:
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _PinnedPlain(http.client.HTTPConnection):
    def __init__(self, host: str, ip: str, port: int, timeout: float):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


def sign(secret: str, stamp: int, body: bytes) -> str:
    """The older signature (X-Precentis-Signature), kept for one released version."""
    return hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()


# Secrets at rest (plan 35 F3): the signing secret must be recoverable to sign, so it is encrypted with the key vault
# (AES-256-GCM) rather than hashed. A stored value starting with SEALED is a ciphertext; anything else is a secret
# saved before this change, still read as it is until ``seal_existing`` rewrites it.
SEALED = "enc:v1:"


def seal(secret: str | None) -> str | None:
    from app.auth.key_vault import get_key_vault

    if not secret or secret.startswith(SEALED):
        return secret
    return SEALED + get_key_vault().encrypt_key(secret)


def unseal(stored: str | None) -> str | None:
    from app.auth.key_vault import get_key_vault

    if not stored or not stored.startswith(SEALED):
        return stored
    return get_key_vault().decrypt_key(stored[len(SEALED):])


def seal_existing() -> int:
    """Encrypt any secret still stored in the clear (endpoints made before plan 35 F3). Idempotent; run per firm."""
    with connect() as conn:
        rows = conn.execute(f"""SELECT endpoint_id, secret, previous_secret FROM webhook_endpoints
                                 WHERE secret NOT LIKE '{SEALED}%%' OR (previous_secret IS NOT NULL AND previous_secret NOT LIKE '{SEALED}%%')
                                 FOR UPDATE""").fetchall()
        for r in rows:
            conn.execute("UPDATE webhook_endpoints SET secret = %s, previous_secret = %s WHERE endpoint_id = %s",
                         (seal(r["secret"]), seal(r["previous_secret"]), r["endpoint_id"]))
        conn.commit()
        return len(rows)


TOLERANCE = 300            # seconds a receiver accepts between webhook-timestamp and its own clock, either way
ROTATION = timedelta(hours=24)


def new_secret() -> str:
    """``whsec_`` + standard base64 of 32 random bytes, the Standard Webhooks form."""
    return "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()


def key_bytes(secret: str, fmt: str = "standard") -> bytes:
    """The HMAC key a secret stands for. Secrets made before plan 35 used the URL-safe alphabet without padding."""
    body = secret.removeprefix("whsec_")
    padded = body + "=" * (-len(body) % 4)
    return base64.urlsafe_b64decode(padded) if fmt == "legacy" else base64.b64decode(padded, validate=True)


def standard_signature(key: bytes, message_id: str, stamp: int, body: bytes) -> str:
    return "v1," + base64.b64encode(hmac.new(key, f"{message_id}.{stamp}.".encode() + body, hashlib.sha256).digest()).decode()


def signing_keys(row: dict, now: datetime | None = None) -> list[bytes]:
    """The keys a delivery is signed with: the current secret, and the previous one while receivers switch."""
    now = now or datetime.now(timezone.utc)
    out = [key_bytes(unseal(row["secret"]), row.get("secret_format") or "legacy")]
    if row.get("previous_secret") and row.get("previous_secret_until") and row["previous_secret_until"] > now:
        out.append(key_bytes(unseal(row["previous_secret"]), row.get("previous_secret_format") or "legacy"))
    return out


class VerifyError(Exception):
    pass


def verify(secrets_: list[str], headers: dict[str, str], body: bytes, *, now: float | None = None, seen: set[str] | None = None,
           tolerance: int = TOLERANCE) -> str:
    """A receiver's check of a delivery (Standard Webhooks): the timestamp within ``tolerance`` seconds of now, the id
    not seen before (keep ``seen`` for at least the tolerance window), and one ``v1`` signature matching one of the
    secrets, compared in constant time. Returns the message id; raises VerifyError."""
    h = {k.lower(): v for k, v in headers.items()}
    message_id, stamp, signatures = h.get("webhook-id"), h.get("webhook-timestamp"), h.get("webhook-signature")
    if not message_id or not stamp or not signatures:
        raise VerifyError("missing webhook headers")
    try:
        ts = int(stamp)
    except ValueError:
        raise VerifyError("bad timestamp") from None
    if abs((now if now is not None else time.time()) - ts) > tolerance:
        raise VerifyError("timestamp outside the tolerance")
    if seen is not None and message_id in seen:
        raise VerifyError("repeated delivery id")
    given = [s for s in signatures.split(" ") if s.startswith("v1,")]
    for secret in secrets_:
        try:
            key = key_bytes(secret)
        except ValueError:
            key = key_bytes(secret, "legacy")
        expected = standard_signature(key, message_id, ts, body)
        if any(hmac.compare_digest(expected, g) for g in given):
            if seen is not None:
                seen.add(message_id)
            return message_id
    raise VerifyError("no signature matches")


def _post(url: str, keys: list[bytes], legacy_secret: str, event_type: str, delivery_id: int | str, message_id: str,
          body: bytes) -> tuple[int | None, str | None]:
    """Send one delivery. Returns (HTTP status, error). Redirects are not followed."""
    try:
        host, port, path, secure, found = _addresses(url)
    except WebhookError as exc:
        return None, exc.detail
    stamp = int(time.time())
    headers = {"Content-Type": "application/json", "User-Agent": "Precentis-Webhooks/1", "X-Precentis-Event": event_type,
               "X-Precentis-Delivery": str(delivery_id), "webhook-id": message_id, "webhook-timestamp": str(stamp),
               "webhook-signature": " ".join(standard_signature(k, message_id, stamp, body) for k in keys)}
    if settings.webhooks_legacy_signature:
        headers["X-Precentis-Signature"] = f"t={stamp},v1={sign(legacy_secret, stamp, body)}"
    conn = (_Pinned if secure else _PinnedPlain)(host, found[0], port, TIMEOUT)
    try:
        conn.request("POST", path, body=body, headers=headers)
        response = conn.getresponse()
        response.read(2048)
        if 200 <= response.status < 300:
            return response.status, None
        return response.status, f"The receiver answered {response.status}"
    except (OSError, http.client.HTTPException) as exc:
        return None, (str(exc) or exc.__class__.__name__)[:300]
    finally:
        conn.close()


# ── endpoints ────────────────────────────────────────────────────────────────

def catalog() -> dict[str, Any]:
    return {"groups": [{"pattern": f"{g}.*", "label": label} for g, label in GROUPS]}


def _clean_events(events: list[str] | None) -> list[str]:
    out: list[str] = []
    for raw in events or []:
        e = str(raw or "").strip().lower()
        if not e:
            continue
        if e != "*" and not all(part.replace("_", "").isalnum() for part in e.removesuffix(".*").split(".")):
            raise WebhookError(422, f"{raw}: an event is a name such as matter.create, or a group such as document.*")
        if e != "*" and e.split(".")[0] not in _GROUP_KEYS:
            raise WebhookError(422, f"{e}: there is no such group of events. The groups are {', '.join(sorted(_GROUP_KEYS))}")
        if e != "*" and not e.endswith(".*") and not announced(e):
            raise WebhookError(422, f"{e} is never announced: it is a person reading or asking, not a change to a record")
        if e not in out:
            out.append(e)
    if not out:
        raise WebhookError(422, "Choose at least one kind of event")
    return out[:60]


def _view(row: dict, *, with_secret: bool = False) -> dict[str, Any]:
    out = {k: row[k] for k in ("endpoint_id", "name", "url", "events", "include_detail", "active", "paused_reason", "consecutive_failures",
                               "last_success_at", "last_failure_at", "created_at")}
    secret = unseal(row["secret"]) or ""
    out["secret_hint"] = "…" + secret[-4:]
    out["secret_format"] = row.get("secret_format") or "legacy"
    until = row.get("previous_secret_until")
    out["previous_secret_until"] = until if until and until > datetime.now(timezone.utc) else None
    if with_secret:
        out["secret"] = secret             # shown once, when made or replaced
    return out


def list_endpoints(conn, actor: str | None) -> list[dict]:
    _may(conn, actor)
    rows = conn.execute("""
        SELECT e.*, (SELECT count(*) FROM webhook_deliveries d WHERE d.endpoint_id = e.endpoint_id AND d.status = 'pending') AS waiting,
                    (SELECT count(*) FROM webhook_deliveries d WHERE d.endpoint_id = e.endpoint_id AND d.status = 'dead') AS dead
        FROM webhook_endpoints e ORDER BY e.created_at""").fetchall()
    return [{**_view(r), "waiting": r["waiting"], "dead": r["dead"]} for r in rows]


def _get(conn, endpoint_id: str, *, lock: bool = False) -> dict:
    row = conn.execute("SELECT * FROM webhook_endpoints WHERE endpoint_id = %s" + (" FOR UPDATE" if lock else ""), (endpoint_id,)).fetchone()
    if row is None:
        raise WebhookError(404, "Endpoint not found")
    return row


def create(conn, actor: str | None, data: dict) -> dict[str, Any]:
    _may(conn, actor)
    name = " ".join(str(data.get("name") or "").split())[:120]
    if len(name) < 2:
        raise WebhookError(422, "Give the endpoint a name")
    url = str(data.get("url") or "").strip()[:2000]
    _addresses(url)
    events = _clean_events(data.get("events"))
    if conn.execute("SELECT count(*) AS n FROM webhook_endpoints").fetchone()["n"] >= MAX_ENDPOINTS:
        raise WebhookError(409, f"At most {MAX_ENDPOINTS} endpoints")
    endpoint_id = "WHK-" + uuid.uuid4().hex[:12].upper()
    conn.execute("""INSERT INTO webhook_endpoints (endpoint_id, name, url, secret, secret_format, events, include_detail, created_by)
                    VALUES (%s, %s, %s, %s, 'standard', %s, %s, %s)""",
                 (endpoint_id, name, url, seal(new_secret()), events, bool(data.get("include_detail")), actor))
    conn.commit()
    audit.record("integration.webhook.create", member_id=actor, object_type="webhook", object_id=endpoint_id,
                 detail={"name": name, "url": url, "events": events, "include_detail": bool(data.get("include_detail"))})
    return _view(_get(conn, endpoint_id), with_secret=True)


def update(conn, actor: str | None, endpoint_id: str, data: dict) -> dict[str, Any]:
    _may(conn, actor)
    row = _get(conn, endpoint_id, lock=True)
    changes: dict[str, Any] = {}
    if data.get("name") is not None:
        name = " ".join(str(data["name"]).split())[:120]
        if len(name) < 2:
            raise WebhookError(422, "Give the endpoint a name")
        changes["name"] = name
    if data.get("url") is not None:
        url = str(data["url"]).strip()[:2000]
        _addresses(url)
        changes["url"] = url
    if data.get("events") is not None:
        changes["events"] = _clean_events(data["events"])
    if data.get("include_detail") is not None:
        changes["include_detail"] = bool(data["include_detail"])
    if data.get("active") is not None:
        changes["active"] = bool(data["active"])
        if changes["active"]:      # switched back on by a person: a clean start
            changes["paused_reason"], changes["consecutive_failures"] = None, 0
    if changes:
        sets = ", ".join(f"{k} = %s" for k in changes)
        conn.execute(f"UPDATE webhook_endpoints SET {sets}, updated_at = now() WHERE endpoint_id = %s", (*changes.values(), endpoint_id))
    conn.commit()
    if changes:
        audit.record("integration.webhook.update", member_id=actor, object_type="webhook", object_id=endpoint_id,
                     detail={"name": row["name"], "changed": sorted(changes)})
    return _view(_get(conn, endpoint_id))


def replace_secret(conn, actor: str | None, endpoint_id: str, *, overlap: bool = True) -> dict[str, Any]:
    """A new secret. With ``overlap`` the old one still signs, beside the new, for 24 hours while the receiver switches
    (the multi-signature form); without it (a leaked secret) the old one stops at once."""
    _may(conn, actor)
    row = _get(conn, endpoint_id, lock=True)
    if overlap:
        conn.execute("""UPDATE webhook_endpoints SET previous_secret = secret, previous_secret_format = secret_format, previous_secret_until = %s,
                               secret = %s, secret_format = 'standard', updated_at = now() WHERE endpoint_id = %s""",
                     (datetime.now(timezone.utc) + ROTATION, seal(new_secret()), endpoint_id))
    else:
        conn.execute("""UPDATE webhook_endpoints SET previous_secret = NULL, previous_secret_format = NULL, previous_secret_until = NULL,
                               secret = %s, secret_format = 'standard', updated_at = now() WHERE endpoint_id = %s""", (seal(new_secret()), endpoint_id))
    conn.commit()
    audit.record("integration.webhook.secret_replaced", member_id=actor, object_type="webhook", object_id=endpoint_id,
                 detail={"name": row["name"], "overlap_hours": 24 if overlap else 0})
    return _view(_get(conn, endpoint_id), with_secret=True)


def delete(conn, actor: str | None, endpoint_id: str) -> None:
    _may(conn, actor)
    row = _get(conn, endpoint_id, lock=True)
    conn.execute("DELETE FROM webhook_endpoints WHERE endpoint_id = %s", (endpoint_id,))
    conn.commit()
    audit.record("integration.webhook.delete", member_id=actor, object_type="webhook", object_id=endpoint_id, detail={"name": row["name"], "url": row["url"]})


def deliveries(conn, actor: str | None, endpoint_id: str, limit: int = 50) -> list[dict]:
    _may(conn, actor)
    _get(conn, endpoint_id)
    return conn.execute("""SELECT delivery_id, event_type, status, attempts, next_attempt_at, response_status, last_error, created_at, delivered_at,
                                  payload->'object' AS object, payload->>'matter_id' AS matter_id
                           FROM webhook_deliveries WHERE endpoint_id = %s ORDER BY delivery_id DESC LIMIT %s""",
                        (endpoint_id, max(1, min(limit, 200)))).fetchall()


def send_test(conn, actor: str | None, endpoint_id: str) -> dict[str, Any]:
    """Send a test message now and say what the receiver answered."""
    _may(conn, actor)
    row = _get(conn, endpoint_id)
    payload = {"id": f"test-{uuid.uuid4().hex[:12]}", "type": "webhook.test", "occurred_at": datetime.now(timezone.utc).isoformat(),
               "actor": actor, "object": {"type": "webhook", "id": endpoint_id}, "matter_id": None, "outcome": "success"}
    conn.commit()
    status, error = _post(row["url"], signing_keys(row), unseal(row["secret"]), "webhook.test", payload["id"], "msg_" + uuid.uuid4().hex,
                          json.dumps(payload).encode())
    return {"ok": error is None, "response_status": status, "error": error}


def redeliver(conn, actor: str | None, delivery_id: int) -> dict[str, Any]:
    """Queue a delivery again (one that died, or one the receiver lost)."""
    _may(conn, actor)
    row = conn.execute("""UPDATE webhook_deliveries SET status = 'pending', attempts = 0, next_attempt_at = now(), last_error = NULL
                          WHERE delivery_id = %s RETURNING delivery_id, endpoint_id, event_type""", (delivery_id,)).fetchone()
    if row is None:
        raise WebhookError(404, "Delivery not found")
    conn.commit()
    audit.record("integration.webhook.redeliver", member_id=actor, object_type="webhook", object_id=row["endpoint_id"],
                 detail={"delivery_id": delivery_id, "event": row["event_type"]})
    return {"delivery_id": delivery_id, "status": "pending"}


# ── the announcer ────────────────────────────────────────────────────────────

def fan_out(limit: int = 500) -> int:
    """Read the audit trail from where the last pass stopped and queue a delivery for each endpoint that wants
    each entry. Safe to run from several servers at once: one holds the cursor, the others skip the pass."""
    with connect() as conn:
        cursor = conn.execute("SELECT firm_id, last_seq FROM webhook_cursor WHERE only_row AND firm_id = current_firm_id()"
                              " FOR UPDATE SKIP LOCKED").fetchone()
        if cursor is None:
            conn.rollback()
            return 0
        # Firm-filtered as well as row-level-security filtered: run with a login that sees every firm, an endpoint
        # must still only hear of its own firm's events.
        endpoints = conn.execute("SELECT endpoint_id, events, include_detail FROM webhook_endpoints WHERE firm_id = %s",
                                 (cursor["firm_id"],)).fetchall()
        rows = conn.execute("""SELECT seq, occurred_at, member_id, action, outcome, object_type, object_id, matter_id, detail
                               FROM audit_events WHERE firm_id = %s AND seq > %s ORDER BY seq LIMIT %s""",
                            (cursor["firm_id"], cursor["last_seq"], limit)).fetchall()
        queued = 0
        for row in rows:
            if row["outcome"] != "success" or not announced(row["action"]) or row["action"].startswith("integration."):
                continue
            base = {"id": f"evt-{row['seq']}", "type": row["action"], "occurred_at": row["occurred_at"].isoformat(), "actor": row["member_id"],
                    "object": {"type": row["object_type"], "id": row["object_id"]}, "matter_id": row["matter_id"], "outcome": row["outcome"]}
            for e in endpoints:
                if matches(e["events"], row["action"]):
                    payload = {**base, "detail": row["detail"]} if e["include_detail"] else base
                    conn.execute("""INSERT INTO webhook_deliveries (endpoint_id, audit_seq, event_type, payload) VALUES (%s, %s, %s, %s::jsonb)
                                    ON CONFLICT (endpoint_id, audit_seq) DO NOTHING""", (e["endpoint_id"], row["seq"], row["action"], json.dumps(payload, default=str)))
                    queued += 1
        if rows:
            conn.execute("UPDATE webhook_cursor SET last_seq = %s WHERE only_row AND firm_id = %s", (rows[-1]["seq"], cursor["firm_id"]))
        conn.commit()
        return queued


def deliver_due(limit: int = 50) -> int:
    """Send the deliveries that are due. Each is claimed first (its next attempt pushed out), so two servers
    do not send the same one, and a server that dies mid-send leaves it to be tried again."""
    with connect() as conn:
        due = conn.execute("""
            UPDATE webhook_deliveries d SET next_attempt_at = now() + interval '2 minutes', attempts = d.attempts + 1
            WHERE d.delivery_id IN (SELECT x.delivery_id FROM webhook_deliveries x JOIN webhook_endpoints e USING (endpoint_id)
                                    WHERE x.status = 'pending' AND x.next_attempt_at <= now() AND e.active
                                    ORDER BY x.delivery_id LIMIT %s FOR UPDATE OF x SKIP LOCKED)
            RETURNING d.delivery_id, d.endpoint_id, d.event_type, d.payload, d.attempts, d.message_id""", (limit,)).fetchall()
        conn.commit()
        endpoints = {r["endpoint_id"]: r for r in conn.execute(
            """SELECT endpoint_id, url, secret, secret_format, previous_secret, previous_secret_format, previous_secret_until
                 FROM webhook_endpoints WHERE endpoint_id = ANY(%s)""",
                                                               ([d["endpoint_id"] for d in due],)).fetchall()} if due else {}
        conn.commit()
    sent = 0
    for d in sorted(due, key=lambda r: r["delivery_id"]):
        e = endpoints.get(d["endpoint_id"])
        if e is None:
            continue
        status, error = _post(e["url"], signing_keys(e), unseal(e["secret"]), d["event_type"], d["delivery_id"], d["message_id"],
                              json.dumps(d["payload"], default=str).encode())
        with connect() as conn:
            if error is None:
                conn.execute("UPDATE webhook_deliveries SET status = 'delivered', delivered_at = now(), response_status = %s, last_error = NULL WHERE delivery_id = %s",
                             (status, d["delivery_id"]))
                conn.execute("UPDATE webhook_endpoints SET last_success_at = now(), consecutive_failures = 0 WHERE endpoint_id = %s", (d["endpoint_id"],))
                sent += 1
            else:
                wait = RETRY_AFTER[d["attempts"] - 1] if d["attempts"] <= len(RETRY_AFTER) else None
                conn.execute("""UPDATE webhook_deliveries SET status = %s, response_status = %s, last_error = %s, next_attempt_at = %s WHERE delivery_id = %s""",
                             ("pending" if wait else "dead", status, error[:500], datetime.now(timezone.utc) + timedelta(seconds=wait or 0), d["delivery_id"]))
                failing = conn.execute("""UPDATE webhook_endpoints SET last_failure_at = now(), consecutive_failures = consecutive_failures + 1
                                          WHERE endpoint_id = %s RETURNING consecutive_failures, name""", (d["endpoint_id"],)).fetchone()
                if failing and failing["consecutive_failures"] >= PAUSE_AFTER:
                    conn.execute("UPDATE webhook_endpoints SET active = false, paused_reason = %s WHERE endpoint_id = %s AND active",
                                 (f"Paused after {failing['consecutive_failures']} failed deliveries in a row. Last: {error[:200]}", d["endpoint_id"]))
                    log.warning("webhook endpoint %s paused after repeated failures", d["endpoint_id"])
            conn.commit()
    return sent


def tidy() -> int:
    """Forget what no longer needs keeping: deliveries settled over a month ago, and what has waited more than a
    week for an endpoint that is switched off."""
    with connect() as conn:
        gone = conn.execute("""
            DELETE FROM webhook_deliveries d USING webhook_endpoints e
            WHERE e.endpoint_id = d.endpoint_id
              AND ((d.status IN ('delivered', 'dead') AND d.created_at < now() - interval '30 days')
                   OR (d.status = 'pending' AND NOT e.active AND d.created_at < now() - interval '7 days'))
            RETURNING 1""").fetchall()
        conn.commit()
        return len(gone)


def run_once() -> tuple[int, int]:
    """One pass for the firm being acted for. Endpoints, deliveries and the cursor are the firm's own, so an
    endpoint only ever hears of its own firm's events."""
    return fan_out(), deliver_due()


def run_all_firms() -> None:
    from app.db.firm_context import for_each_firm

    for_each_firm(run_once)


_stop = threading.Event()
_started = False
INTERVAL_SECONDS = 5


def _loop() -> None:
    passes = 0
    while not _stop.is_set():
        try:
            run_all_firms()
            passes += 1
            if passes % 720 == 1:      # on starting, then about once an hour
                from app.db.firm_context import for_each_firm

                for_each_firm(seal_existing)
                for_each_firm(tidy)
        except Exception:  # noqa: BLE001 - a failed pass is retried on the next tick
            log.exception("webhook pass failed")
        _stop.wait(INTERVAL_SECONDS)


def start() -> None:
    """Announce in the background for as long as the server runs."""
    global _started
    if _started:
        return
    _started = True
    _stop.clear()
    threading.Thread(target=_loop, name="webhooks", daemon=True).start()


def stop() -> None:
    global _started
    _stop.set()
    _started = False
