"""Plan 25, part B: mailboxes through Nango and mail folders linked to matters, against a fake Nango.

Only Nango's HTTP API is faked (``app.connectors.nango._request``); the filing runs through the real upload path and
the real database. Covers connecting (signed webhook), choosing a folder, linking it to a matter, the sync filing
real messages once and marking them in the mailbox, the rules (edit access, walls, closed matters), Gmail, and the
administrator's consent round trip.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
from email.message import EmailMessage
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app import access
from app.config import settings
from app.connectors import mailboxes, nango
from app.db.connection import connect
from tests.conftest import as_member

CLIENT = "CLI-00901"
WEBHOOK_SECRET = "test-nango-signing-key"
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")


def _eml(subject: str, tag: str, n: int) -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "Kavya Iyer <kavya@seller.example>", "counsel@firm.example", f"{subject} {tag}"
    m["Date"], m["Message-ID"] = "Tue, 13 Oct 2026 10:00:00 +0530", f"<sync-{tag}-{n}@seller.example>"
    m.set_content(f"Message {n} about the escrow, {tag}.")
    return m.as_bytes()


class FakeNango:
    """Answers the calls Precentis makes, for one Microsoft and one Google mailbox."""

    def __init__(self, tag: str):
        self.tag = tag
        self.calls: list[tuple[str, str]] = []
        self.categories: dict[str, list[str]] = {}
        self.gmail_labels_added: dict[str, list[str]] = {}
        self.ms_messages = {f"AAMk{i}": _eml("Escrow", tag, i) for i in (1, 2)}
        self.gmail_messages = {f"g{i}": _eml("Gmail escrow", tag, 10 + i) for i in (1, 2)}
        self.deleted: list[str] = []
        self.made: dict[str, str] = {}   # our connection ref -> Nango connection id, for connections "made" without a webhook
        self.session_bodies: list[dict] = []

    def __call__(self, method, path, *, headers=None, json=None, params=None, timeout=60.0):
        self.calls.append((method, path))
        assert headers and headers.get("Authorization") == f"Bearer {settings.nango_secret_key}"
        def ok(body=None, content: bytes | None = None, status: int = 200):
            if content is not None:
                return httpx.Response(status, content=content)
            return httpx.Response(status, json=body if body is not None else {})
        if path == "/connections" and method == "GET":
            ref = (params or {}).get("tags[precentis_connection]")
            return ok({"connections": [{"connection_id": self.made[ref], "provider_config_key": "microsoft"}] if ref in self.made else []})
        if path == "/connect/sessions":
            self.session_bodies.append(json)
            return ok({"data": {"token": "nango-session", "connect_link": "http://127.0.0.1:3009/?session_token=x",
                                "expires_at": "2026-10-16T12:30:00Z"}}, status=201)
        if path.startswith("/connection/") and method == "DELETE":
            self.deleted.append(path.split("/")[-1])
            return ok({})
        assert path.startswith("/proxy/"), path
        p = path[len("/proxy"):]
        if p == "/v1.0/me":
            return ok({"mail": f"ann.{self.tag}@firm.example"})
        if p == "/v1.0/me/mailFolders":
            return ok({"value": [{"id": "F-INBOX", "displayName": "Inbox", "childFolderCount": 1, "totalItemCount": 9},
                                 {"id": "F-OTHER", "displayName": "Archive", "childFolderCount": 0}]})
        if p == "/v1.0/me/mailFolders/F-INBOX/childFolders":
            return ok({"value": [{"id": "F-ACME", "displayName": "Acme Series B", "totalItemCount": 2}]})
        if p == "/v1.0/me/mailFolders/F-ACME/messages/delta":
            return ok({"value": [{"id": k, "categories": ["Blue"]} for k in self.ms_messages] + [{"id": "gone", "@removed": {}}],
                       "@odata.deltaLink": "https://graph.microsoft.com/v1.0/me/mailFolders/F-ACME/messages/delta?$deltatoken=t1"})
        if p.endswith("/$value"):
            return ok(content=self.ms_messages[p.split("/")[-2]])
        if p.startswith("/v1.0/me/messages/") and method == "PATCH":
            self.categories[p.split("/")[-1]] = json["categories"]
            return ok({})
        if p == "/gmail/v1/users/me/profile":
            return ok({"emailAddress": f"ann.{self.tag}@gmail.example"})
        if p == "/gmail/v1/users/me/labels" and method == "GET":
            return ok({"labels": [{"id": "INBOX", "name": "INBOX", "type": "system"},
                                  {"id": "Label_7", "name": "Matters/Acme", "type": "user"}]})
        if p == "/gmail/v1/users/me/labels" and method == "POST":
            return ok({"id": "Label_FILED", "name": json["name"]})
        if p == "/gmail/v1/users/me/messages":
            assert params["labelIds"] == "Label_7"
            return ok({"messages": [{"id": k} for k in self.gmail_messages]})
        if p.startswith("/gmail/v1/users/me/messages/") and p.endswith("/modify"):
            self.gmail_labels_added[p.split("/")[-2]] = json["addLabelIds"]
            return ok({})
        if p.startswith("/gmail/v1/users/me/messages/"):
            raw = base64.urlsafe_b64encode(self.gmail_messages[p.split("/")[-1]]).decode().rstrip("=")
            return ok({"id": p.split("/")[-1], "raw": raw})
        raise AssertionError(f"unexpected call {method} {path}")


@pytest.fixture
def fake(monkeypatch):
    tag = uuid.uuid4().hex[:8]
    f = FakeNango(tag)
    monkeypatch.setattr(settings, "nango_url", "http://nango.test")
    monkeypatch.setattr(settings, "nango_secret_key", "nango-secret")
    monkeypatch.setattr(settings, "nango_webhook_secret", WEBHOOK_SECRET)
    monkeypatch.setattr(nango, "_request", f)
    mailboxes._gmail_labels.clear()
    return f


@pytest.fixture
def space(client, seeded):
    from app.documents.editing import wait_for_indexing
    from app.ingest.purge import purge_documents

    with connect() as conn:
        boss = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'firm_admin' AND m.active ORDER BY 1")
            if access.has_permission(conn, r["member_id"], "users.manage")]
        partners = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'partner' AND m.active ORDER BY 1")
            if access.member_roles(conn, r["member_id"]) == ["partner"]]
    if not boss or not partners:
        pytest.skip("needs an administrator and a partner")
    tag = uuid.uuid4().hex[:8]
    people = {}
    for key in ("ann", "ben"):
        r = client.post("/api/people", headers=as_member(boss[0]),
                        json={"name": f"Sync Test {key.title()} {tag}", "role": "Associate", "roles": ["fee_earner"], "email": f"{key}.{tag}@firm.example"})
        assert r.status_code == 201, r.text
        people[key] = r.json()["member_id"]
    r = client.post("/api/matters", headers=as_member(partners[0]), json={
        "title": f"Sync test {tag}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": "team",
        "lead_member_id": partners[0], "team": [{"member_id": people["ann"], "role": "Associate"}]})
    assert r.status_code == 201, r.text
    mid = r.json()["matter_id"]
    wait_for_indexing()
    yield {"boss": boss[0], "lead": partners[0], **people, "matter": mid}
    wait_for_indexing()
    with connect() as conn:
        conn.execute("DELETE FROM integration_consents WHERE requested_by = ANY(%s)", ([boss[0], *people.values()],))
        conn.execute("DELETE FROM mail_connections WHERE member_id = ANY(%s)", (list(people.values()),))
        conn.execute("DELETE FROM mail_folder_links WHERE matter_id = %s", (mid,))
        docs = [r["document_id"] for r in conn.execute("SELECT document_id FROM documents WHERE matter_id = %s", (mid,)).fetchall()]
        if docs:
            with conn.transaction():
                purge_documents(conn, docs)
        conn.execute("DELETE FROM source_file_permissions WHERE source_file_id IN (SELECT source_file_id FROM source_files WHERE matter_id = %s)", (mid,))
        conn.execute("DELETE FROM source_files WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
        conn.execute("DELETE FROM upload_batches WHERE matter_id = %s", (mid,))
        for t in _MATTER_TABLES:
            conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        for pid in people.values():
            for t in ("matter_members", "member_roles", "team_members", "api_keys", "member_recents"):
                conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (pid,))
            conn.execute("DELETE FROM members WHERE member_id = %s", (pid,))
        conn.commit()


def _signed(client, payload: dict, secret: str = WEBHOOK_SECRET):
    body = json.dumps(payload).encode()
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/api/connectors/nango/webhook", content=body,
                       headers={"Content-Type": "application/json", "X-Nango-Hmac-Sha256": sig})


def _connect(client, who: str, provider: str) -> str:
    r = client.post("/api/connectors/mailboxes", headers=as_member(who), json={"provider": provider})
    assert r.status_code == 201, r.text
    link = r.json()["connect_link"]
    # The Connect UI is told to call the firm's own Nango, never Nango's cloud (plan 25 B).
    assert parse_qs(urlparse(link).query)["apiURL"] == ["http://nango.test"]
    cid = r.json()["connection_id"]
    done = _signed(client, {"type": "auth", "operation": "creation", "success": True, "connectionId": f"nango-{cid}",
                            "providerConfigKey": "x", "tags": {"end_user_id": who, "precentis_connection": cid}})
    assert done.status_code == 200 and done.json()["status"] == "connected", done.text
    return cid


def _documents(matter_id: str, tag: str) -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT d.document_id, d.title, e.source, e.filed_by FROM documents d JOIN emails e USING (document_id) "
            "WHERE d.matter_id = %s AND d.title LIKE %s ORDER BY d.title", (matter_id, f"%{tag}%")).fetchall()]


def test_a_linked_outlook_folder_files_its_mail_once_and_marks_it(client, fake, space):
    cid = _connect(client, space["ann"], "microsoft")
    mine = client.get("/api/connectors/mailboxes", headers=as_member(space["ann"])).json()["items"]
    assert mine[0]["connection_id"] == cid and mine[0]["mailbox_address"] == f"ann.{fake.tag}@firm.example"
    folders = client.get(f"/api/connectors/mailboxes/{cid}/folders", headers=as_member(space["ann"])).json()["items"]
    assert [f["path"] for f in folders] == ["Inbox", "Inbox / Acme Series B", "Archive"]
    # Someone else's mailbox is not theirs to read.
    assert client.get(f"/api/connectors/mailboxes/{cid}/folders", headers=as_member(space["ben"])).status_code == 404

    link = client.post("/api/connectors/links", headers=as_member(space["ann"]), json={
        "connection_id": cid, "folder_id": "F-ACME", "folder_name": "Inbox / Acme Series B", "matter_id": space["matter"]})
    assert link.status_code == 201, link.text
    lid = link.json()["link_id"]
    first = client.post(f"/api/connectors/links/{lid}/sync", headers=as_member(space["ann"])).json()
    assert first["filed"] == 2, first
    docs = _documents(space["matter"], fake.tag)
    assert len(docs) == 2 and {d["source"] for d in docs} == {"sync"} and {d["filed_by"] for d in docs} == {space["ann"]}
    assert fake.categories == {k: ["Blue", mailboxes.FILED_MARK] for k in fake.ms_messages}

    # The next round fetches nothing again (the delta link is the cursor; seen messages are remembered).
    fetched = sum(1 for _, p in fake.calls if p.endswith("/$value"))
    again = client.post(f"/api/connectors/links/{lid}/sync", headers=as_member(space["ann"])).json()
    assert again["filed"] == 0 and sum(1 for _, p in fake.calls if p.endswith("/$value")) == fetched
    with connect() as conn:
        assert "deltatoken=t1" in conn.execute("SELECT cursor FROM mail_folder_links WHERE link_id = %s", (lid,)).fetchone()["cursor"]
    shown = client.get(f"/api/connectors/matters/{space['matter']}/links", headers=as_member(space["lead"])).json()["items"]
    assert shown[0]["filed_count"] == 2 and shown[0]["folder_name"] == "Inbox / Acme Series B"


def test_only_someone_who_can_add_documents_links_a_folder_and_a_wall_stops_it(client, fake, space):
    ben_cid = _connect(client, space["ben"], "microsoft")
    refused = client.post("/api/connectors/links", headers=as_member(space["ben"]), json={
        "connection_id": ben_cid, "folder_id": "F-ACME", "folder_name": "Acme", "matter_id": space["matter"]})
    assert refused.status_code == 403  # Ben is not on the matter

    cid = _connect(client, space["ann"], "microsoft")
    lid = client.post("/api/connectors/links", headers=as_member(space["ann"]), json={
        "connection_id": cid, "folder_id": "F-ACME", "folder_name": "Acme", "matter_id": space["matter"]}).json()["link_id"]
    # Ann leaves the matter before anything is synced: the link files nothing and says why.
    assert client.delete(f"/api/matters/{space['matter']}/team/{space['ann']}", headers=as_member(space["lead"])).status_code in (200, 204)
    result = mailboxes.sync_link(lid)
    assert result["filed"] == 0 and result["held"] == 1
    assert _documents(space["matter"], fake.tag) == []
    with connect() as conn:
        err = conn.execute("SELECT last_error FROM mail_folder_links WHERE link_id = %s", (lid,)).fetchone()["last_error"]
        assert "can no longer add documents" in err
        # Held messages are not remembered, so they are tried again if access comes back.
        assert conn.execute("SELECT count(*) AS n FROM mail_synced_messages WHERE link_id = %s", (lid,)).fetchone()["n"] == 0


def test_a_webhook_without_nangos_signature_changes_nothing(client, fake, space):
    r = client.post("/api/connectors/mailboxes", headers=as_member(space["ann"]), json={"provider": "microsoft"})
    cid = r.json()["connection_id"]
    forged = _signed(client, {"type": "auth", "operation": "creation", "success": True, "connectionId": "evil",
                              "tags": {"end_user_id": space["ann"], "precentis_connection": cid}}, secret="wrong")
    assert forged.status_code == 401
    other_person = _signed(client, {"type": "auth", "operation": "creation", "success": True, "connectionId": "evil",
                                    "tags": {"end_user_id": space["ben"], "precentis_connection": cid}})
    assert other_person.json()["handled"] is False
    with connect() as conn:
        assert conn.execute("SELECT status FROM mail_connections WHERE connection_id = %s", (cid,)).fetchone()["status"] == "pending"


def test_a_gmail_label_files_its_mail_and_labels_it_filed(client, fake, space):
    cid = _connect(client, space["ann"], "google")
    labels = client.get(f"/api/connectors/mailboxes/{cid}/folders", headers=as_member(space["ann"])).json()["items"]
    assert [lb["name"] for lb in labels] == ["INBOX", "Matters/Acme"]
    lid = client.post("/api/connectors/links", headers=as_member(space["ann"]), json={
        "connection_id": cid, "folder_id": "Label_7", "folder_name": "Matters/Acme", "matter_id": space["matter"]}).json()["link_id"]
    out = client.post(f"/api/connectors/links/{lid}/sync", headers=as_member(space["ann"])).json()
    assert out["filed"] == 2, out
    assert fake.gmail_labels_added == {k: ["Label_FILED"] for k in fake.gmail_messages}
    # Disconnecting ends the link and forgets the tokens at Nango; what was filed stays.
    assert client.delete(f"/api/connectors/mailboxes/{cid}", headers=as_member(space["ann"])).json()["status"] == "disconnected"
    assert fake.deleted == [f"nango-{cid}"]
    assert len(_documents(space["matter"], fake.tag)) == 2
    assert client.get(f"/api/connectors/matters/{space['matter']}/links", headers=as_member(space["ann"])).json()["items"] == []


def test_the_microsoft_administrator_approves_the_app_once_for_the_firm(client, fake, space, monkeypatch):
    monkeypatch.setattr(settings, "microsoft_client_id", "app-client-id")
    monkeypatch.setattr(settings, "microsoft_consent_redirect_uri", "http://testserver/api/connectors/microsoft/consent/callback")
    assert client.post("/api/connectors/microsoft/consent", headers=as_member(space["ann"])).status_code == 403
    r = client.post("/api/connectors/microsoft/consent", headers=as_member(space["boss"]))
    assert r.status_code == 200, r.text
    url = urlparse(r.json()["url"])
    q = parse_qs(url.query)
    assert url.netloc == "login.microsoftonline.com" and url.path.endswith("/v2.0/adminconsent")
    assert q["client_id"] == ["app-client-id"] and q["scope"] == ["https://graph.microsoft.com/.default"]
    back = client.get("/api/connectors/microsoft/consent/callback",
                      params={"admin_consent": "True", "tenant": "tenant-123", "state": q["state"][0]}, follow_redirects=False)
    assert back.status_code == 302 and back.headers["location"].endswith("consent=granted")
    status = client.get("/api/connectors/consent", headers=as_member(space["boss"])).json()
    assert status["microsoft"]["status"] == "granted" and status["microsoft"]["tenant_id"] == "tenant-123"
    # The same state cannot be replayed.
    replay = client.get("/api/connectors/microsoft/consent/callback",
                        params={"admin_consent": "True", "tenant": "evil", "state": q["state"][0]}, follow_redirects=False)
    assert replay.headers["location"].endswith("consent=unknown")


def test_a_mailbox_connects_even_when_nangos_webhook_never_arrives(client, fake, space, monkeypatch):
    """The webhook can be lost or unable to reach Precentis; the next look at the mailbox list asks Nango itself."""
    monkeypatch.setattr(settings, "nango_microsoft_tenant", "tenant-abc")
    r = client.post("/api/connectors/mailboxes", headers=as_member(space["ann"]), json={"provider": "microsoft"})
    cid = r.json()["connection_id"]
    # The firm's tenant is filled in for a tenant-specific Microsoft integration.
    assert fake.session_bodies[-1]["integrations_config_defaults"] == {"microsoft": {"connection_config": {"tenant": "tenant-abc"}}}
    pending = client.get("/api/connectors/mailboxes", headers=as_member(space["ann"])).json()["items"]
    assert [b["status"] for b in pending] == ["pending"]
    fake.made[cid] = f"nango-{cid}"        # the person finished signing in; no webhook came
    settled = client.get("/api/connectors/mailboxes", headers=as_member(space["ann"])).json()["items"]
    assert settled[0]["status"] == "connected" and settled[0]["mailbox_address"] == f"ann.{fake.tag}@firm.example"
