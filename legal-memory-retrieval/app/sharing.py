"""Sharing outside the firm (plan 21, S15): a link that lets someone without an account read chosen documents,
and a link that lets them send files into a matter.

- A link is a long random address. Only its fingerprint is stored, so the list of links cannot be used to open one.
- It always expires, can carry a passcode, and can be withdrawn at any moment by whoever made it or manages the matter.
- A share link shows only the documents chosen for it, as they stand now; "view only" links give a rendered copy,
  never the original file.
- Every opening, download, upload and refused attempt is recorded with the address it came from.
- Files that come in through an upload request go through the same checks as any upload and land in the folder
  the requester chose, marked as received from outside.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from app import access
from app.audit import events as audit
from app.firm import settings as firm_settings

PASSCODE_TRIES = 5            # wrong passcodes allowed in the window before the link locks for the rest of it
PASSCODE_WINDOW_MINUTES = 15
MAX_DOCUMENTS = 50


class ShareError(Exception):
    def __init__(self, status: int, detail: str, extra: dict | None = None):
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.extra = extra or {}


def _one(conn, sql: str, params: Any = ()) -> dict | None:
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


def _rows(conn, sql: str, params: Any = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _hash_passcode(passcode: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.pbkdf2_hmac("sha256", passcode.encode(), salt, 200_000).hex()


def _passcode_ok(stored: str, given: str | None) -> bool:
    if not given:
        return False
    salt, _digest = stored.split(":", 1)
    return hmac.compare_digest(_hash_passcode(given, bytes.fromhex(salt)), stored)


def _enabled(conn) -> None:
    if not firm_settings.get(conn, "sharing.enabled"):
        raise ShareError(403, "Sharing outside the firm is switched off for this firm")


def _expiry(conn, days: int | None) -> datetime:
    days = int(days if days is not None else firm_settings.get(conn, "sharing.default_days"))
    longest = int(firm_settings.get(conn, "sharing.max_days"))
    if not 1 <= days <= longest:
        raise ShareError(422, f"A link can last from 1 to {longest} days")
    return datetime.now(timezone.utc) + timedelta(days=days)


def _passcode(conn, passcode: str | None) -> str | None:
    code = (passcode or "").strip()
    if not code:
        if firm_settings.get(conn, "sharing.passcode_required"):
            raise ShareError(422, "This firm requires a passcode on every link")
        return None
    if len(code) < 6 or len(code) > 100:
        raise ShareError(422, "A passcode has 6 to 100 characters")
    return _hash_passcode(code)


def _view(conn, link: dict, token: str | None = None) -> dict:
    out = {k: link[k] for k in ("link_id", "kind", "matter_id", "folder_path", "title", "note", "recipient", "allow_download", "max_files",
                                "files_received", "created_by", "created_at", "expires_at", "revoked_at", "uses", "last_used_at")}
    out["has_passcode"] = bool(link["passcode_hash"])
    out["withdrawn_because"] = link.get("revoked_reason")
    now = datetime.now(timezone.utc)
    out["state"] = "withdrawn" if link["revoked_at"] else "expired" if link["expires_at"] <= now else "active"
    out["documents"] = _rows(conn, """SELECT d.document_id, d.doc_number, d.title FROM share_link_documents s JOIN documents d USING (document_id)
                                      WHERE s.link_id = %s ORDER BY d.doc_number""", (link["link_id"],))
    if token:
        out["url_path"] = f"/s/{token}"   # shown once, at creation: it is not stored
    return out


# ── making links (people at the firm) ────────────────────────────────────────

def create_share(conn, actor: str | None, document_ids: list[str], *, days: int | None = None, passcode: str | None = None,
                 allow_download: bool | None = None, recipient: str = "", note: str = "", title: str = "") -> dict:
    """A link to read these documents. They must belong to one matter, and the person must be able to edit each."""
    _enabled(conn)
    if actor is None:
        raise ShareError(400, "Sign in to share documents")
    ids = list(dict.fromkeys(d.upper() for d in document_ids if d))
    if not ids:
        raise ShareError(422, "Choose at least one document")
    if len(ids) > MAX_DOCUMENTS:
        raise ShareError(422, f"At most {MAX_DOCUMENTS} documents on one link")
    docs = _rows(conn, """SELECT d.document_id, d.matter_id, d.title, d.home_kind, d.archived_at, da.visibility
                          FROM documents d LEFT JOIN document_access da USING (document_id) WHERE d.document_id = ANY(%s)""", (ids,))
    found = {d["document_id"]: d for d in docs}
    for did in ids:
        d = found.get(did)
        level = access.document_access(conn, actor, did)["level"] if d else "none"
        if d is None or level == "none" or d["archived_at"] is not None:
            raise ShareError(404, "Document not found or access denied")
        if d["home_kind"] != "matter" or not d["matter_id"]:
            raise ShareError(422, "Only a matter's documents can be shared outside the firm")
        if level not in ("edit", "manage"):
            raise ShareError(403, f"You can read “{d['title']}” but not share it outside the firm")
        if d["visibility"] and level != "manage":
            raise ShareError(403, f"“{d['title']}” has restricted access; only someone who manages it can share it outside the firm")
    matters = {found[d]["matter_id"] for d in ids}
    if len(matters) > 1:
        raise ShareError(422, "The documents on one link must belong to one matter")
    matter_id = matters.pop()
    download = bool(firm_settings.get(conn, "sharing.download_default")) if allow_download is None else bool(allow_download)
    token = secrets.token_urlsafe(32)
    link_id = "SHR-" + uuid.uuid4().hex[:12].upper()
    name = " ".join((title or "").split())[:200] or (found[ids[0]]["title"] if len(ids) == 1 else f"{len(ids)} documents")
    conn.execute(
        """INSERT INTO share_links (link_id, token_hash, kind, matter_id, title, note, recipient, passcode_hash, allow_download, created_by, expires_at)
           VALUES (%s, %s, 'share', %s, %s, %s, %s, %s, %s, %s, %s)""",
        (link_id, _fingerprint(token), matter_id, name, (note or "").strip()[:1000], (recipient or "").strip()[:200], _passcode(conn, passcode),
         download, actor, _expiry(conn, days)))
    for did in ids:
        conn.execute("INSERT INTO share_link_documents (link_id, document_id) VALUES (%s, %s)", (link_id, did))
    conn.commit()
    audit.record("share.create", member_id=actor, object_type="share_link", object_id=link_id, matter_id=matter_id,
                 detail={"documents": ids, "allow_download": download, "recipient": (recipient or "").strip()[:200], "passcode": bool(passcode)})
    return _view(conn, _one(conn, "SELECT * FROM share_links WHERE link_id = %s", (link_id,)), token)


def create_upload_request(conn, actor: str | None, matter_id: str, *, folder_path: str = "", days: int | None = None, passcode: str | None = None,
                          max_files: int | None = None, recipient: str = "", note: str = "", title: str = "") -> dict:
    """A link someone outside the firm can use to send files into this matter."""
    from app.firm.matters import filing_block

    _enabled(conn)
    if actor is None:
        raise ShareError(400, "Sign in to request files")
    try:
        access.require_matter_level(conn, actor, matter_id, "edit")
    except access.AccessError as exc:
        raise ShareError(exc.status, exc.detail) from exc
    blocked = filing_block(conn, matter_id)
    if blocked:
        raise ShareError(409, blocked)
    most = int(firm_settings.get(conn, "sharing.upload_request_max_files"))
    files = int(max_files if max_files is not None else most)
    if not 1 <= files <= most:
        raise ShareError(422, f"An upload request accepts from 1 to {most} files")
    folder = "/".join(p.strip() for p in (folder_path or "").replace("\\", "/").split("/") if p.strip() and p.strip() not in (".", ".."))[:500]
    token = secrets.token_urlsafe(32)
    link_id = "UPR-" + uuid.uuid4().hex[:12].upper()
    conn.execute(
        """INSERT INTO share_links (link_id, token_hash, kind, matter_id, folder_path, title, note, recipient, passcode_hash, allow_download, max_files,
                                    created_by, expires_at)
           VALUES (%s, %s, 'upload', %s, %s, %s, %s, %s, %s, false, %s, %s, %s)""",
        (link_id, _fingerprint(token), matter_id, folder, " ".join((title or "").split())[:200] or "Files requested", (note or "").strip()[:1000],
         (recipient or "").strip()[:200], _passcode(conn, passcode), files, actor, _expiry(conn, days)))
    conn.commit()
    audit.record("share.upload_request.create", member_id=actor, object_type="share_link", object_id=link_id, matter_id=matter_id,
                 detail={"folder": folder, "max_files": files, "recipient": (recipient or "").strip()[:200]})
    return _view(conn, _one(conn, "SELECT * FROM share_links WHERE link_id = %s", (link_id,)), token)


def _may_manage(conn, actor: str | None, link: dict) -> bool:
    return actor is None or link["created_by"] == actor or access.matter_level(conn, actor, link["matter_id"], frozen_ok=True) == "manage"


def links_for_matter(conn, actor: str | None, matter_id: str) -> list[dict]:
    """The matter's links: all of them for those who manage it, their own for everyone else on it."""
    level = access.matter_level(conn, actor, matter_id, frozen_ok=True)
    if level == "none":
        raise ShareError(404, "Matter not found or access denied")
    sql = """SELECT s.*, mb.name AS created_by_name FROM share_links s LEFT JOIN members mb ON mb.member_id = s.created_by
             WHERE s.matter_id = %s AND (%s OR s.created_by = %s) ORDER BY s.created_at DESC LIMIT 300"""
    params = (matter_id, level == "manage" or actor is None, actor)
    rows = _rows(conn, sql, params)
    # The list tells the truth: a live link whose maker has since lost access is withdrawn now, not when next used.
    now = datetime.now(timezone.utc)
    if any(_retire_if_orphaned(conn, r) for r in rows if not r["revoked_at"] and r["expires_at"] > now):
        rows = _rows(conn, sql, params)
    return [{**_view(conn, r), "created_by_name": r["created_by_name"], "can_withdraw": _may_manage(conn, actor, r) and not r["revoked_at"]} for r in rows]


def links_for_document(conn, actor: str | None, document_id: str) -> list[dict]:
    doc = _one(conn, "SELECT matter_id FROM documents WHERE document_id = %s", (document_id,))
    if doc is None or access.document_access(conn, actor, document_id)["level"] == "none":
        raise ShareError(404, "Document not found or access denied")
    return [link for link in links_for_matter(conn, actor, doc["matter_id"]) if any(d["document_id"] == document_id for d in link["documents"])]


def withdraw(conn, actor: str | None, link_id: str) -> dict:
    link = _one(conn, "SELECT * FROM share_links WHERE link_id = %s FOR UPDATE", (link_id,))
    if link is None or access.matter_level(conn, actor, link["matter_id"], frozen_ok=True) == "none":
        raise ShareError(404, "Link not found")
    if not _may_manage(conn, actor, link):
        raise ShareError(403, "Only the person who made this link, or someone who manages the matter, can withdraw it")
    if link["revoked_at"]:
        raise ShareError(409, "This link was already withdrawn")
    conn.execute("UPDATE share_links SET revoked_at = now(), revoked_by = %s WHERE link_id = %s", (actor, link_id))
    conn.commit()
    audit.record("share.withdraw", member_id=actor, object_type="share_link", object_id=link_id, matter_id=link["matter_id"])
    return _view(conn, _one(conn, "SELECT * FROM share_links WHERE link_id = %s", (link_id,)))


def activity(conn, actor: str | None, link_id: str) -> list[dict]:
    link = _one(conn, "SELECT * FROM share_links WHERE link_id = %s", (link_id,))
    if link is None or not (_may_manage(conn, actor, link) and access.matter_level(conn, actor, link["matter_id"], frozen_ok=True) != "none"):
        raise ShareError(404, "Link not found")
    return _rows(conn, """SELECT e.at, e.action, e.document_id, d.title, e.ip, e.detail FROM share_link_events e
                          LEFT JOIN documents d USING (document_id) WHERE e.link_id = %s ORDER BY e.seq DESC LIMIT 500""", (link_id,))


# ── using a link (someone outside the firm; no identity) ─────────────────────

def _event(conn, link_id: str, action: str, ip: str | None, document_id: str | None = None, detail: dict | None = None) -> None:
    conn.execute("INSERT INTO share_link_events (link_id, action, document_id, ip, detail) VALUES (%s, %s, %s, %s, %s::jsonb)",
                 (link_id, action, document_id, (ip or "")[:64], json.dumps(detail or {})))


def _maker_still_entitled(conn, link: dict) -> bool:
    """A link is only as good as its maker's place on the matter: someone taken off the team, screened, made
    read-only or deactivated can no longer keep a door open into it."""
    maker = _one(conn, "SELECT active FROM members WHERE member_id = %s", (link["created_by"],))
    if not maker or not maker["active"]:
        return False
    return access.matter_level(conn, link["created_by"], link["matter_id"], frozen_ok=True) in ("edit", "manage")


def _retire_if_orphaned(conn, link: dict) -> bool:
    """Withdraw, for good, a live link whose maker lost their place. True when it was withdrawn."""
    if link["revoked_at"] or _maker_still_entitled(conn, link):
        return False
    conn.execute("UPDATE share_links SET revoked_at = now(), revoked_reason = %s WHERE link_id = %s AND revoked_at IS NULL",
                 ("The person who made it no longer has access to the matter", link["link_id"]))
    conn.commit()
    audit.record("share.withdraw", member_id=None, object_type="share_link", object_id=link["link_id"], matter_id=link["matter_id"],
                 detail={"reason": "maker lost access", "created_by": link["created_by"]})
    return True


def _use(conn, token: str, passcode: str | None, ip: str | None, kind: str | None = None) -> dict:
    """The live link for this address, or an error that says no more than it must."""
    link = _one(conn, "SELECT * FROM share_links WHERE token_hash = %s", (_fingerprint(token or ""),))
    gone = ShareError(404, "This link does not exist, has expired or was withdrawn")
    if link is None or (kind and link["kind"] != kind):
        raise gone
    if link["revoked_at"] or link["expires_at"] <= datetime.now(timezone.utc):
        raise gone
    if _retire_if_orphaned(conn, link):
        raise gone
    if link["passcode_hash"]:
        wrong = _one(conn, """SELECT count(*) AS n FROM share_link_events WHERE link_id = %s AND action = 'denied'
                              AND at > now() - make_interval(mins => %s)""", (link["link_id"], PASSCODE_WINDOW_MINUTES))["n"]
        if wrong >= PASSCODE_TRIES:
            raise ShareError(429, f"Too many wrong passcodes. Try again in {PASSCODE_WINDOW_MINUTES} minutes.")
        if not passcode:
            raise ShareError(401, "This link needs a passcode", {"passcode": True})
        if not _passcode_ok(link["passcode_hash"], passcode):
            _event(conn, link["link_id"], "denied", ip, detail={"reason": "wrong passcode"})
            conn.commit()
            raise ShareError(401, "That passcode is not right", {"passcode": True})
    return link


def _firm_name(conn) -> str:
    row = _one(conn, "SELECT name FROM firm_profile LIMIT 1")
    return (row or {}).get("name") or "the firm"


def open_link(conn, token: str, passcode: str | None = None, ip: str | None = None) -> dict:
    """What the person holding the link sees: who it is from, what it is, and the documents or the upload form."""
    link = _use(conn, token, passcode, ip)
    conn.execute("UPDATE share_links SET uses = uses + 1, last_used_at = now() WHERE link_id = %s", (link["link_id"],))
    _event(conn, link["link_id"], "open", ip)
    conn.commit()
    sender = _one(conn, "SELECT name FROM members WHERE member_id = %s", (link["created_by"],))
    out = {"kind": link["kind"], "title": link["title"], "note": link["note"], "from": (sender or {}).get("name"), "firm": _firm_name(conn),
           "expires_at": link["expires_at"], "allow_download": link["allow_download"]}
    if link["kind"] == "share":
        out["documents"] = _rows(conn, """SELECT d.document_id, d.title, d.document_type, d.doc_date, d.mime_type
                                          FROM share_link_documents s JOIN documents d USING (document_id)
                                          WHERE s.link_id = %s AND d.archived_at IS NULL ORDER BY d.doc_number""", (link["link_id"],))
    else:
        out["max_files"] = link["max_files"]
        out["files_left"] = max(0, link["max_files"] - link["files_received"])
    return out


def _file_of(conn, link: dict, document_id: str) -> tuple[bytes, str, str]:
    from app.storage.object_store import get_object_store, guess_mime

    doc = _one(conn, """SELECT d.document_id, d.title, d.body, d.source_uri, d.mime_type, v.storage_uri
                        FROM share_link_documents s JOIN documents d USING (document_id)
                        LEFT JOIN document_versions v ON v.version_id = d.current_version_id
                        WHERE s.link_id = %s AND d.document_id = %s AND d.archived_at IS NULL""", (link["link_id"], document_id.upper()))
    if doc is None:
        raise ShareError(404, "That document is not on this link")
    uri = doc["storage_uri"] or doc["source_uri"]
    data = None
    if uri:
        try:
            data = get_object_store().get(uri)
        except Exception:  # noqa: BLE001
            data = None
    if data is None:
        return (doc["body"] or "").encode(), "text/plain; charset=utf-8", doc["title"] + ("" if doc["title"].lower().endswith(".txt") else ".txt")
    return data, doc["mime_type"] or guess_mime(doc["title"]), doc["title"]


def download(conn, token: str, document_id: str, passcode: str | None = None, ip: str | None = None) -> tuple[bytes, str, str]:
    """The original file, when the link allows downloads."""
    link = _use(conn, token, passcode, ip, "share")
    if not link["allow_download"]:
        raise ShareError(403, "This link is for reading only: the documents cannot be downloaded")
    data, mime, name = _file_of(conn, link, document_id)
    _event(conn, link["link_id"], "download", ip, document_id.upper())
    conn.commit()
    audit.record("share.download", member_id=None, object_type="document", object_id=document_id.upper(), matter_id=link["matter_id"],
                 detail={"link_id": link["link_id"], "ip": (ip or "")[:64]})
    return data, mime, name


def view(conn, token: str, document_id: str, passcode: str | None = None, ip: str | None = None) -> tuple[bytes, str]:
    """A copy to read on screen (PDF where the file can be rendered, text otherwise). Allowed on every share link."""
    from app.documents.pdf_render import RenderUnavailable, to_pdf

    link = _use(conn, token, passcode, ip, "share")
    data, mime, name = _file_of(conn, link, document_id)
    _event(conn, link["link_id"], "view", ip, document_id.upper())
    conn.commit()
    if mime.startswith("text/plain"):
        return data, "text/plain; charset=utf-8"
    try:
        return to_pdf(data, mime, name), "application/pdf"
    except RenderUnavailable:
        text = _one(conn, "SELECT body FROM documents WHERE document_id = %s", (document_id.upper(),))
        return ((text or {}).get("body") or "").encode(), "text/plain; charset=utf-8"


def receive(conn, token: str, files: list[tuple[str, bytes]], passcode: str | None = None, ip: str | None = None, sender: str = "") -> dict:
    """Files sent in through an upload request. Each goes through the normal upload checks; what is refused is said back."""
    from app.firm.matters import filing_block
    from app.ingest.upload_batch import create_upload_batch, process_upload_batch
    from app.ingest.upload_policy import UploadRejected

    link = _use(conn, token, passcode, ip, "upload")
    if not files:
        raise ShareError(422, "Choose at least one file")
    left = link["max_files"] - link["files_received"]
    if len(files) > left:
        raise ShareError(409, f"This request accepts {left} more file{'s' if left != 1 else ''}" if left > 0 else "This request has received all the files it accepts")
    if filing_block(conn, link["matter_id"]):
        raise ShareError(409, "This matter is not accepting files at the moment")
    who = " ".join((sender or link["recipient"] or "").split())[:120] or "Someone outside the firm"
    accepted, refused = [], []
    for name, data in files:
        clean = " ".join((name or "file").replace("/", "-").replace("\\", "-").split())[:200] or "file"
        try:
            batch = create_upload_batch(matter_id=link["matter_id"], files=[(clean, io.BytesIO(data))], created_by=link["created_by"],
                                        folder_prefix=link["folder_path"], profile={"author_name": who, "received_via": link["link_id"]})
            process_upload_batch(batch["batch_id"], created_by=link["created_by"])
        except (UploadRejected, ValueError) as exc:
            refused.append({"name": clean, "reason": str(exc).split(": ", 1)[-1]})
            continue
        row = _one(conn, "SELECT document_id, status, error FROM upload_batch_files WHERE batch_id = %s LIMIT 1", (batch["batch_id"],))
        if row and row["document_id"] and row["status"] in ("indexed", "skipped"):
            accepted.append({"name": clean, "document_id": row["document_id"]})
            _event(conn, link["link_id"], "upload", ip, row["document_id"], {"name": clean, "from": who})
        else:
            refused.append({"name": clean, "reason": (row or {}).get("error") or "could not be stored"})
    conn.execute("UPDATE share_links SET files_received = files_received + %s, uses = uses + 1, last_used_at = now() WHERE link_id = %s",
                 (len(accepted), link["link_id"]))
    conn.commit()
    if accepted:
        audit.record("share.upload", member_id=None, object_type="share_link", object_id=link["link_id"], matter_id=link["matter_id"],
                     detail={"documents": [a["document_id"] for a in accepted], "from": who, "ip": (ip or "")[:64]})
    return {"received": [a["name"] for a in accepted], "refused": refused, "files_left": max(0, left - len(accepted))}
