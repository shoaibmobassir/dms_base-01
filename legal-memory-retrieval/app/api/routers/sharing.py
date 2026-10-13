"""Sharing outside the firm (plan 21, S15).

``router`` (mounted at /api/sharing, needs an identity): making, listing and withdrawing links.
``public_router`` (mounted at /api/share, no identity): what the holder of a link can do with it.
``page_router`` (mounted at /s): the page the link opens, served here so it works without signing in.
"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from app import sharing
from app.auth.deps import resolve_member
from app.config import settings
from app.db.connection import connect

router = APIRouter(tags=["sharing"])
public_router = APIRouter(tags=["sharing"])
page_router = APIRouter(tags=["sharing"])
SERVICE = "sharing"


def _run(fn, *args, **kwargs):
    with connect() as conn:
        try:
            return jsonable_encoder(fn(conn, *args, **kwargs))
        except sharing.ShareError as exc:
            conn.rollback()
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail, **exc.extra}) from exc


def _ip(request: Request) -> str:
    return request.client.host if request.client else ""


# ── for people at the firm ──

class ShareCreate(BaseModel):
    document_ids: list[str] = Field(min_length=1, max_length=50)
    days: int | None = Field(default=None, ge=1, le=365)
    passcode: str | None = Field(default=None, max_length=100)
    allow_download: bool | None = None
    recipient: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=1000)
    title: str = Field(default="", max_length=200)


class UploadRequestCreate(BaseModel):
    matter_id: str = Field(min_length=1, max_length=64)
    folder_path: str = Field(default="", max_length=500)
    days: int | None = Field(default=None, ge=1, le=365)
    passcode: str | None = Field(default=None, max_length=100)
    max_files: int | None = Field(default=None, ge=1, le=100)
    recipient: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=1000)
    title: str = Field(default="", max_length=200)


@router.get("/health")
def sharing_health() -> dict:
    return {"service": SERVICE, "status": "ok"}


@router.post("/links", status_code=201)
def post_link(body: ShareCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    """A link that lets someone outside the firm read these documents. The address is shown once, here."""
    return _run(sharing.create_share, member_id, body.document_ids, days=body.days, passcode=body.passcode, allow_download=body.allow_download,
                recipient=body.recipient, note=body.note, title=body.title)


@router.post("/upload-requests", status_code=201)
def post_upload_request(body: UploadRequestCreate, member_id: str | None = Depends(resolve_member)) -> dict:
    """A link that lets someone outside the firm send files into a matter."""
    return _run(sharing.create_upload_request, member_id, body.matter_id, folder_path=body.folder_path, days=body.days, passcode=body.passcode,
                max_files=body.max_files, recipient=body.recipient, note=body.note, title=body.title)


@router.get("/matters/{matter_id}/links")
def get_matter_links(matter_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"service": SERVICE, "items": _run(sharing.links_for_matter, member_id, matter_id)}


@router.get("/documents/{document_id}/links")
def get_document_links(document_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    return {"service": SERVICE, "items": _run(sharing.links_for_document, member_id, document_id.upper())}


@router.delete("/links/{link_id}")
def delete_link(link_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Withdraw a link: it stops working at once."""
    return _run(sharing.withdraw, member_id, link_id)


@router.get("/links/{link_id}/activity")
def get_link_activity(link_id: str, member_id: str | None = Depends(resolve_member)) -> dict:
    """Every opening, view, download, upload and refused attempt on the link."""
    return {"service": SERVICE, "items": _run(sharing.activity, member_id, link_id)}


# ── for the holder of a link (no identity) ──

Passcode = Header(default=None, alias="X-Passcode", max_length=100)


@public_router.get("/{token}")
def get_shared(token: str, request: Request, passcode: str | None = Passcode) -> dict:
    return _run(sharing.open_link, token, passcode, _ip(request))


@public_router.get("/{token}/documents/{document_id}/view")
def get_shared_view(token: str, document_id: str, request: Request, passcode: str | None = Passcode) -> Response:
    with connect() as conn:
        try:
            data, mime = sharing.view(conn, token, document_id, passcode, _ip(request))
        except sharing.ShareError as exc:
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail, **exc.extra}) from exc
    return Response(content=data, media_type=mime, headers={"Content-Disposition": "inline", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@public_router.get("/{token}/documents/{document_id}/download")
def get_shared_download(token: str, document_id: str, request: Request, passcode: str | None = Passcode) -> Response:
    with connect() as conn:
        try:
            data, mime, name = sharing.download(conn, token, document_id, passcode, _ip(request))
        except sharing.ShareError as exc:
            raise HTTPException(status_code=exc.status, detail={"message": exc.detail, **exc.extra}) from exc
    return Response(content=data, media_type=mime, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}", "Cache-Control": "no-store"})


# The page opens a document with an ordinary form post (the passcode travels in the body, never in the address),
# so the browser shows it in its own viewer or saves it, like any link.
@public_router.post("/{token}/documents/{document_id}/view")
def post_shared_view(token: str, document_id: str, request: Request, passcode: str = Form(default="", max_length=100)) -> Response:
    return get_shared_view(token, document_id, request, passcode or None)


@public_router.post("/{token}/documents/{document_id}/download")
def post_shared_download(token: str, document_id: str, request: Request, passcode: str = Form(default="", max_length=100)) -> Response:
    return get_shared_download(token, document_id, request, passcode or None)


@public_router.post("/{token}/files")
async def post_shared_files(token: str, request: Request, files: list[UploadFile] = File(...), sender: str = Form(default="", max_length=120),
                            passcode: str | None = Passcode) -> dict:
    limit = settings.max_upload_file_mb * 1024 * 1024
    payload: list[tuple[str, bytes]] = []
    for f in files[:100]:
        data = await f.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(status_code=413, detail={"message": f"{f.filename}: files are limited to {settings.max_upload_file_mb} MB"})
        payload.append((f.filename or "file", data))
    return _run(sharing.receive, token, payload, passcode, _ip(request), sender)


# ── the page a link opens ──

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><meta name="referrer" content="no-referrer">
<title>Shared with you</title>
<style nonce="__NONCE__">
  :root { color-scheme: light; }
  body { margin: 0; font: 16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; color: #1c1917; background: #faf9f7; }
  main { max-width: 40rem; margin: 0 auto; padding: 3rem 1.25rem; }
  h1 { font-size: 1.5rem; line-height: 1.25; margin: 0 0 .25rem; }
  p { margin: .5rem 0; } .muted { color: #6b6560; font-size: .875rem; }
  ul { list-style: none; padding: 0; margin: 1.5rem 0; border: 1px solid #e4e0da; border-radius: .5rem; background: #fff; }
  li { display: flex; flex-wrap: wrap; gap: .5rem 1rem; align-items: center; justify-content: space-between; padding: .75rem 1rem; border-top: 1px solid #e4e0da; }
  li:first-child { border-top: 0; } li span { min-width: 0; overflow-wrap: anywhere; }
  button, .file { font: inherit; padding: .5rem .9rem; border-radius: .375rem; border: 1px solid #7a2638; background: #7a2638; color: #fff; cursor: pointer; }
  button.plain { background: #fff; color: #7a2638; } button.gap { margin-left: .5rem; } form.hidden { display: none; } button:disabled { opacity: .5; cursor: default; }
  button:focus-visible, input:focus-visible { outline: 2px solid #7a2638; outline-offset: 2px; }
  input[type=text], input[type=password] { font: inherit; padding: .5rem .6rem; border: 1px solid #c9c3bb; border-radius: .375rem; width: 100%; box-sizing: border-box; }
  form { display: grid; gap: .75rem; margin-top: 1.5rem; } label { display: grid; gap: .25rem; font-size: .875rem; }
  .error { color: #a3261d; } .ok { color: #1f6f43; }
</style></head>
<body><main><div id="app"><p class="muted">Opening…</p></div></main>
<script nonce="__NONCE__">
(function () {
  var token = location.pathname.split("/").filter(Boolean).pop();
  var app = document.getElementById("app");
  var passcode = "";
  function el(tag, text, cls) { var n = document.createElement(tag); if (text != null) n.textContent = text; if (cls) n.className = cls; return n; }
  function clear() { while (app.firstChild) app.removeChild(app.firstChild); }
  function headers() { return passcode ? { "X-Passcode": passcode } : {}; }
  function said(body, fallback) { return (body && body.detail && (body.detail.message || body.detail)) || fallback; }
  function when(iso) { try { return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" }); } catch (e) { return iso; } }

  function ask(message) {
    clear();
    app.appendChild(el("h1", "This link needs a passcode"));
    app.appendChild(el("p", "The person who sent it to you has the passcode.", "muted"));
    var form = el("form"), label = el("label", "Passcode"), input = el("input");
    input.type = "password"; input.autocomplete = "off"; input.required = true; label.appendChild(input); form.appendChild(label);
    if (message) form.appendChild(el("p", message, "error"));
    form.appendChild(el("button", "Open"));
    form.addEventListener("submit", function (e) { e.preventDefault(); passcode = input.value; load(); });
    app.appendChild(form); input.focus();
  }

  function openFile(url, newTab) {
    var form = document.createElement("form"), field = document.createElement("input");
    form.method = "post"; form.action = url; form.className = "hidden"; if (newTab) form.target = "_blank";
    field.type = "hidden"; field.name = "passcode"; field.value = passcode; form.appendChild(field);
    document.body.appendChild(form); form.submit(); form.remove();
  }

  function show(link) {
    clear();
    app.appendChild(el("h1", link.title || (link.kind === "upload" ? "Files requested" : "Shared with you")));
    app.appendChild(el("p", (link.from ? link.from + " at " : "") + link.firm + (link.kind === "upload" ? " asks you to send files." : " shared this with you."), "muted"));
    if (link.note) app.appendChild(el("p", link.note));
    var status = el("p", "", "error"); status.setAttribute("role", "status");
    if (link.kind === "share") {
      var list = el("ul");
      (link.documents || []).forEach(function (d) {
        var row = el("li"); row.appendChild(el("span", d.title));
        var actions = el("span");
        var read = el("button", "Read", "plain");
        read.setAttribute("data-testid", "shared-read");
        read.addEventListener("click", function () { openFile("/api/share/" + token + "/documents/" + d.document_id + "/view", true); });
        actions.appendChild(read);
        if (link.allow_download) {
          var get = el("button", "Download", "gap");
          get.setAttribute("data-testid", "shared-download");
          get.addEventListener("click", function () { openFile("/api/share/" + token + "/documents/" + d.document_id + "/download", false); });
          actions.appendChild(get);
        }
        row.appendChild(actions); list.appendChild(row);
      });
      if (!(link.documents || []).length) app.appendChild(el("p", "There is nothing on this link any more.", "muted"));
      else app.appendChild(list);
      if (!link.allow_download) app.appendChild(el("p", "These documents can be read here; they cannot be downloaded.", "muted"));
    } else {
      var form = el("form"), who = el("label", "Your name"), name = el("input"), pick = el("label", "Files (up to " + link.files_left + ")"), input = el("input"), send = el("button", "Send files");
      name.type = "text"; name.maxLength = 120; who.appendChild(name);
      input.type = "file"; input.multiple = true; input.required = true; pick.appendChild(input);
      form.appendChild(who); form.appendChild(pick); form.appendChild(send);
      if (link.files_left <= 0) { send.disabled = true; input.disabled = true; form.appendChild(el("p", "This request has received all the files it accepts. Thank you.", "ok")); }
      form.addEventListener("submit", function (e) {
        e.preventDefault(); status.textContent = ""; status.className = "error";
        var body = new FormData(); body.append("sender", name.value);
        for (var i = 0; i < input.files.length; i++) body.append("files", input.files[i]);
        send.disabled = true; send.textContent = "Sending…";
        fetch("/api/share/" + token + "/files", { method: "POST", body: body, headers: headers() })
          .then(function (res) { return res.json().catch(function () { return {}; }).then(function (b) { return { ok: res.ok, body: b }; }); })
          .then(function (r) {
            if (!r.ok) { status.textContent = said(r.body, "The files could not be sent."); return; }
            var lines = [];
            if (r.body.received.length) lines.push("Received: " + r.body.received.join(", ") + ".");
            (r.body.refused || []).forEach(function (x) { lines.push("Not accepted: " + x.name + " (" + x.reason + ")."); });
            status.className = r.body.refused && r.body.refused.length ? "error" : "ok";
            status.textContent = lines.join(" ") || "Nothing was sent.";
            input.value = ""; link.files_left = r.body.files_left;
            pick.firstChild.textContent = "Files (up to " + link.files_left + ")";
            if (link.files_left <= 0) { input.disabled = true; }
          })
          .catch(function () { status.textContent = "The files could not be sent. Check your connection and try again."; })
          .then(function () { send.disabled = link.files_left <= 0; send.textContent = "Send files"; });
      });
      app.appendChild(form);
    }
    app.appendChild(status);
    app.appendChild(el("p", "This link works until " + when(link.expires_at) + ".", "muted"));
  }

  function load() {
    fetch("/api/share/" + token, { headers: headers() })
      .then(function (res) { return res.json().catch(function () { return {}; }).then(function (b) { return { status: res.status, body: b }; }); })
      .then(function (r) {
        if (r.status === 200) return show(r.body);
        if (r.status === 401) return ask(passcode ? said(r.body, "That passcode is not right") : "");
        clear(); app.appendChild(el("h1", r.status === 429 ? "Too many tries" : "This link is not available"));
        app.appendChild(el("p", said(r.body, "It does not exist, has expired or was withdrawn."), "muted"));
      })
      .catch(function () { clear(); app.appendChild(el("h1", "Could not open the link")); app.appendChild(el("p", "Check your connection and reload.", "muted")); });
  }
  load();
})();
</script></body></html>
"""


@page_router.get("/{token}", response_class=HTMLResponse)
def shared_page(token: str) -> HTMLResponse:
    """The page a link opens. It carries nothing about the link: everything is fetched with the address (and the
    passcode, if there is one), so a page saved or cached holds no documents."""
    import secrets

    nonce = secrets.token_urlsafe(16)
    return HTMLResponse(_PAGE.replace("__NONCE__", nonce), headers={
        "Cache-Control": "no-store", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; "
                                   "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    })
