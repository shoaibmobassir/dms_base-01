"""Plan 25, part C: the Outlook add-in's routes, used the way the add-in uses them (a one-time-ticket session).

Filing goes through the ordinary path (once per matter, attachments beside it, matter access at the moment of
filing); suggestions come from what the firm already filed and from the person's own matters, and offer only matters
the person can add documents to.
"""
from __future__ import annotations

import base64
import uuid
from email.message import EmailMessage

from app.api.security_headers import csp_for
from app.db.connection import connect
from tests.conftest import as_member
from tests.test_mail_connectors import space  # noqa: F401  (fixture: a team matter, Ann on it, Ben not)


def _bearer(client, member: str) -> dict[str, str]:
    ticket = client.post("/api/auth/handoff/ticket", headers=as_member(member)).json()["ticket"]
    token = client.post("/api/auth/handoff/exchange", json={"ticket": ticket}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _message(tag: str, subject: str = "Escrow release", reply_to: str | None = None) -> tuple[bytes, str]:
    m = EmailMessage()
    msg_id = f"<outlook-{uuid.uuid4().hex[:10]}@seller.example>"
    m["From"], m["To"] = "Kavya Iyer <kavya.addin@seller.example>", "counsel@firm.example"
    m["Subject"] = f"RE: {subject} {tag}" if reply_to else f"{subject} {tag}"
    m["Date"], m["Message-ID"] = "Wed, 14 Oct 2026 09:00:00 +0530", msg_id
    if reply_to:
        m["In-Reply-To"] = reply_to
    m.set_content(f"The escrow agent confirms release. {tag}")
    m.add_attachment(f"Escrow release letter {tag}", subtype="plain", filename=f"escrow-{tag}.txt")
    return m.as_bytes(), msg_id


def test_the_add_in_files_the_open_message_once_with_its_attachment(client, space):  # noqa: F811
    tag = uuid.uuid4().hex[:8]
    ann = _bearer(client, space["ann"])
    raw, msg_id = _message(tag)
    body = {"matter_id": space["matter"], "eml_base64": base64.b64encode(raw).decode()}
    first = client.post("/api/addin/outlook/file", headers=ann, json=body)
    assert first.status_code == 201, first.text
    assert first.json()["already"] is False and first.json()["doc_number"]
    again = client.post("/api/addin/outlook/file", headers=ann, json=body)
    assert again.status_code == 201 and again.json()["already"] is True and again.json()["document_id"] == first.json()["document_id"]
    with connect() as conn:
        mail = conn.execute("SELECT source, filed_by FROM emails WHERE document_id = %s", (first.json()["document_id"],)).fetchone()
        assert mail["source"] == "api" and mail["filed_by"] == space["ann"]
        attached = conn.execute("SELECT count(*) AS n FROM documents WHERE matter_id = %s AND title LIKE %s",
                                (space["matter"], f"escrow-{tag}%")).fetchone()["n"]
        assert attached == 1  # the attachment is its own document beside the email

    # Opening the same message again shows where it is filed; a reply in the same conversation is pointed there.
    status = client.get("/api/addin/outlook/suggest", headers=ann, params={"message_id": msg_id}).json()
    assert [f["matter_id"] for f in status["filed_in"]] == [space["matter"]]
    reply_raw, reply_id = _message(tag, reply_to=msg_id)
    hint = client.get("/api/addin/outlook/suggest", headers=ann, params={
        "message_id": reply_id, "subject": f"RE: Escrow release {tag}", "people": ["kavya.addin@seller.example"]}).json()
    assert hint["filed_in"] == [] and hint["suggestions"][0]["matter_id"] == space["matter"]
    assert hint["suggestions"][0]["reason"] == "Same conversation filed here"


def test_someone_outside_the_matter_neither_files_nor_finds_it(client, space):  # noqa: F811
    tag = uuid.uuid4().hex[:8]
    ben = _bearer(client, space["ben"])
    raw, msg_id = _message(tag)
    refused = client.post("/api/addin/outlook/file", headers=ben,
                          json={"matter_id": space["matter"], "eml_base64": base64.b64encode(raw).decode()})
    assert refused.status_code == 404  # a team matter Ben is not on: not even its existence
    with connect() as conn:
        title = conn.execute("SELECT title FROM matters WHERE matter_id = %s", (space["matter"],)).fetchone()["title"]
    assert client.get("/api/addin/outlook/matters", headers=ben, params={"q": title}).json()["items"] == []
    ann = _bearer(client, space["ann"])
    found = client.get("/api/addin/outlook/matters", headers=ann, params={"q": title}).json()["items"]
    assert [m["matter_id"] for m in found] == [space["matter"]]
    # Filed by Ann, still invisible to Ben's "where is this filed".
    client.post("/api/addin/outlook/file", headers=ann, json={"matter_id": space["matter"], "eml_base64": base64.b64encode(raw).decode()})
    assert client.get("/api/addin/outlook/suggest", headers=ben, params={"message_id": msg_id}).json()["filed_in"] == []


def test_the_add_in_pages_can_be_framed_by_office_and_load_office_js():
    policy = csp_for("/ui/addin/outlook.html")
    assert "https://appsforoffice.microsoft.com" in policy and "https://*.office.com" in policy and "frame-ancestors 'self'" in policy
    assert "frame-ancestors 'none'" in csp_for("/ui/matters")  # the web app itself is never framed
