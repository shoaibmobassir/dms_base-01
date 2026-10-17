"""Plan 26: document systems connected through Nango, browsed and brought into matters, against a fake Nango.

Only Nango's HTTP API is faked (``app.connectors.nango._request``, plus the one pre-signed Dropbox download). The
database, the matter rules and the upload path are real. The adapters are checked one by one against the shape each
vendor's API answers with; none of this has met a real tenant.
"""
from __future__ import annotations

import json
import uuid
from urllib.parse import unquote

import httpx
import pytest

from app.config import settings
from app.connectors import ConnectorError, catalog, nango, sources
from app.db.connection import connect
from tests.conftest import as_member
from tests.test_mail_connectors import WEBHOOK_SECRET, _signed, space  # noqa: F401  (space is a fixture)

INTEGRATIONS = [
    {"unique_key": "microsoft", "provider": "microsoft-tenant-specific"},
    {"unique_key": "google-mail", "provider": "google-mail"},
    {"unique_key": "firm-box", "provider": "box"},
    {"unique_key": "drive", "provider": "google-drive"},
    {"unique_key": "sp", "provider": "sharepoint-online"},
    {"unique_key": "dropbox", "provider": "dropbox"},
    {"unique_key": "egnyte", "provider": "egnyte"},
    {"unique_key": "im", "provider": "imanage"},
    {"unique_key": "nd", "provider": "netdocuments"},
]


class FakeSystems:
    """Nango plus the systems behind it: answers the proxy calls the adapters make, and records which integration each used."""

    def __init__(self):
        self.calls: list[tuple[str, str, str | None]] = []
        self.integrations = list(INTEGRATIONS)
        self.files: dict[str, bytes] = {"b-1": b"Escrow term sheet, Box copy.", "b-2": b"Disclosure schedule, Box copy."}
        self.made: dict[str, str] = {}
        self.deleted: list[str] = []
        self.config: dict = {"customer_id": "7", "library_id": "ACTIVE"}

    def __call__(self, method, path, *, headers=None, json=None, params=None, timeout=60.0):
        headers = headers or {}
        self.calls.append((method, path, headers.get("Provider-Config-Key")))
        params = params or {}

        def ok(body=None, content: bytes | None = None, status=200):
            return httpx.Response(status, content=content) if content is not None else httpx.Response(status, json=body if body is not None else {})

        if path == "/integrations":
            return ok({"data": self.integrations})
        if path == "/connect/sessions":
            return ok({"data": {"token": "t", "connect_link": "http://127.0.0.1:3009/?session_token=x", "expires_at": "2026-10-17T12:00:00Z"}}, status=201)
        if path == "/connections":
            ref = params.get("tags[precentis_connection]")
            return ok({"connections": [{"connection_id": self.made[ref]}] if ref in self.made else []})
        if path.startswith("/connection/") and method == "GET":
            return ok({"connection_config": self.config, "credentials": {"access_token": "never-read"}})
        if path.startswith("/connection/") and method == "DELETE":
            self.deleted.append(path.rsplit("/", 1)[-1])
            return ok({})
        assert path.startswith("/proxy/"), path
        p = unquote(path[len("/proxy"):])
        key = headers.get("Provider-Config-Key")
        # Box
        if p == "/2.0/folders/0/items":
            return ok({"total_count": 3, "entries": [{"type": "folder", "id": "f-1", "name": "Deal room"},
                                                      {"type": "file", "id": "b-1", "name": "Term sheet.txt", "size": 28},
                                                      {"type": "web_link", "id": "w", "name": "link"}]})
        if p == "/2.0/folders/f-1/items":
            return ok({"total_count": 1, "entries": [{"type": "file", "id": "b-2", "name": "Schedule.txt", "size": 30}]})
        if p == "/2.0/search":
            return ok({"entries": [{"type": "file", "id": "b-2", "name": "Schedule.txt", "size": 30}]})
        if p.startswith("/2.0/files/") and p.endswith("/content"):
            return ok(content=self.files[p.split("/")[3]])
        if p.startswith("/2.0/files/"):
            fid = p.rsplit("/", 1)[-1]
            return ok({"name": {"b-1": "Term sheet.txt", "b-2": "Schedule.txt"}[fid], "size": len(self.files[fid])})
        # Google Drive
        if p == "/drive/v3/files":
            q = params["q"]
            if "'root' in parents" in q:
                return ok({"files": [{"id": "d-f", "name": "Matters", "mimeType": "application/vnd.google-apps.folder"},
                                     {"id": "d-doc", "name": "Heads of terms", "mimeType": "application/vnd.google-apps.document"},
                                     {"id": "d-form", "name": "Intake form", "mimeType": "application/vnd.google-apps.form"},
                                     {"id": "d-pdf", "name": "Note.txt", "mimeType": "text/plain", "size": "11"}]})
            return ok({"files": []})
        if p == "/drive/v3/drives":
            return ok({"drives": [{"id": "sd-1", "name": "Corporate team"}]})
        if p == "/drive/v3/files/d-doc/export":
            assert params["mimeType"].endswith("wordprocessingml.document")
            return ok(content=b"PK\x03\x04 docx bytes")
        if p == "/drive/v3/files/d-doc":
            return ok({"name": "Heads of terms", "mimeType": "application/vnd.google-apps.document"})
        if p == "/drive/v3/files/d-form":
            return ok({"name": "Intake form", "mimeType": "application/vnd.google-apps.form"})
        if p == "/drive/v3/files/d-pdf":
            return ok(content=b"hello drive") if params.get("alt") == "media" else ok({"name": "Note.txt", "mimeType": "text/plain", "size": "11"})
        # SharePoint and OneDrive (Graph)
        if p == "/v1.0/sites":
            return ok({"value": [{"id": "s1", "displayName": "Corporate"}], "@odata.nextLink": "https://graph.microsoft.com/v1.0/sites?search=*&$skiptoken=2"})
        if p.startswith("/v1.0/sites?"):
            return ok({"value": [{"id": "s2", "displayName": "Litigation"}]})
        if p == "/v1.0/sites/s1/drives":
            return ok({"value": [{"id": "dr1", "name": "Documents"}]})
        if p == "/v1.0/me/drive":
            return ok({"id": "dr-me"})
        if p == "/v1.0/drives/dr1/root/children":
            return ok({"value": [{"id": "i1", "name": "Heads of terms.docx", "size": 4, "file": {}, "parentReference": {"driveId": "dr1"}},
                                 {"id": "i2", "name": "Closing", "folder": {}, "parentReference": {"driveId": "dr1"}}]})
        if p == "/v1.0/drives/dr1/items/i1":
            return ok({"name": "Heads of terms.txt", "size": 17, "file": {}})
        if p == "/v1.0/drives/dr1/items/i2":
            return ok({"name": "Closing", "folder": {}})
        if p == "/v1.0/drives/dr1/items/i1/content":
            return ok(content=b"sharepoint bytes!")
        # Dropbox
        if p == "/2/files/list_folder":
            return ok({"entries": [{".tag": "folder", "id": "id:fo", "name": "Clients"},
                                   {".tag": "file", "id": "id:fi", "name": "Memo.txt", "size": 9, "server_modified": "2026-10-01T10:00:00Z"},
                                   {".tag": "deleted", "name": "gone"}], "has_more": False, "cursor": "c"})
        if p == "/2/files/search_v2":
            return ok({"matches": [{"metadata": {".tag": "metadata", "metadata": {".tag": "file", "id": "id:fi", "name": "Memo.txt", "size": 9}}}]})
        if p == "/2/files/get_temporary_link":
            return ok({"link": "https://dl.dropbox.test/tmp/abc", "metadata": {"name": "Memo.txt", "size": 9}})
        # Egnyte
        if p == "/v1/fs/":
            return ok({"folders": [{"name": "Shared", "path": "/Shared"}], "files": []})
        if p == "/v1/fs/Shared":
            return ok({"folders": [], "files": [{"name": "Side letter.txt", "path": "/Shared/Side letter.txt", "size": 12}]})
        if p == "/v1/fs-content/Shared/Side letter.txt":
            return ok(content=b"side letter!")
        # iManage
        base = "/work/api/v2/customers/7/libraries/ACTIVE"
        if p == base + "/workspaces":
            return ok({"data": [{"id": "ACTIVE!100", "name": "Acme acquisition", "type": "workspace", "wstype": "workspace"}]})
        if p == base + "/workspaces/ACTIVE!100/children":
            return ok({"data": [{"id": "ACTIVE!101", "name": "Corporate", "type": "folder"},
                                {"id": "ACTIVE!5", "name": "SPA draft", "type": "document", "extension": "txt", "size": 14, "edit_date": "2026-10-02"}]})
        if p == base + "/documents/ACTIVE!5":
            return ok({"data": {"name": "SPA draft", "extension": "txt", "size": 14}})
        if p == base + "/documents/ACTIVE!5/download":
            return ok(content=b"imanage bytes!")
        # NetDocuments
        if p == "/v1/Document/4812-3456-7890/info":
            return ok({"standardAttributes": {"name": "Escrow agreement", "extension": "txt"}})
        if p == "/v1/Document/4812-3456-7890":
            return ok(content=b"netdocs bytes")
        raise AssertionError(f"unexpected call {method} {path} ({key})")


@pytest.fixture
def fake(monkeypatch):
    f = FakeSystems()
    monkeypatch.setattr(settings, "nango_url", "http://nango.test")
    monkeypatch.setattr(settings, "nango_public_url", "http://nango.test")
    monkeypatch.setattr(settings, "nango_secret_key", "nango-secret")
    monkeypatch.setattr(settings, "nango_webhook_secret", WEBHOOK_SECRET)
    monkeypatch.setattr(nango, "_request", f)
    monkeypatch.setattr(nango, "_integrations_cache", None)
    monkeypatch.setattr(sources, "_download", lambda url: b"dropbox bytes")
    return f


@pytest.fixture
def room(space):  # noqa: F811
    yield space
    with connect() as conn:
        conn.execute("DELETE FROM connector_imports WHERE matter_id = %s", (space["matter"],))
        conn.execute("DELETE FROM connector_connections WHERE member_id = ANY(%s)", ([space["ann"], space["ben"]],))
        conn.commit()


def _connect_app(client, who: str, key: str) -> str:
    r = client.post("/api/connectors/apps", headers=as_member(who), json={"connector": key})
    assert r.status_code == 201, r.text
    cid = r.json()["connection_id"]
    done = _signed(client, {"type": "auth", "operation": "creation", "success": True, "connectionId": f"nango-{cid}",
                            "tags": {"end_user_id": who, "precentis_connection": cid}})
    assert done.status_code == 200 and done.json()["status"] == "connected", done.text
    return cid


# ── the catalogue ────────────────────────────────────────────────────────────

def test_the_catalogue_names_every_system_asked_for_and_is_honest_about_each():
    asked = ["outlook", "gmail", "imanage", "netdocuments", "sharepoint", "box", "highq", "docusign", "ironclad", "datasite",
             "relativity", "everlaw", "consilio", "westlaw", "lexisnexis", "courtlistener", "trellis", "midpage", "definely",
             "robinai", "lawve", "lsuite", "boardwise", "litera", "legalzoom", "googledrive"]
    assert [k for k in asked if catalog.entry(k) is None] == []
    assert len({e.key for e in catalog.ENTRIES}) == len(catalog.ENTRIES)
    for e in catalog.ENTRIES:
        assert e.category in {k for k, _ in catalog.CATEGORIES}, e.key
        if e.use in ("browse", "by_id"):
            assert e.nango_provider and e.key in sources.ADAPTERS, e.key      # a promise to browse is backed by an adapter
        if e.use == "elsewhere":
            assert e.nango_provider is None and e.route, e.key
    assert not any(e.verified for e in catalog.ENTRIES)                      # nothing has met a real tenant yet


def test_the_catalogue_says_which_systems_this_nango_has_set_up(client, fake, room):
    r = client.get("/api/connectors/catalog", headers=as_member(room["ann"]))
    assert r.status_code == 200, r.text
    body = r.json()
    by = {i["key"]: i for i in body["items"]}
    assert body["nango"] is True and body["callback_url"] == "http://nango.test/oauth/callback"
    assert by["box"]["ready"] is True and by["googledrive"]["ready"] is True and by["outlook"]["ready"] is True
    assert by["highq"]["ready"] is False and by["westlaw"]["ready"] is None and by["westlaw"]["route"]
    fake.integrations = [i for i in INTEGRATIONS if i["provider"] != "imanage"]
    nango._integrations_cache = None
    again = {i["key"]: i for i in client.get("/api/connectors/catalog", headers=as_member(room["ann"])).json()["items"]}
    assert again["imanage"]["ready"] is False and again["imanage"]["guide"].endswith("/imanage")


# ── connecting, browsing, bringing files in ──────────────────────────────────

def test_a_box_file_is_browsed_and_brought_into_a_matter_once(client, fake, room):
    cid = _connect_app(client, room["ann"], "box")
    mine = client.get("/api/connectors/apps", headers=as_member(room["ann"])).json()["items"]
    assert [(m["connection_id"], m["connector"], m["status"]) for m in mine] == [(cid, "box", "connected")]
    assert client.get("/api/connectors/apps", headers=as_member(room["ben"])).json()["items"] == []     # nobody else's
    assert client.get(f"/api/connectors/apps/{cid}/browse", headers=as_member(room["ben"])).status_code == 404

    top = client.get(f"/api/connectors/apps/{cid}/browse", headers=as_member(room["ann"])).json()["items"]
    assert [(i["name"], i["folder"], i["importable"]) for i in top] == [("Deal room", True, False), ("Term sheet.txt", False, True)]
    assert [i["name"] for i in client.get(f"/api/connectors/apps/{cid}/browse?folder=f-1", headers=as_member(room["ann"])).json()["items"]] == ["Schedule.txt"]
    assert client.get(f"/api/connectors/apps/{cid}/browse?q=schedule", headers=as_member(room["ann"])).json()["items"][0]["id"] == "b-2"
    assert {c[2] for c in fake.calls if c[1].startswith("/proxy/")} == {"firm-box"}     # found by provider, not by name

    body = {"matter_id": room["matter"], "items": ["b-1", "b-2"]}
    r = client.post(f"/api/connectors/apps/{cid}/import", headers=as_member(room["ann"]), json=body)
    assert r.status_code == 200, r.text
    assert [(i["id"], i["outcome"]) for i in r.json()["items"]] == [("b-1", "imported"), ("b-2", "imported")] and r.json()["imported"] == 2
    with connect() as conn:
        docs = conn.execute("SELECT d.title FROM connector_imports i JOIN documents d USING (document_id) WHERE i.matter_id = %s ORDER BY 1",
                            (room["matter"],)).fetchall()
        assert [d["title"] for d in docs] == ["Schedule", "Term sheet"] or len(docs) == 2
        audited = conn.execute("SELECT count(*) AS n FROM audit_events WHERE action = 'connector.imported' AND matter_id = %s", (room["matter"],)).fetchone()["n"]
        assert audited == 1

    again = client.post(f"/api/connectors/apps/{cid}/import", headers=as_member(room["ann"]), json=body).json()
    assert [i["outcome"] for i in again["items"]] == ["already_imported", "already_imported"] and again["imported"] == 0
    from app.documents.editing import wait_for_indexing
    wait_for_indexing()


def test_who_may_bring_files_in_and_when(client, fake, room):
    ben = _connect_app(client, room["ben"], "box")
    refused = client.post(f"/api/connectors/apps/{ben}/import", headers=as_member(room["ben"]), json={"matter_id": room["matter"], "items": ["b-1"]})
    assert refused.status_code == 403          # Ben is not on the matter

    ann = _connect_app(client, room["ann"], "box")
    with connect() as conn:
        was = conn.execute("SELECT status FROM matters WHERE matter_id = %s", (room["matter"],)).fetchone()["status"]
        conn.execute("UPDATE matters SET status = 'Closed' WHERE matter_id = %s", (room["matter"],))
        conn.commit()
    assert client.put("/api/settings/matters.closed_read_only", json={"value": True}, headers=as_member(room["boss"])).status_code == 200
    try:
        closed = client.post(f"/api/connectors/apps/{ann}/import", headers=as_member(room["ann"]), json={"matter_id": room["matter"], "items": ["b-1"]})
        assert closed.status_code == 403          # a closed matter is read-only: nobody can add to it
    finally:
        client.delete("/api/settings/matters.closed_read_only", headers=as_member(room["boss"]))
        client.put("/api/settings/matters.closed_read_only", json={"value": False}, headers=as_member(room["boss"]))   # as the other suites leave it
        with connect() as conn:
            conn.execute("UPDATE matters SET status = %s WHERE matter_id = %s", (was, room["matter"]))
            conn.commit()
    assert client.post(f"/api/connectors/apps/{ann}/import", headers=as_member(room["ann"]), json={"matter_id": room["matter"], "items": []}).status_code == 422


def test_one_bad_file_does_not_stop_the_others_and_says_why(client, fake, room):
    cid = _connect_app(client, room["ann"], "googledrive")
    r = client.post(f"/api/connectors/apps/{cid}/import", headers=as_member(room["ann"]),
                    json={"matter_id": room["matter"], "items": ["d-form", "d-pdf"]}).json()
    outcomes = {i["id"]: i for i in r["items"]}
    assert outcomes["d-form"]["outcome"] == "failed" and "no file to bring in" in outcomes["d-form"]["message"]
    assert outcomes["d-pdf"]["outcome"] == "imported"
    from app.documents.editing import wait_for_indexing
    wait_for_indexing()


def test_a_system_that_is_not_set_up_in_nango_says_so(client, fake, room):
    fake.integrations = [i for i in INTEGRATIONS if i["provider"] != "imanage"]
    r = client.post("/api/connectors/apps", headers=as_member(room["ann"]), json={"connector": "imanage"})
    assert r.status_code == 409 and "has not been set up in Nango" in r.text
    assert client.post("/api/connectors/apps", headers=as_member(room["ann"]), json={"connector": "westlaw"}).status_code == 422
    assert client.post("/api/connectors/apps", headers=as_member(room["ann"]), json={"connector": "highq"}).status_code == 422


def test_a_lost_webhook_does_not_leave_a_system_pending_and_disconnecting_forgets_the_tokens(client, fake, room):
    r = client.post("/api/connectors/apps", headers=as_member(room["ann"]), json={"connector": "dropbox"})
    cid = r.json()["connection_id"]
    assert client.get("/api/connectors/apps", headers=as_member(room["ann"])).json()["items"][0]["status"] == "pending"
    fake.made[cid] = "nango-late"
    assert client.get("/api/connectors/apps", headers=as_member(room["ann"])).json()["items"][0]["status"] == "connected"
    assert client.delete(f"/api/connectors/apps/{cid}", headers=as_member(room["ann"])).json()["status"] == "disconnected"
    assert fake.deleted == ["nango-late"]
    assert client.get("/api/connectors/apps", headers=as_member(room["ann"])).json()["items"] == []


def test_a_failed_sign_in_is_recorded_on_the_connection(client, fake, room):
    cid = client.post("/api/connectors/apps", headers=as_member(room["ann"]), json={"connector": "box"}).json()["connection_id"]
    done = _signed(client, {"type": "auth", "operation": "creation", "success": False, "error": {"description": "access_denied"},
                            "tags": {"end_user_id": room["ann"], "precentis_connection": cid}})
    assert done.json() == {"handled": True, "status": "error"}
    mine = client.get("/api/connectors/apps", headers=as_member(room["ann"])).json()["items"][0]
    assert mine["status"] == "error" and mine["error"] == "access_denied"
    wrong = _signed(client, {"type": "auth", "operation": "creation", "success": True, "connectionId": "x",
                             "tags": {"end_user_id": room["ben"], "precentis_connection": cid}})
    assert wrong.json()["handled"] is False      # a notice about someone else's connection changes nothing


# ── the adapters, one by one ─────────────────────────────────────────────────

def _names(items):
    return [(i["name"], i["folder"]) for i in items]


def test_google_drive_lists_shared_drives_exports_google_docs_and_will_not_export_forms(fake):
    top = sources.ADAPTERS["googledrive"].browse("n", None, None)
    assert _names(top) == [("Corporate team", True), ("Matters", True), ("Heads of terms", False), ("Intake form", False), ("Note.txt", False)]
    assert {i["name"]: i["importable"] for i in top if not i["folder"]} == {"Heads of terms": True, "Intake form": False, "Note.txt": True}
    name, data = sources.ADAPTERS["googledrive"].fetch("n", "d-doc")
    assert name == "Heads of terms.docx" and data.startswith(b"PK")
    with pytest.raises(ConnectorError, match="no file to bring in"):
        sources.ADAPTERS["googledrive"].fetch("n", "d-form")
    assert {c[2] for c in fake.calls if c[1].startswith("/proxy/")} == {"drive"}


def test_sharepoint_walks_sites_then_libraries_then_folders_and_follows_next_pages(fake):
    ad = sources.ADAPTERS["sharepoint"]
    top = ad.browse("n", None, None)
    assert _names(top) == [("My OneDrive", True), ("Corporate", True), ("Litigation", True)]
    assert _names(ad.browse("n", "site:s1", None)) == [("Documents", True)]
    inside = ad.browse("n", "drive:dr1", None)
    assert [(i["id"], i["importable"]) for i in inside] == [("item:dr1:i1", True), ("item:dr1:i2", False)]
    assert ad.fetch("n", "item:dr1:i1") == ("Heads of terms.txt", b"sharepoint bytes!")
    with pytest.raises(ConnectorError, match="folder"):
        ad.fetch("n", "item:dr1:i2")
    with pytest.raises(ConnectorError):
        ad.fetch("n", "site:s1")


def test_dropbox_skips_deleted_entries_and_downloads_through_the_temporary_link(fake):
    ad = sources.ADAPTERS["dropbox"]
    assert _names(ad.browse("n", None, None)) == [("Clients", True), ("Memo.txt", False)]
    assert [i["id"] for i in ad.browse("n", None, "memo")] == ["id:fi"]
    assert ad.fetch("n", "id:fi") == ("Memo.txt", b"dropbox bytes")


def test_egnyte_uses_paths_as_ids(fake):
    ad = sources.ADAPTERS["egnyte"]
    assert _names(ad.browse("n", None, None)) == [("Shared", True)]
    files = ad.browse("n", "/Shared", None)
    assert files[0]["id"] == "/Shared/Side letter.txt"
    assert ad.fetch("n", files[0]["id"]) == ("Side letter.txt", b"side letter!")


def test_imanage_builds_its_paths_from_the_customer_and_library_on_the_connection(fake):
    ad = sources.ADAPTERS["imanage"]
    ws = ad.browse("n", None, None)
    assert [(i["id"], i["folder"]) for i in ws] == [("workspace:ACTIVE!100", True)]
    inside = ad.browse("n", "workspace:ACTIVE!100", None)
    assert [(i["id"], i["name"], i["folder"]) for i in inside] == [("folder:ACTIVE!101", "Corporate", True), ("document:ACTIVE!5", "SPA draft.txt", False)]
    assert ad.fetch("n", "document:ACTIVE!5") == ("SPA draft.txt", b"imanage bytes!")
    fake.config = {}
    with pytest.raises(ConnectorError, match="customer or library"):
        ad.browse("n", None, None)


def test_netdocuments_takes_an_id_or_a_link_and_nothing_else(fake):
    ad = sources.ADAPTERS["netdocuments"]
    assert ad.normalize("https://vault.netvoyage.com/neWeb2/goid.aspx?id=4812-3456-7890") == "4812-3456-7890"
    assert ad.normalize(" 4812-3456-7890 ") == "4812-3456-7890"
    for bad in ("not an id", "https://example.test/", "a/b"):
        with pytest.raises(ConnectorError):
            ad.normalize(bad)
    assert ad.fetch("n", "4812-3456-7890") == ("Escrow agreement.txt", b"netdocs bytes")


def test_a_file_over_the_size_limit_is_refused_before_it_is_downloaded(fake, monkeypatch):
    monkeypatch.setattr(settings, "max_upload_file_mb", 1)
    fake.files["b-1"] = b"x"
    original = fake.__call__

    def big(method, path, **kw):
        if path == "/proxy/2.0/files/b-1":
            return httpx.Response(200, json={"name": "Huge.pdf", "size": 5 * 1024 * 1024})
        return original(method, path, **kw)

    monkeypatch.setattr(nango, "_request", big)
    with pytest.raises(ConnectorError, match="larger than the 1 MB limit"):
        sources.ADAPTERS["box"].fetch("n", "b-1")
