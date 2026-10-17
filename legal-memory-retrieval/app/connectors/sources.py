"""Reading files out of outside document systems, through Nango's proxy (plan 26).

One adapter per system, two jobs each: ``browse`` (what is in this folder, or the top level, or a search) and ``fetch``
(one file's name and bytes). Every call goes through ``nango.proxy``, so the tokens never reach this code. Items look
the same whatever the system: ``{id, name, folder, importable, size, modified}``. Ids are the system's own, prefixed
where one id is not enough to find a thing again (SharePoint needs the drive and the item).

Written from each vendor's public API description and tested against a fake Nango. Nothing here has run against a real
iManage, NetDocuments, Box, Google, Dropbox, Egnyte or SharePoint account yet; ``catalog.Entry.verified`` says which have.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import parse_qs, quote, urlparse

import httpx

from app.config import settings
from app.connectors import ConnectorError, nango

PAGE_CAP = 5              # pages followed in one listing: enough for a folder, bounded for a bad one
ITEM_CAP = 500


def _item(id_: str, name: str, *, folder: bool, size: Any = None, modified: str | None = None, importable: bool | None = None) -> dict:
    return {"id": id_, "name": name or "(unnamed)", "folder": folder, "importable": (not folder) if importable is None else importable,
            "size": int(size) if isinstance(size, (int, float, str)) and str(size).isdigit() else None, "modified": modified}


def _limit_bytes() -> int:
    return settings.max_upload_file_mb * 1024 * 1024


def _too_big(size: Any, name: str) -> None:
    if isinstance(size, (int, float)) and size > _limit_bytes():
        raise ConnectorError(413, f"{name} is larger than the {settings.max_upload_file_mb} MB limit")


def _download(url: str) -> bytes:
    """A temporary, pre-signed link the system handed back (Dropbox). No token is sent with it."""
    r = httpx.get(url, timeout=120, follow_redirects=True)
    if r.status_code >= 400:
        raise ConnectorError(502, f"The file could not be downloaded ({r.status_code})")
    return r.content


@dataclass(frozen=True)
class Adapter:
    browse: Callable[[str, str | None, str | None], list[dict]]    # (nango_connection_id, folder_id, query) -> items
    fetch: Callable[[str, str], tuple[str, bytes]]                 # (nango_connection_id, item_id) -> (filename, bytes)
    searchable: bool = False
    normalize: Callable[[str], str] = lambda ref: ref.strip()      # a pasted link becomes the system's id


# ── Box ──────────────────────────────────────────────────────────────────────

def _box_browse(nid: str, folder_id: str | None, q: str | None) -> list[dict]:
    p = dict(provider="box", nango_connection_id=nid)
    fields = "id,name,type,size,modified_at"
    if q:
        found = nango.proxy("GET", "/2.0/search", params={"query": q, "type": "file", "limit": "50", "fields": fields}, **p)
        entries = found.get("entries", [])
    else:
        entries, offset = [], 0
        for _ in range(PAGE_CAP):
            page = nango.proxy("GET", f"/2.0/folders/{quote(folder_id or '0', safe='')}/items",
                               params={"limit": "100", "offset": str(offset), "fields": fields, "sort": "name"}, **p)
            got = page.get("entries", [])
            entries += got
            offset += len(got)
            if not got or offset >= page.get("total_count", 0) or len(entries) >= ITEM_CAP:
                break
    return [_item(e["id"], e.get("name", ""), folder=e.get("type") == "folder", size=e.get("size"), modified=e.get("modified_at"),
                  importable=e.get("type") == "file") for e in entries if e.get("type") in ("file", "folder")]


def _box_fetch(nid: str, item_id: str) -> tuple[str, bytes]:
    p = dict(provider="box", nango_connection_id=nid)
    info = nango.proxy("GET", f"/2.0/files/{quote(item_id, safe='')}", params={"fields": "name,size"}, **p)
    _too_big(info.get("size"), info.get("name", "file"))
    return info.get("name") or item_id, nango.proxy("GET", f"/2.0/files/{quote(item_id, safe='')}/content", raw=True, **p)


# ── Google Drive ─────────────────────────────────────────────────────────────

_G_FOLDER = "application/vnd.google-apps.folder"
_G_EXPORT = {
    "application/vnd.google-apps.document": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
    "application/vnd.google-apps.spreadsheet": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
    "application/vnd.google-apps.presentation": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx"),
}


def _q(text: str) -> str:
    return text.replace("\\", "\\\\").replace("'", "\\'")


def _drive_browse(nid: str, folder_id: str | None, q: str | None) -> list[dict]:
    p = dict(provider="googledrive", nango_connection_id=nid)
    if q:
        query = f"name contains '{_q(q)}' and trashed = false and mimeType != '{_G_FOLDER}'"
    else:
        query = f"'{_q(folder_id or 'root')}' in parents and trashed = false"
    files: list[dict] = []
    token = None
    for _ in range(PAGE_CAP):
        params = {"q": query, "pageSize": "100", "orderBy": "folder,name", "supportsAllDrives": "true",
                  "includeItemsFromAllDrives": "true", "fields": "nextPageToken,files(id,name,mimeType,size,modifiedTime)"}
        if token:
            params["pageToken"] = token
        page = nango.proxy("GET", "/drive/v3/files", params=params, **p)
        files += page.get("files", [])
        token = page.get("nextPageToken")
        if not token or len(files) >= ITEM_CAP:
            break
    items = [_item(f["id"], f.get("name", ""), folder=f.get("mimeType") == _G_FOLDER, size=f.get("size"), modified=f.get("modifiedTime"),
                   importable=f.get("mimeType") != _G_FOLDER and (f.get("mimeType") in _G_EXPORT or not str(f.get("mimeType", "")).startswith("application/vnd.google-apps.")))
             for f in files]
    if not q and not folder_id:
        shared = nango.proxy("GET", "/drive/v3/drives", params={"pageSize": "100"}, **p).get("drives", [])
        items = [_item(d["id"], d.get("name", "Shared drive"), folder=True) for d in shared] + items
    return items


def _drive_fetch(nid: str, item_id: str) -> tuple[str, bytes]:
    p = dict(provider="googledrive", nango_connection_id=nid)
    fid = quote(item_id, safe="")
    meta = nango.proxy("GET", f"/drive/v3/files/{fid}", params={"fields": "name,mimeType,size", "supportsAllDrives": "true"}, **p)
    name, mime = meta.get("name") or item_id, meta.get("mimeType", "")
    if mime in _G_EXPORT:
        target, ext = _G_EXPORT[mime]
        data = nango.proxy("GET", f"/drive/v3/files/{fid}/export", params={"mimeType": target}, raw=True, **p)
        return (name if name.lower().endswith(ext) else name + ext), data
    if mime.startswith("application/vnd.google-apps."):
        raise ConnectorError(422, f"{name} is a Google {mime.rsplit('.', 1)[-1]}, which has no file to bring in")
    _too_big(int(meta["size"]) if str(meta.get("size", "")).isdigit() else None, name)
    return name, nango.proxy("GET", f"/drive/v3/files/{fid}", params={"alt": "media", "supportsAllDrives": "true"}, raw=True, **p)


# ── SharePoint and OneDrive (Microsoft Graph) ────────────────────────────────

def _graph_pages(nid: str, path: str, params: dict[str, str] | None = None) -> list[dict]:
    out: list[dict] = []
    for _ in range(PAGE_CAP):
        page = nango.proxy("GET", path, provider="sharepoint", nango_connection_id=nid, params=params)
        out += page.get("value", [])
        nxt = page.get("@odata.nextLink")
        if not nxt or len(out) >= ITEM_CAP:
            break
        path, params = urlparse(nxt).path + ("?" + urlparse(nxt).query if urlparse(nxt).query else ""), None
    return out


def _sp_children(nid: str, drive_id: str, path: str) -> list[dict]:
    rows = _graph_pages(nid, path, {"$top": "200", "$select": "id,name,size,folder,file,lastModifiedDateTime,parentReference"})
    return [_item(f"item:{(r.get('parentReference') or {}).get('driveId') or drive_id}:{r['id']}", r.get("name", ""), folder="folder" in r,
                  size=r.get("size"), modified=r.get("lastModifiedDateTime"), importable="file" in r) for r in rows]


def _sp_browse(nid: str, folder_id: str | None, q: str | None) -> list[dict]:
    if not folder_id:
        sites = _graph_pages(nid, "/v1.0/sites", {"search": q or "*"})
        out = [_item("drive:me", "My OneDrive", folder=True)] if not q else []
        return out + [_item(f"site:{s['id']}", s.get("displayName") or s.get("name", ""), folder=True) for s in sites]
    kind, _, rest = folder_id.partition(":")
    if kind == "site":
        return [_item(f"drive:{d['id']}", d.get("name", "Documents"), folder=True) for d in _graph_pages(nid, f"/v1.0/sites/{rest}/drives")]
    if kind == "drive":
        if rest == "me":
            mine = nango.proxy("GET", "/v1.0/me/drive", provider="sharepoint", nango_connection_id=nid, params={"$select": "id"})
            return _sp_children(nid, mine["id"], "/v1.0/me/drive/root/children")
        return _sp_children(nid, rest, f"/v1.0/drives/{rest}/root/children")
    if kind == "item":
        drive, _, item = rest.partition(":")
        return _sp_children(nid, drive, f"/v1.0/drives/{drive}/items/{item}/children")
    raise ConnectorError(422, "Unknown SharePoint folder")


def _sp_fetch(nid: str, item_id: str) -> tuple[str, bytes]:
    kind, _, rest = item_id.partition(":")
    drive, _, item = rest.partition(":")
    if kind != "item" or not drive or not item:
        raise ConnectorError(422, "Not a SharePoint file")
    p = dict(provider="sharepoint", nango_connection_id=nid)
    meta = nango.proxy("GET", f"/v1.0/drives/{drive}/items/{item}", params={"$select": "name,size,file"}, **p)
    if "file" not in meta:
        raise ConnectorError(422, "That is a folder")
    _too_big(meta.get("size"), meta.get("name", "file"))
    return meta.get("name") or item, nango.proxy("GET", f"/v1.0/drives/{drive}/items/{item}/content", raw=True, **p)


# ── Dropbox ──────────────────────────────────────────────────────────────────

def _dbx_item(m: dict) -> dict | None:
    tag = m.get(".tag")
    if tag not in ("file", "folder"):
        return None
    return _item(m.get("id") or m.get("path_lower", ""), m.get("name", ""), folder=tag == "folder", size=m.get("size"), modified=m.get("server_modified"))


def _dbx_browse(nid: str, folder_id: str | None, q: str | None) -> list[dict]:
    p = dict(provider="dropbox", nango_connection_id=nid)
    if q:
        found = nango.proxy("POST", "/2/files/search_v2", json={"query": q, "options": {"max_results": 50, "file_status": "active"}}, **p)
        metas = [(m.get("metadata") or {}).get("metadata") or {} for m in found.get("matches", [])]
    else:
        page = nango.proxy("POST", "/2/files/list_folder", json={"path": folder_id or "", "limit": 200}, **p)
        metas = page.get("entries", [])
        for _ in range(PAGE_CAP - 1):
            if not page.get("has_more") or len(metas) >= ITEM_CAP:
                break
            page = nango.proxy("POST", "/2/files/list_folder/continue", json={"cursor": page["cursor"]}, **p)
            metas += page.get("entries", [])
    return [i for i in (_dbx_item(m) for m in metas) if i]


def _dbx_fetch(nid: str, item_id: str) -> tuple[str, bytes]:
    link = nango.proxy("POST", "/2/files/get_temporary_link", provider="dropbox", nango_connection_id=nid, json={"path": item_id})
    meta = link.get("metadata") or {}
    _too_big(meta.get("size"), meta.get("name", "file"))
    return meta.get("name") or item_id, _download(link["link"])


# ── Egnyte ───────────────────────────────────────────────────────────────────

def _eg_path(folder_id: str | None) -> str:
    return "/" + "/".join(quote(s, safe="") for s in (folder_id or "").strip("/").split("/") if s)


def _eg_browse(nid: str, folder_id: str | None, q: str | None) -> list[dict]:
    listing = nango.proxy("GET", "/v1/fs" + _eg_path(folder_id), provider="egnyte", nango_connection_id=nid)
    folders = [_item(f["path"], f.get("name", ""), folder=True) for f in listing.get("folders", [])]
    files = [_item(f["path"], f.get("name", ""), folder=False, size=f.get("size"), modified=f.get("last_modified")) for f in listing.get("files", [])]
    return folders + files


def _eg_fetch(nid: str, item_id: str) -> tuple[str, bytes]:
    name = item_id.rstrip("/").rsplit("/", 1)[-1]
    return name, nango.proxy("GET", "/v1/fs-content" + _eg_path(item_id), provider="egnyte", nango_connection_id=nid, raw=True)


# ── iManage Work ─────────────────────────────────────────────────────────────

def _im_base(nid: str) -> str:
    """iManage's paths carry the customer and the library, which Nango keeps on the connection but does not add for us."""
    cfg = nango.connection_config(provider="imanage", nango_connection_id=nid)
    customer = next((str(v) for k, v in cfg.items() if "customer" in k.lower() and v), "")
    library = next((str(v) for k, v in cfg.items() if "library" in k.lower() and v), "")
    if not customer or not library:
        raise ConnectorError(409, "This iManage connection has no customer or library on it; connect again and enter both")
    return f"/work/api/v2/customers/{quote(customer, safe='')}/libraries/{quote(library, safe='')}"


def _im_item(r: dict) -> dict:
    kind = str(r.get("type") or r.get("wstype") or "").lower()
    is_doc = kind in ("document", "email", "file") or (kind not in ("folder", "workspace") and "extension" in r)
    ext = (r.get("extension") or "").lstrip(".")
    name = r.get("name") or r.get("id", "")
    if is_doc and ext and not name.lower().endswith("." + ext.lower()):
        name = f"{name}.{ext}"
    prefix = "document" if is_doc else ("workspace" if kind == "workspace" else "folder")
    return _item(f"{prefix}:{r['id']}", name, folder=not is_doc, size=r.get("size"), modified=r.get("edit_date"))


def _im_browse(nid: str, folder_id: str | None, q: str | None) -> list[dict]:
    base = _im_base(nid)
    p = dict(provider="imanage", nango_connection_id=nid)
    if not folder_id:
        params = {"limit": "100"}
        if q:
            params["name"] = q
        return [_im_item(r) for r in nango.proxy("GET", f"{base}/workspaces", params=params, **p).get("data", [])]
    kind, _, ident = folder_id.partition(":")
    if kind not in ("workspace", "folder"):
        raise ConnectorError(422, "Unknown iManage folder")
    path = f"{base}/{'workspaces' if kind == 'workspace' else 'folders'}/{quote(ident, safe='')}/children"
    return [_im_item(r) for r in nango.proxy("GET", path, params={"limit": "200"}, **p).get("data", [])]


def _im_fetch(nid: str, item_id: str) -> tuple[str, bytes]:
    kind, _, ident = item_id.partition(":")
    if kind != "document" or not ident:
        raise ConnectorError(422, "Not an iManage document")
    base = _im_base(nid)
    p = dict(provider="imanage", nango_connection_id=nid)
    info = nango.proxy("GET", f"{base}/documents/{quote(ident, safe='')}", **p).get("data", {})
    shown = _im_item({**info, "id": ident, "type": "document"})
    _too_big(info.get("size"), shown["name"])
    return shown["name"], nango.proxy("GET", f"{base}/documents/{quote(ident, safe='')}/download", raw=True, **p)


# ── NetDocuments (by id or link) ─────────────────────────────────────────────

_ND_ID = re.compile(r"^[A-Za-z0-9:_~-]{6,80}$")


def _nd_normalize(ref: str) -> str:
    """A NetDocuments link (``…goid.aspx?id=4812-3456-7890``) or the bare id."""
    ref = ref.strip()
    if ref.lower().startswith("http"):
        query = parse_qs(urlparse(ref).query)
        ref = next((v[0] for k, v in query.items() if k.lower() == "id" and v), ref.rsplit("/", 1)[-1].split("?")[0])
    if not _ND_ID.match(ref):
        raise ConnectorError(422, "That is not a NetDocuments document id or link")
    return ref


def _nd_browse(nid: str, folder_id: str | None, q: str | None) -> list[dict]:
    return []   # folders are not wired yet: the screen asks for an id or a link instead


def _nd_fetch(nid: str, item_id: str) -> tuple[str, bytes]:
    p = dict(provider="netdocuments", nango_connection_id=nid)
    doc = quote(_nd_normalize(item_id), safe="")
    info = nango.proxy("GET", f"/v1/Document/{doc}/info", **p)
    info = info.get("standardAttributes", info) if isinstance(info, dict) else {}
    name = str(info.get("name") or info.get("Name") or item_id)
    ext = str(info.get("extension") or info.get("ext") or "").lstrip(".")
    if ext and not name.lower().endswith("." + ext.lower()):
        name = f"{name}.{ext}"
    return name, nango.proxy("GET", f"/v1/Document/{doc}", raw=True, **p)


ADAPTERS: dict[str, Adapter] = {
    "box": Adapter(_box_browse, _box_fetch, searchable=True),
    "googledrive": Adapter(_drive_browse, _drive_fetch, searchable=True),
    "sharepoint": Adapter(_sp_browse, _sp_fetch, searchable=True),
    "dropbox": Adapter(_dbx_browse, _dbx_fetch, searchable=True),
    "egnyte": Adapter(_eg_browse, _eg_fetch),
    "imanage": Adapter(_im_browse, _im_fetch, searchable=True),
    "netdocuments": Adapter(_nd_browse, _nd_fetch, normalize=_nd_normalize),
}
