"""Plan 21 S13b: email sent to a matter's own address is filed there when the sender is someone at the firm who
may add documents to it; anything else waits in the filing inbox with the reason.

Through the HTTP API against the real database. People and matters made here are removed.
"""
from __future__ import annotations

import uuid
from email.message import EmailMessage

import pytest

from app import access
from app.config import settings
from app.db.connection import connect
from tests.conftest import as_member

CLIENT = "CLI-00901"  # Acme Technologies (active)
DOMAIN = "file.firm.example"
SECRET = "test-inbound-secret"
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")


@pytest.fixture(scope="module")
def world(seeded, client):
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
                        json={"name": f"Inbound Test {key.title()} {tag}", "role": "Associate", "roles": ["fee_earner"], "email": f"{key}.{tag}@firm.example"})
        assert r.status_code == 201, r.text
        people[key] = r.json()["member_id"]
    matters = []

    def matter(team=("ann",)) -> str:
        r = client.post("/api/matters", headers=as_member(partners[0]), json={
            "title": f"Inbound test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": "team",
            "lead_member_id": partners[0], "team": [{"member_id": people[m], "role": "Associate"} for m in team]})
        assert r.status_code == 201, r.text
        matters.append(r.json()["matter_id"])
        wait_for_indexing()
        return r.json()["matter_id"]
    before = (getattr(settings, "mail_inbound_domain", ""), getattr(settings, "mail_inbound_secret", ""))
    settings.mail_inbound_domain, settings.mail_inbound_secret = DOMAIN, SECRET
    yield {"boss": boss[0], "lead": partners[0], **people, "tag": tag, "matter": matter(), "new_matter": matter}
    settings.mail_inbound_domain, settings.mail_inbound_secret = before
    wait_for_indexing()
    with connect() as conn:
        conn.execute("DELETE FROM mail_inbox WHERE sender_address LIKE %s OR subject LIKE %s", (f"%{tag}%", f"%{tag}%"))
        for mid in matters:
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


def _raw(world, sender, to, subject=None, cc=None, message_id=None) -> bytes:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Date"] = sender, to, "Mon, 02 Mar 2026 10:15:00 +0530"
    msg["Subject"] = subject or f"Inbound {world['tag']} {uuid.uuid4().hex[:6]}"
    if cc:
        msg["Cc"] = cc
    msg["Message-ID"] = message_id or f"<{uuid.uuid4().hex}@firm.example>"
    msg.set_content("For the file.")
    return msg.as_bytes()


def _address(client, world, mid, who="ann") -> str:
    r = client.get(f"/api/mail/matters/{mid}/address", headers=as_member(world[who]))
    assert r.status_code == 200, r.text
    return r.json()["address"]


def _send(client, raw, secret=SECRET, **params):
    from app.documents.editing import wait_for_indexing

    r = client.post("/api/mail/inbound", content=raw, params=params, headers={"X-Inbound-Secret": secret, "Content-Type": "message/rfc822"} if secret else {})
    wait_for_indexing()
    return r


def test_a_matter_has_one_address_and_it_can_be_replaced(client, world):
    mid = world["matter"]
    first = client.get(f"/api/mail/matters/{mid}/address", headers=as_member(world["ann"])).json()
    assert first["ready"] and first["address"].endswith("@" + DOMAIN) and first["address"] == _address(client, world, mid, "lead")
    local = first["address"].split("@")[0]
    assert len(local.rsplit(".", 1)[1]) == 8
    assert client.get(f"/api/mail/matters/{mid}/address", headers=as_member(world["ben"])).status_code == 404        # not on the matter
    assert client.post(f"/api/mail/matters/{mid}/address", headers=as_member(world["ann"])).status_code == 403       # replacing is for managers
    spare = world["new_matter"]()
    old = _address(client, world, spare)
    new = client.post(f"/api/mail/matters/{spare}/address", headers=as_member(world["lead"])).json()["address"]
    assert new != old and new.endswith("@" + DOMAIN)
    held = _send(client, _raw(world, f"ann.{world['tag']}@firm.example", old)).json()
    assert held["filed"] is False and held["reason"] == "unknown_address"


def test_mail_from_someone_on_the_matter_is_filed_on_it(client, world):
    mid = world["matter"]
    address = _address(client, world, mid)
    subject = f"Signed term sheet {world['tag']}"
    out = _send(client, _raw(world, f"Ann <ann.{world['tag']}@firm.example>", "client@acme.example", subject=subject, cc=address, message_id="<in1@firm.example>"))
    assert out.status_code == 200 and out.json()["filed"] is True and out.json()["matter_id"] == mid, out.text
    doc = client.get(f"/api/documents/{out.json()['document_id']}", headers=as_member(world["ann"])).json()
    doc = doc.get("document") or doc
    assert doc["title"] == subject and doc["email"]["source"] == "address" and doc["email"]["filed_by"] == world["ann"]
    # Sent again (the client replied-all, the server retried): still one copy.
    again = _send(client, _raw(world, f"ann.{world['tag']}@firm.example", address, subject=subject, message_id="<in1@firm.example>")).json()
    assert again["filed"] is True and again["document_id"] == out.json()["document_id"]
    # The address the server accepted it for counts even when it is not in the headers (a blind copy).
    bcc = _send(client, _raw(world, f"ann.{world['tag']}@firm.example", "client@acme.example"), to=address).json()
    assert bcc["filed"] is True and bcc["matter_id"] == mid


def test_the_hand_over_point_needs_the_secret(client, world):
    raw = _raw(world, f"ann.{world['tag']}@firm.example", _address(client, world, world["matter"]))
    assert _send(client, raw, secret=None).status_code == 401
    assert _send(client, raw, secret="wrong").status_code == 401
    assert _send(client, b"").status_code == 422
    settings.mail_inbound_secret = ""
    try:
        assert _send(client, raw).status_code == 404          # not set up: indistinguishable from not there
        assert client.get(f"/api/mail/matters/{world['matter']}/address", headers=as_member(world["ann"])).json()["ready"] is True
    finally:
        settings.mail_inbound_secret = SECRET


def test_mail_that_cannot_be_filed_waits_with_the_reason(client, world):
    mid, tag = world["matter"], world["tag"]
    address = _address(client, world, mid)
    cases = (
        (_raw(world, "stranger@elsewhere.example", address), "unknown_sender"),
        (_raw(world, f"ben.{tag}@firm.example", address), "no_access"),                       # at the firm, not on the matter
        (_raw(world, f"ann.{tag}@firm.example", "someone@acme.example"), "no_address"),
        (_raw(world, f"ann.{tag}@firm.example", f"00901-0001.zzzzzzzz@{DOMAIN}"), "unknown_address"),
    )
    held = {}
    for raw, reason in cases:
        out = _send(client, raw).json()
        assert out["filed"] is False and out["reason"] == reason and out["why"], out
        held[reason] = out["inbox_id"]
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM emails WHERE matter_id = %s AND from_address = %s", (mid, "stranger@elsewhere.example")).fetchone()["n"] == 0

    # Each person sees their own waiting mail; an administrator sees all of it.
    mine = {i["inbox_id"] for i in client.get("/api/mail/inbox", headers=as_member(world["ann"])).json()["items"]}
    assert {held["no_address"], held["unknown_address"]} <= mine and held["no_access"] not in mine and held["unknown_sender"] not in mine
    bens = {i["inbox_id"]: i for i in client.get("/api/mail/inbox", headers=as_member(world["ben"])).json()["items"]}
    assert held["no_access"] in bens and bens[held["no_access"]]["mine"] and bens[held["no_access"]]["why"].startswith("The sender cannot add")
    everything = {i["inbox_id"] for i in client.get("/api/mail/inbox", headers=as_member(world["boss"])).json()["items"]}
    assert set(held.values()) <= everything

    # Ann files her own on the matter; Ben cannot file his there (still no access) and discards it.
    filed = client.post(f"/api/mail/inbox/{held['no_address']}/file", json={"matter_id": mid}, headers=as_member(world["ann"]))
    assert filed.status_code == 200 and filed.json()["status"] == "filed", filed.text
    assert client.get(f"/api/documents/{filed.json()['document_id']}", headers=as_member(world["ann"])).status_code == 200
    assert client.post(f"/api/mail/inbox/{held['no_address']}/file", json={"matter_id": mid}, headers=as_member(world["ann"])).status_code == 409
    assert client.post(f"/api/mail/inbox/{held['no_access']}/file", json={"matter_id": mid}, headers=as_member(world["ben"])).status_code == 404
    assert client.post(f"/api/mail/inbox/{held['unknown_address']}/discard", json={}, headers=as_member(world["ben"])).status_code == 404   # not his
    gone = client.post(f"/api/mail/inbox/{held['no_access']}/discard", json={"reason": "sent to the wrong matter"}, headers=as_member(world["ben"]))
    assert gone.status_code == 200 and gone.json()["status"] == "discarded"
    with connect() as conn:
        rows = {r["inbox_id"]: r for r in conn.execute("SELECT inbox_id, status, raw IS NULL AS emptied FROM mail_inbox WHERE inbox_id = ANY(%s)", (list(held.values()),)).fetchall()}
    assert rows[held["no_address"]]["emptied"] and rows[held["no_access"]]["emptied"] and not rows[held["unknown_sender"]]["emptied"]
    assert held["no_access"] not in {i["inbox_id"] for i in client.get("/api/mail/inbox", headers=as_member(world["ben"])).json()["items"]}


def test_a_closed_matter_does_not_take_mail(client, world):
    mid = world["new_matter"]()
    address = _address(client, world, mid)
    boss = as_member(world["boss"])
    assert client.put("/api/settings/matters.closed_read_only", json={"value": True}, headers=boss).status_code == 200
    try:
        assert client.post(f"/api/matters/{mid}/close", json={"outcome": "Done"}, headers=as_member(world["lead"])).status_code == 200
        out = _send(client, _raw(world, f"ann.{world['tag']}@firm.example", address)).json()
        assert out["filed"] is False and out["reason"] == "matter_not_open"
    finally:
        assert client.put("/api/settings/matters.closed_read_only", json={"value": False}, headers=boss).status_code == 200
