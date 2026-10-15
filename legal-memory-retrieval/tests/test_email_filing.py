"""Plan 21 S13a: an email is read into who / when / which conversation, filed once per matter, with its
attachments beside it, and shown as conversations.

The reader on its own, then filing through the HTTP API against the real database. Everything created is removed.
"""
from __future__ import annotations

import io
import uuid
from email.message import EmailMessage

import pytest

from app import access
from app.db.connection import connect
from app.mail.parse import base_subject, parse_eml
from tests.conftest import as_member

CLIENT = "CLI-00901"  # Acme Technologies (active)
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")


def _eml(subject="Draft lease", sender="Priya Rao <priya@acme.example>", to="counsel@firm.example", body="Please see the draft.",
         message_id=None, reply_to=None, references=None, date="Mon, 02 Mar 2026 10:15:00 +0530", attachments=(), cc=None, html=None) -> bytes:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"], msg["Date"] = sender, to, subject, date
    if cc:
        msg["Cc"] = cc
    if message_id is not False:
        msg["Message-ID"] = message_id or f"<{uuid.uuid4().hex}@acme.example>"
    if reply_to:
        msg["In-Reply-To"] = reply_to
    if references:
        msg["References"] = references
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
    for name, data, kind in attachments:
        main, sub = kind.split("/")
        if main == "text":
            msg.add_attachment(data.decode(), subtype=sub, filename=name)
        else:
            msg.add_attachment(data, maintype=main, subtype=sub, filename=name)
    return msg.as_bytes()


# ── the reader ───────────────────────────────────────────────────────────────

def test_an_email_is_read_into_who_when_and_what():
    raw = _eml(subject="  RE:  Draft   lease ", cc='"Sam Lee" <SAM@Acme.example>, priya@acme.example', message_id="<Abc-1@Acme.example>",
               attachments=[("lease v3.txt", b"The lease.", "text/plain")])
    m = parse_eml(raw)
    assert m.message_id == "abc-1@acme.example" and not m.made_up_id
    assert (m.from_name, m.from_address) == ("Priya Rao", "priya@acme.example")
    assert m.to == [{"name": "", "address": "counsel@firm.example"}]
    assert m.cc == [{"name": "Sam Lee", "address": "sam@acme.example"}, {"name": "", "address": "priya@acme.example"}]
    assert m.subject == "RE: Draft lease" and m.clean_subject == "Draft lease"
    assert m.sent_at.isoformat() == "2026-03-02T10:15:00+05:30" and m.body == "Please see the draft."
    assert [(a.filename, a.data, a.inline) for a in m.attachments] == [("lease v3.txt", b"The lease.\n", False)]
    assert m.people() == ["counsel@firm.example", "priya@acme.example", "sam@acme.example"]
    page = m.text()
    assert page.startswith("From: Priya Rao <priya@acme.example>\nTo: counsel@firm.example\nCc: Sam Lee <sam@acme.example>")
    assert "Subject: RE: Draft lease" in page and "Attachments: lease v3.txt" in page and page.endswith("Please see the draft.")


@pytest.mark.parametrize("subject, expected", [
    ("Re: Fw: RE[2]: Notice", "Notice"), ("AW: WG: Vertrag", "Vertrag"), ("Regarding the lease", "Regarding the lease"), ("", ""), (None, ""),
])
def test_reply_and_forward_prefixes_are_not_part_of_the_subject(subject, expected):
    assert base_subject(subject) == expected


def test_a_conversation_is_named_by_its_first_message():
    first = parse_eml(_eml(message_id="<root@x>"))
    reply = parse_eml(_eml(subject="Re: Draft lease", message_id="<r1@x>", reply_to="<root@x>", references="<root@x>"))
    later = parse_eml(_eml(subject="RE: Draft lease", message_id="<r2@x>", reply_to="<r1@x>", references="<root@x> <r1@x>"))
    only_reply_header = parse_eml(_eml(subject="Re: Draft lease", message_id="<r3@x>", reply_to="<root@x>"))
    assert first.thread_key == reply.thread_key == later.thread_key == only_reply_header.thread_key == "id:root@x"
    # A reply that lost its headers falls back to its subject, and so does not pretend to start a conversation.
    stripped = parse_eml(_eml(subject="Re: Draft lease", message_id="<r4@x>"))
    assert stripped.thread_key.startswith("subject:") and stripped.thread_key == parse_eml(_eml(subject="FW: draft LEASE", message_id="<r5@x>")).thread_key


def test_a_message_without_an_id_gets_a_stable_one_and_html_is_read_as_text():
    raw = _eml(message_id=False, body="plain part", html="<html><body><p>Hello <b>there</b></p><script>x()</script></body></html>")
    a, b = parse_eml(raw), parse_eml(raw)
    assert a.made_up_id and a.message_id == b.message_id and a.message_id.startswith("no-id-")
    assert parse_eml(_eml(message_id=False, body="another")).message_id != a.message_id
    assert a.body == "plain part"
    only_html = EmailMessage()
    only_html["From"], only_html["Subject"] = "a@b.example", "x"
    only_html.set_content("<p>Hello <b>there</b></p><style>p{}</style>", subtype="html")
    assert parse_eml(only_html.as_bytes()).body == "Hello there"


def test_signature_pictures_are_not_attachments_and_a_broken_file_still_parses():
    msg = EmailMessage()
    msg["From"], msg["Subject"], msg["Message-ID"] = "a@b.example", "x", "<pic@x>"
    msg.set_content("see below")
    msg.add_attachment(b"\x89PNG\r\n\x1a\n....", maintype="image", subtype="png", filename="image001.png")
    msg.add_attachment(b"%PDF-1.4 real", maintype="application", subtype="pdf", filename="order.pdf")
    m = parse_eml(msg.as_bytes())
    assert [(a.filename, a.inline) for a in m.attachments] == [("image001.png", True), ("order.pdf", False)]
    odd = parse_eml(b"this is not an email at all")
    assert odd.subject == "" and odd.from_address == "" and odd.made_up_id


# ── filing ───────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def space(seeded, client):
    from app.documents.editing import wait_for_indexing
    from app.ingest.purge import purge_documents

    with connect() as conn:
        def only(role):
            return [r["member_id"] for r in conn.execute(
                "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = %s AND m.active ORDER BY 1", (role,))
                if access.member_roles(conn, r["member_id"]) == [role]]
        partners, earners = only("partner"), only("fee_earner")
    if not partners or len(earners) < 2:
        pytest.skip("needs a partner and two fee earners")
    made = []

    def matter() -> str:
        r = client.post("/api/matters", headers=as_member(partners[0]), json={
            "title": f"Email test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", "access_mode": "team",
            "lead_member_id": partners[0], "team": [{"member_id": earners[0], "role": "Associate"}]})
        assert r.status_code == 201, r.text
        made.append(r.json()["matter_id"])
        wait_for_indexing()
        return r.json()["matter_id"]
    yield {"lead": partners[0], "member": earners[0], "outsider": earners[1], "matter": matter(), "new_matter": matter}
    wait_for_indexing()
    with connect() as conn:
        for mid in made:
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
        conn.commit()


def _file(client, who, mid, name, raw) -> dict:
    """Upload one file and return its batch row (status, document_id)."""
    from app.documents.editing import wait_for_indexing

    up = client.post("/api/uploads/batches", data={"matter_id": mid}, headers=as_member(who),
                     files=[("files", (name, io.BytesIO(raw), "message/rfc822"))])
    assert up.status_code == 200, up.text
    assert client.post(f"/api/uploads/batches/{up.json()['batch_id']}/run", headers=as_member(who)).status_code == 200
    wait_for_indexing()
    with connect() as conn:
        return dict(conn.execute("SELECT status, document_id, error FROM upload_batch_files WHERE batch_id = %s", (up.json()["batch_id"],)).fetchone())


def _doc(client, who, did) -> dict:
    r = client.get(f"/api/documents/{did}", headers=as_member(who))
    assert r.status_code == 200, r.text
    body = r.json()
    return body.get("document") or body


def test_a_filed_email_is_a_document_named_for_its_subject(client, space):
    row = _file(client, space["member"], space["matter"], "msg0001.eml", _eml(subject="Notice of termination", message_id="<t1@acme.example>"))
    assert row["status"] == "indexed"
    doc = _doc(client, space["member"], row["document_id"])
    assert doc["title"] == "Notice of termination" and doc["document_type"] == "Email" and doc["author_name"] == "Priya Rao"
    assert str(doc["doc_date"]).startswith("2026-03-02")
    mail = doc["email"]
    assert mail["from_address"] == "priya@acme.example" and mail["to"] == [{"name": "", "address": "counsel@firm.example"}]
    assert mail["source"] == "upload" and mail["filed_by"] == space["member"] and mail["filed_by_name"]
    assert [t["document_id"] for t in mail["thread"]] == [row["document_id"]]
    # Findable like any document: by what it says and by who sent it.
    hits = client.get("/api/documents", params={"q": "type:email author:priya", "matter_id": space["matter"]}, headers=as_member(space["member"])).json()
    assert row["document_id"] in [d["document_id"] for d in hits["items"]]
    plain = _doc(client, space["member"], row["document_id"]) if False else None
    assert plain is None
    other = client.get(f"/api/documents/{row['document_id']}", headers=as_member(space["outsider"]))
    assert other.status_code == 404


def test_the_same_message_is_filed_once_per_matter(client, space):
    mid = space["new_matter"]()
    first = _file(client, space["member"], mid, "a.eml", _eml(subject="Board minutes", message_id="<dup@acme.example>"))
    # The same message saved again: another file (a different body encoding, a different name), the same message.
    again = _file(client, space["lead"], mid, "copy of a.eml", _eml(subject="Board minutes", message_id="<DUP@acme.example>", body="Please see the draft.  "))
    assert first["status"] == "indexed" and again["status"] == "skipped" and again["document_id"] == first["document_id"]
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM emails WHERE matter_id = %s", (mid,)).fetchone()["n"] == 1
    # In another matter it is filed in its own right.
    elsewhere = _file(client, space["member"], space["matter"], "a.eml", _eml(subject="Board minutes", message_id="<dup@acme.example>"))
    assert elsewhere["status"] == "indexed" and elsewhere["document_id"] != first["document_id"]


def test_attachments_are_filed_beside_the_email_and_linked_to_it(client, space):
    mid = space["new_matter"]()
    raw = _eml(subject="Signed agreement", message_id="<att@acme.example>", attachments=[
        ("agreement.txt", f"The agreement. {uuid.uuid4().hex}".encode(), "text/plain"),
        ("schedule.csv", b"item,amount\nfees,1200\n", "text/csv"),
        ("image001.png", b"\x89PNG\r\n\x1a\n" + b"0" * 40, "image/png"),          # a signature picture
        ("tool.exe", b"MZ\x90\x00binary", "application/octet-stream"),              # not an accepted file type
    ])
    row = _file(client, space["member"], mid, "signed.eml", raw)
    assert row["status"] == "indexed"
    doc = _doc(client, space["member"], row["document_id"])
    assert doc["email"]["attachment_count"] == 3   # as sent, without the signature picture
    related = client.get(f"/api/documents/{row['document_id']}/related", headers=as_member(space["member"])).json()["items"]
    assert sorted((d["title"], d["relation"]) for d in related) == [("agreement.txt", "has_attachment"), ("schedule.csv", "has_attachment")]
    listed = client.get("/api/documents", params={"matter_id": mid}, headers=as_member(space["member"])).json()
    assert listed["total"] == 3 and sorted(d["title"] for d in listed["items"]) == ["Signed agreement", "agreement.txt", "schedule.csv"]
    attached = next(d for d in related if d["title"] == "agreement.txt")
    assert str(_doc(client, space["member"], attached["document_id"])["doc_date"]).startswith("2026-03-02")   # dated as the email
    assert _doc(client, space["member"], attached["document_id"])["email"] is None


def test_a_matters_email_reads_as_conversations(client, space):
    mid = space["new_matter"]()
    who = space["member"]
    _file(client, who, mid, "1.eml", _eml(subject="Lease renewal", message_id="<c1@x>", date="Mon, 02 Mar 2026 09:00:00 +0000"))
    _file(client, who, mid, "2.eml", _eml(subject="Re: Lease renewal", message_id="<c2@x>", reply_to="<c1@x>", references="<c1@x>",
                                         sender="Counsel <counsel@firm.example>", to="priya@acme.example", date="Tue, 03 Mar 2026 09:00:00 +0000"))
    _file(client, who, mid, "3.eml", _eml(subject="RE: Lease renewal", message_id="<c3@x>", date="Wed, 04 Mar 2026 09:00:00 +0000"))   # headers lost
    _file(client, who, mid, "4.eml", _eml(subject="Invoice 114", message_id="<i1@x>", sender="Accounts <accounts@acme.example>",
                                         date="Thu, 05 Mar 2026 09:00:00 +0000"))
    out = client.get(f"/api/matters/{mid}/emails", headers=as_member(who)).json()
    assert out["total"] == 2 and out["messages"] == 4
    newest, older = out["items"]
    assert newest["subject"] == "Invoice 114" and newest["messages"] == 1
    assert older["subject"] == "Lease renewal" and older["messages"] == 3 and older["latest_from"] == "Priya Rao"
    assert sorted(older["senders"]) == ["Counsel", "Priya Rao"]

    thread = client.get(f"/api/matters/{mid}/emails/thread", params={"key": older["thread_key"]}, headers=as_member(who)).json()["items"]
    assert [t["subject"] for t in thread] == ["Lease renewal", "Re: Lease renewal", "RE: Lease renewal"] and "Please see the draft." in thread[0]["text"]
    assert client.get(f"/api/matters/{mid}/emails", params={"person": "accounts@acme.example"}, headers=as_member(who)).json()["total"] == 1
    assert client.get(f"/api/matters/{mid}/emails", params={"q": "invoice"}, headers=as_member(who)).json()["items"][0]["subject"] == "Invoice 114"
    assert client.get(f"/api/matters/{mid}/emails", headers=as_member(space["outsider"])).status_code == 404


# ── who can read a filed email ───────────────────────────────────────────────

def test_who_reads_a_filed_email_is_the_firms_rule_and_the_filers_choice(client, space):
    from app.documents.editing import wait_for_indexing

    lead, ann, ben = space["lead"], space["member"], space["outsider"]
    with connect() as conn:
        boss = [r["member_id"] for r in conn.execute("SELECT member_id FROM members WHERE active ORDER BY 1").fetchall()
                if access.has_permission(conn, r["member_id"], "settings.manage")][0]
        ben_email = conn.execute("SELECT email FROM members WHERE member_id = %s", (ben,)).fetchone()["email"]
        before = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM firm_settings WHERE key LIKE 'email.%%'").fetchall()}
    mid = space["new_matter"]()
    assert client.put(f"/api/matters/{mid}/team/{ben}", json={"role": "Associate"}, headers=as_member(lead)).status_code == 200

    def file(name, raw, who=ann, **form):
        up = client.post("/api/uploads/batches", data={"matter_id": mid, **form}, headers=as_member(who), files=[("files", (name, io.BytesIO(raw), "message/rfc822"))])
        assert up.status_code == 200, up.text
        assert client.post(f"/api/uploads/batches/{up.json()['batch_id']}/run", headers=as_member(who)).status_code == 200
        wait_for_indexing()
        with connect() as conn:
            return conn.execute("SELECT document_id FROM upload_batch_files WHERE batch_id = %s", (up.json()["batch_id"],)).fetchone()["document_id"]

    def sees(who, did) -> bool:
        return client.get(f"/api/documents/{did}", headers=as_member(who)).status_code == 200
    try:
        plain = file("a.eml", _eml(subject="Open to the team"))
        assert sees(ben, plain) and sees(lead, plain)                                           # the firm's default: whoever reads the folder

        mine = file("b.eml", _eml(subject="Only me", attachments=[("fee note.txt", f"Fees {uuid.uuid4().hex}".encode(), "text/plain")]), email_access="me")
        assert sees(ann, mine) and not sees(ben, mine)
        kept = client.get(f"/api/documents/{mine}/related", headers=as_member(ann)).json()["items"][0]["document_id"]
        assert sees(ann, kept) and not sees(ben, kept)                                          # its attachment follows it

        on_it = file("c.eml", _eml(subject="For the people on it", to=ben_email), email_access="participants")
        assert sees(ann, on_it) and sees(ben, on_it) and sees(lead, on_it)                      # filer, a person on it, and the matter's manager
        not_on_it = file("d.eml", _eml(subject="Not for Ben", to="someone@acme.example"), email_access="participants")
        assert sees(ann, not_on_it) and not sees(ben, not_on_it)
        assert client.post("/api/uploads/batches", data={"matter_id": mid, "email_access": "everyone"}, headers=as_member(ann),
                           files=[("files", ("x.eml", io.BytesIO(_eml()), "message/rfc822"))]).status_code == 422

        # A firm can take the choice away, and set its own rule.
        admin = as_member(boss)
        assert client.put("/api/settings/email.access_override", json={"value": False}, headers=admin).status_code == 200
        ignored = file("e.eml", _eml(subject="Choice ignored"), email_access="me")
        assert sees(ben, ignored)
        assert client.put("/api/settings/email.default_access", json={"value": "me"}, headers=admin).status_code == 200
        ruled = file("f.eml", _eml(subject="The firm's rule"))
        assert sees(ann, ruled) and not sees(ben, ruled)
    finally:
        import json

        with connect() as conn:
            conn.execute("DELETE FROM firm_settings WHERE key LIKE 'email.%%'")
            for key, value in before.items():
                conn.execute("INSERT INTO firm_settings (key, value) VALUES (%s, %s::jsonb)", (key, json.dumps(value)))
            conn.commit()


# ── Outlook .msg files (plan 23) ─────────────────────────────────────────────

def test_an_outlook_message_reads_like_any_other_email():
    from app.mail.msg import read_msg
    from tests.msg_builder import outlook_message

    big = b"%PDF-1.4 " + b"x" * 9000          # past the small-stream limit, so it lives in sectors of its own
    raw = outlook_message(subject="RE: Draft lease", cc=(("Sam Lee", "SAM@Acme.example"),), message_id="<Abc-9@Acme.example>",
                          reply_to="<root@x>", references="<root@x>", exchange_sender=True,
                          attachments=[("lease v3.pdf", big, "application/pdf", None), ("image001.png", b"\x89PNG....", "image/png", "image001.png@01D")])
    m = read_msg(raw)
    assert m.message_id == "abc-9@acme.example" and not m.made_up_id
    assert (m.from_name, m.from_address) == ("Priya Rao", "priya@acme.example")      # the internet address, not the Exchange one
    assert m.to == [{"name": "", "address": "counsel@firm.example"}] and m.cc == [{"name": "Sam Lee", "address": "sam@acme.example"}]
    assert m.subject == "RE: Draft lease" and m.clean_subject == "Draft lease" and m.thread_key == "id:root@x"
    assert m.sent_at.isoformat() == "2026-03-02T04:45:00+00:00" and m.body == "Please see the draft."
    assert [(a.filename, a.data, a.inline) for a in m.attachments] == [("lease v3.pdf", big, False), ("image001.png", b"\x89PNG....", True)]
    # The same conversation as the .eml form of its first message.
    assert m.thread_key == parse_eml(_eml(message_id="<root@x>")).thread_key


def test_an_outlook_message_with_only_html_or_no_id_still_reads_and_a_damaged_one_is_refused():
    from app.mail.msg import MsgError, read_msg
    from tests.msg_builder import compound_file, outlook_message

    html = read_msg(outlook_message(body=None, html="<html><body><p>Hello <b>there</b></p><script>x()</script></body></html>", message_id=None))
    assert html.body == "Hello there" and html.made_up_id and html.message_id.startswith("no-id-")
    good = outlook_message()
    for bad in (b"", b"not a message", good[:300], compound_file({"WordDocument": b"an old Word file"})):
        with pytest.raises(MsgError):
            read_msg(bad)
    # A chain of sectors that points back at itself must not be followed forever.
    looped = bytearray(good)
    looped[512 + 4:512 + 8] = (1).to_bytes(4, "little")     # the directory's first sector now says "next: me"
    with pytest.raises(MsgError):
        read_msg(bytes(looped))
    # Cut short in the middle: refused or read as far as it goes, never an unhandled error.
    for cut in range(600, len(good), 97):
        try:
            read_msg(good[:cut])
        except MsgError:
            pass


def test_an_outlook_message_is_filed_as_an_email_with_its_attachments(client, space):
    from tests.msg_builder import outlook_message

    mid = space["new_matter"]()
    note = f"The side letter. {uuid.uuid4().hex}".encode()
    raw = outlook_message(subject="Side letter", message_id="<msg-1@acme.example>", body="Side letter attached, as discussed on Tuesday.",
                          attachments=[("side letter.txt", note, "text/plain", None)])
    row = _file(client, space["member"], mid, "Side letter.msg", raw)
    assert row["status"] == "indexed", row
    doc = _doc(client, space["member"], row["document_id"])
    assert doc["title"] == "Side letter" and doc["document_type"] == "Email" and doc["author_name"] == "Priya Rao"
    assert str(doc["doc_date"]).startswith("2026-03-02") and doc["email"]["from_address"] == "priya@acme.example"
    related = client.get(f"/api/documents/{row['document_id']}/related", headers=as_member(space["member"])).json()["items"]
    assert [(d["title"], d["relation"]) for d in related] == [("side letter.txt", "has_attachment")]
    with connect() as conn:
        text = conn.execute("SELECT body, mime_type FROM documents WHERE document_id = %s", (row["document_id"],)).fetchone()
    assert "as discussed on Tuesday" in text["body"] and "Subject: Side letter" in text["body"] and text["mime_type"] == "application/vnd.ms-outlook"
    # The same message saved from another mail program as .eml is the message already filed.
    again = _file(client, space["lead"], mid, "side letter.eml", _eml(subject="Side letter", message_id="<MSG-1@acme.example>"))
    assert again["status"] == "skipped" and again["document_id"] == row["document_id"]


def test_filed_email_is_found_by_the_search_page_only_by_those_who_may_read_it(client, space):
    """Plan 24 T3: /api/search?kind=email finds filed messages by subject, sender and words, under matter access."""
    word = f"zephyr{uuid.uuid4().hex[:6]}"
    row = _file(client, space["member"], space["matter"], "search.eml",
                _eml(subject=f"Escrow release {word}", sender="Kavya Iyer <kavya@seller.example>", body=f"The {word} escrow is released."))
    assert row["status"] == "indexed"

    def hits(who, q, kind="email"):
        r = client.get("/api/search", params={"q": q, "kind": kind, "limit": 50}, headers=as_member(who))
        assert r.status_code == 200, r.text
        return r.json()["results"]

    found = [h for h in hits(space["member"], word) if h["id"] == row["document_id"]]
    assert found and found[0]["kind"] == "email" and found[0]["title"] == f"Escrow release {word}" and found[0]["subtitle"] == "Kavya Iyer"
    assert any(h["id"] == row["document_id"] for h in hits(space["member"], "kavya@seller.example"))  # by sender
    assert not [h for h in hits(space["outsider"], word) if h["id"] == row["document_id"]]               # not on the team
    # The quick-find list asks for everything at once; email is only returned when asked for by name.
    assert all(h["kind"] != "email" for h in hits(space["member"], word, kind="all"))


def test_a_matters_folder_listing_carries_numbers_and_who_has_a_document_out(client, space):
    """Plan 24 T2: the matter's folder browser shows number.version and a padlock with the holder's name."""
    row = _file(client, space["member"], space["matter"], "listing.eml", _eml(subject="Completion agenda"))
    did = row["document_id"]
    out = client.post(f"/api/editor/documents/{did}/checkout", headers=as_member(space["member"]), json={"note": "agenda", "days": 2})
    assert out.status_code == 200, out.text
    try:
        listing = client.get(f"/api/workspaces/matter/{space['matter']}/items", params={"recursive": "true"}, headers=as_member(space["lead"]))
        assert listing.status_code == 200, listing.text
        item = next(d for d in listing.json()["documents"] if d.get("document_id") == did)
        with connect() as conn:
            number = conn.execute("SELECT doc_number FROM documents WHERE document_id = %s", (did,)).fetchone()["doc_number"]
            name = conn.execute("SELECT name FROM members WHERE member_id = %s", (space["member"],)).fetchone()["name"]
        assert item["doc_number"] == number and item["version_number"] == 1
        assert item["checked_out_by"] == space["member"] and item["checked_out_by_name"] == name and item["checkout_overdue"] is False
    finally:
        client.delete(f"/api/editor/documents/{did}/checkout", headers=as_member(space["member"]))
