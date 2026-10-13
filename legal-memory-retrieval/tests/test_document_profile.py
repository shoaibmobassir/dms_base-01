"""Plan 21 S7: document profiles: set at upload, inherited from the folder, edited one at a time or in bulk."""
from __future__ import annotations

import io
import json
import uuid

import pytest

from app import access
from app.db.connection import connect
from tests.conftest import as_member

CLIENT = "CLI-00901"
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")


@pytest.fixture(scope="module")
def cast(seeded):
    with connect() as conn:
        def holders(role):
            return [r["member_id"] for r in conn.execute(
                "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = %s AND m.active ORDER BY 1", (role,))]
        partners = [m for m in holders("partner") if access.has_permission(conn, m, "matters.create")
                    and not access.has_permission(conn, m, "walls.manage")]
        earners = [m for m in holders("fee_earner") if not access.has_permission(conn, m, "walls.manage")]
        admins = [m for m in holders("firm_admin") if access.has_permission(conn, m, "settings.manage")]
    if not partners or len(earners) < 2 or not admins:
        pytest.skip("needs a partner, two fee earners and an admin")
    return {"partner": partners[0], "associate": earners[0], "outsider": earners[1], "admin": admins[0]}


@pytest.fixture
def matter(client, cast, batch_cleanup, document_cleanup):
    """A team-only matter led by the partner with the associate on it, made from the Litigation template."""
    r = client.post("/api/matters", headers=as_member(cast["partner"]), json={
        "title": f"Doc profile test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Disputes", "matter_type": "Litigation",
        "template_id": "TPL-LITIGATION", "team": [{"member_id": cast["associate"], "role": "Associate"}]})
    assert r.status_code == 201, r.text
    mid = r.json()["matter_id"]
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    yield mid
    wait_for_indexing()
    from app.ingest.purge import purge_documents, purge_upload_batches

    purge_upload_batches(batch_cleanup)
    batch_cleanup.clear()
    with connect() as conn:
        left = [r["document_id"] for r in conn.execute("SELECT document_id FROM documents WHERE matter_id = %s", (mid,)).fetchall()]
        if left:
            with conn.transaction():
                purge_documents(conn, left)
        document_cleanup.clear()
        conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
        for t in _MATTER_TABLES:
            conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        conn.commit()


def _upload(client, member, matter_id, names, *, folder="", profile=None, expect=200):
    data = {"matter_id": matter_id, "folder_prefix": folder}
    if profile is not None:
        data["profile"] = profile if isinstance(profile, str) else json.dumps(profile)
    r = client.post("/api/uploads/batches", data=data, headers=as_member(member),
                    files=[("files", (n, io.BytesIO(f"contents of {n} {uuid.uuid4().hex}".encode()), "text/plain")) for n in names])
    assert r.status_code == expect, r.text
    return r


def _docs(client, member, batch, batch_cleanup) -> dict[str, dict]:
    """Run the batch and return its documents by file name."""
    bid = batch.json()["batch_id"]
    batch_cleanup.append(bid)
    run = client.post(f"/api/uploads/batches/{bid}/run", headers=as_member(member))
    assert run.status_code == 200, run.text
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    with connect() as conn:
        rows = conn.execute(
            """SELECT f.relative_path, d.document_id, d.title, d.document_type, d.status, d.doc_date, d.author_name, d.profile, d.folder_path
               FROM upload_batch_files f JOIN documents d ON d.document_id = f.document_id WHERE f.batch_id = %s""", (bid,)).fetchall()
    assert rows, "the batch created no documents"
    return {r["title"]: r for r in rows}


def _ingest(client, member, matter_id, title="A note"):
    r = client.post("/api/documents/ingest", headers=as_member(member), json={"title": title, "matter_id": matter_id, "body": f"text {uuid.uuid4().hex}", "document_type": "Note"})
    assert r.status_code == 200, r.text
    from app.documents.editing import wait_for_indexing

    wait_for_indexing()
    return r.json()["document_id"]


# ── at upload ────────────────────────────────────────────────────────────────

def test_the_product_ships_document_fields(client, cast):
    fields = {f["field_key"]: f for f in client.get("/api/profile-fields?scope=document", headers=as_member(cast["associate"])).json()["items"]}
    for key in ("description", "confidentiality", "privileged", "language", "parties", "executed_on", "filed_on", "court_filing_ref",
                "received_from", "previous_system_ref"):
        assert fields[key]["is_system"], key


def test_what_the_uploader_says_is_on_every_document_of_the_batch(client, cast, matter, batch_cleanup):
    said = {"document_type": "pleading", "status": "Filed", "doc_date": "2026-03-14", "author_name": "Senior Counsel",
            "profile": {"filed_on": "2026-03-15", "court_filing_ref": "DIARY 4471/2026", "confidentiality": "confidential", "parties": ["A Ltd", "B Ltd"]}}
    docs = _docs(client, cast["associate"], _upload(client, cast["associate"], matter, ["plaint.txt", "vakalatnama.txt"], profile=said), batch_cleanup)
    assert set(docs) == {"plaint.txt", "vakalatnama.txt"}
    for d in docs.values():
        assert d["document_type"] == "Pleading" and d["status"] == "Filed" and d["doc_date"].isoformat() == "2026-03-14"   # the list's own wording
        assert d["author_name"] == "Senior Counsel"
        assert d["profile"] == {"filed_on": "2026-03-15", "court_filing_ref": "DIARY 4471/2026", "confidentiality": "confidential", "parties": ["A Ltd", "B Ltd"]}


def test_without_a_word_a_document_is_an_unclassed_draft_dated_today(client, cast, matter, batch_cleanup):
    d = _docs(client, cast["associate"], _upload(client, cast["associate"], matter, ["loose.txt"]), batch_cleanup)["loose.txt"]
    with connect() as conn:
        today = conn.execute("SELECT current_date AS d").fetchone()["d"]
    assert d["document_type"] == "Uploaded" and d["status"] == "Draft" and d["doc_date"] == today and d["profile"] == {}


@pytest.mark.parametrize(
    "profile",
    [
        "not json",
        "[1, 2]",
        {"document_type": "Not a class"},
        {"status": "Lost"},
        {"doc_date": "14 March"},
        {"title": "same name for all"},
        {"profile": {"no_such_field": 1}},
        {"profile": {"filed_on": "soon"}},
        {"profile": {"confidentiality": "top secret"}},
    ],
)
def test_a_bad_upload_profile_is_refused_before_anything_is_stored(client, cast, matter, profile):
    with connect() as conn:
        before = conn.execute("SELECT count(*) AS n FROM upload_batches WHERE matter_id = %s", (matter,)).fetchone()["n"]
    _upload(client, cast["associate"], matter, ["x.txt"], profile=profile, expect=422)
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM upload_batches WHERE matter_id = %s", (matter,)).fetchone()["n"] == before


def test_a_folder_gives_documents_filed_in_it_their_class(client, cast, matter, batch_cleanup):
    # The template's Correspondence folder is for email: anything dropped there (or below) starts as Email…
    d = _docs(client, cast["associate"], _upload(client, cast["associate"], matter, ["from-client.txt"], folder="Correspondence/Client"), batch_cleanup)
    assert d["from-client.txt"]["document_type"] == "Email" and d["from-client.txt"]["folder_path"] == "Correspondence/Client"
    # …unless the uploader says otherwise.
    d = _docs(client, cast["associate"], _upload(client, cast["associate"], matter, ["attachment.txt"], folder="Correspondence/Client",
                                                 profile={"document_type": "Contract"}), batch_cleanup)
    assert d["attachment.txt"]["document_type"] == "Contract"
    # A folder with its own defaults: nearest folder wins, parents fill the gaps.
    with connect() as conn:
        conn.execute("""UPDATE workspace_folders SET default_class = 'Order / judgment', default_profile = '{"confidentiality": "normal", "language": "en"}'::jsonb
                        WHERE container_kind = 'matter' AND container_id = %s AND path = 'Orders and judgments'""", (matter,))
        conn.execute("""INSERT INTO workspace_folders (container_kind, container_id, path, default_profile)
                        VALUES ('matter', %s, 'Orders and judgments/Interim', '{"language": "hi"}'::jsonb)""", (matter,))
        conn.commit()
    d = _docs(client, cast["associate"], _upload(client, cast["associate"], matter, ["order.txt"], folder="Orders and judgments/Interim",
                                                 profile={"profile": {"court_filing_ref": "IA 12/2026"}}), batch_cleanup)["order.txt"]
    assert d["document_type"] == "Order / judgment"
    assert d["profile"] == {"language": "hi", "confidentiality": "normal", "court_filing_ref": "IA 12/2026"}


# ── reading and editing ──────────────────────────────────────────────────────

def test_edit_a_documents_profile(client, cast, matter):
    doc = _ingest(client, cast["associate"], matter, "Draft reply")
    h = as_member(cast["associate"])
    r = client.patch(f"/api/documents/{doc}/profile", headers=h, json={"changes": {
        "title": "  Reply to   notice ", "document_type": "Correspondence", "status": "final", "doc_date": "2026-02-01", "author_name": "A. Associate",
        "profile": {"description": "Our reply to the legal notice", "privileged": True, "language": "en", "received_from": ""}}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["title"], body["document_type"], body["status"], body["doc_date"]) == ("Reply to notice", "Correspondence", "Final", "2026-02-01")
    assert body["profile"] == {"description": "Our reply to the legal notice", "privileged": True, "language": "en"}
    shown = {f["field_key"]: f for s in body["profile_sections"] for f in s["fields"]}
    assert shown["language"]["display"] == "English" and shown["privileged"]["display"] == "Yes"

    # The document page and the profile endpoint agree; the history and the audit trail have old and new values.
    detail = client.get(f"/api/documents/{doc}?lean=true", headers=h).json()
    assert detail["title"] == "Reply to notice" and detail["profile"]["privileged"] is True and detail["profile_sections"]
    assert client.get(f"/api/documents/{doc}/profile", headers=h).json()["profile"] == body["profile"]
    with connect() as conn:
        event = conn.execute("SELECT detail FROM document_events WHERE document_id = %s AND action = 'profile.change' ORDER BY seq DESC LIMIT 1", (doc,)).fetchone()["detail"]
        audit_row = conn.execute("SELECT detail FROM audit_events WHERE object_id = %s AND action = 'document.profile_changed' ORDER BY seq DESC LIMIT 1", (doc,)).fetchone()["detail"]
    assert event["status"] == {"from": "Draft", "to": "Final"} and event["title"]["to"] == "Reply to notice"
    assert audit_row["profile.privileged"] == {"from": "None", "to": "True"}

    # Only what is named changes; clearing a field removes it; nothing to change writes nothing.
    r = client.patch(f"/api/documents/{doc}/profile", headers=h, json={"changes": {"profile": {"language": None, "parties": ["X"]}}})
    assert r.json()["profile"] == {"description": "Our reply to the legal notice", "privileged": True, "parties": ["X"]} and r.json()["status"] == "Final"
    with connect() as conn:
        n = conn.execute("SELECT count(*) AS n FROM document_events WHERE document_id = %s AND action = 'profile.change'", (doc,)).fetchone()["n"]
    assert client.patch(f"/api/documents/{doc}/profile", headers=h, json={"changes": {"status": "Final", "profile": {"parties": ["X"]}}}).status_code == 200
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM document_events WHERE document_id = %s AND action = 'profile.change'", (doc,)).fetchone()["n"] == n


@pytest.mark.parametrize(
    "changes",
    [
        {"title": ""},
        {"title": "x" * 501},
        {"document_type": "Nonsense"},
        {"status": "Done"},
        {"doc_date": "tomorrow"},
        {"matter_id": "MTR-1923-00001"},          # moving a document is not a profile edit
        {"profile": {"unknown": 1}},
        {"profile": {"executed_on": "31/12/2026"}},
        {"profile": "not an object"},
    ],
)
def test_bad_edits_are_refused(client, cast, matter, changes):
    doc = _ingest(client, cast["associate"], matter)
    r = client.patch(f"/api/documents/{doc}/profile", headers=as_member(cast["associate"]), json={"changes": changes})
    assert r.status_code == 422, r.text


def test_only_people_who_can_edit_the_document_change_its_profile(client, cast, matter):
    doc = _ingest(client, cast["associate"], matter)
    outsider = as_member(cast["outsider"])
    # Someone off the matter cannot see the profile or change it, and cannot tell the document exists.
    assert client.get(f"/api/documents/{doc}/profile", headers=outsider).status_code == 404
    assert client.patch(f"/api/documents/{doc}/profile", headers=outsider, json={"changes": {"status": "Final"}}).status_code == 404
    with connect() as conn:
        assert conn.execute("SELECT status FROM documents WHERE document_id = %s", (doc,)).fetchone()["status"] != "Final"


def test_a_document_in_the_trash_is_not_edited(client, cast, matter):
    doc = _ingest(client, cast["associate"], matter)
    p = as_member(cast["partner"])
    assert client.post(f"/api/documents/{doc}/archive", headers=p, json={"reason": "duplicate"}).status_code == 200
    r = client.patch(f"/api/documents/{doc}/profile", headers=p, json={"changes": {"status": "Final"}})
    assert r.status_code in (404, 409)


def test_a_class_retired_from_the_list_stays_on_documents_that_have_it(client, cast, matter):
    admin, h = as_member(cast["admin"]), as_member(cast["associate"])
    label = f"Affidavit {uuid.uuid4().hex[:5]}"
    made = client.post("/api/lookups/document_class/values", json={"label": label}, headers=admin)
    assert made.status_code == 201
    key = made.json()["value_key"]
    try:
        doc = _ingest(client, cast["associate"], matter)
        assert client.patch(f"/api/documents/{doc}/profile", headers=h, json={"changes": {"document_type": label}}).json()["document_type"] == label
        client.patch(f"/api/lookups/document_class/values/{key}", json={"active": False}, headers=admin)
        # Still valid where it already is (other fields can be edited alongside)…
        assert client.patch(f"/api/documents/{doc}/profile", headers=h, json={"changes": {"document_type": label, "status": "Final"}}).status_code == 200
        # …but not newly chosen.
        other = _ingest(client, cast["associate"], matter)
        assert client.patch(f"/api/documents/{other}/profile", headers=h, json={"changes": {"document_type": label}}).status_code == 422
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM lookup_values WHERE list_key = 'document_class' AND value_key = %s", (key,))
            conn.commit()


# ── many at once ─────────────────────────────────────────────────────────────

def test_bulk_edit_says_which_documents_changed(client, cast, matter, walls):
    a, b = _ingest(client, cast["associate"], matter, "One"), _ingest(client, cast["associate"], matter, "Two")
    walled = walls[0].document_id if walls[0].outsider == cast["associate"] else None
    ids = [a, b, "DOC-NOSUCHDOC1"] + ([walled] if walled else [])
    r = client.post("/api/documents/profile/bulk", headers=as_member(cast["associate"]), json={
        "document_ids": ids, "changes": {"document_type": "Evidence / exhibit", "profile": {"confidentiality": "privileged"}}})
    assert r.status_code == 200, r.text
    out = r.json()
    by = {x["document_id"]: x for x in out["results"]}
    assert out["requested"] == len(ids) and out["changed"] == 2 and out["failed"] == len(ids) - 2
    assert by[a] == {"document_id": a, "ok": True, "changed": True} and by[b]["ok"]
    assert by["DOC-NOSUCHDOC1"]["ok"] is False
    if walled:  # a document behind a wall fails like one that does not exist
        assert by[walled]["error"] == by["DOC-NOSUCHDOC1"]["error"]
    with connect() as conn:
        rows = conn.execute("SELECT document_type, profile FROM documents WHERE document_id = ANY(%s)", ([a, b],)).fetchall()
    assert all(r["document_type"] == "Evidence / exhibit" and r["profile"] == {"confidentiality": "privileged"} for r in rows)
    # Doing it again changes nothing.
    again = client.post("/api/documents/profile/bulk", headers=as_member(cast["associate"]), json={
        "document_ids": [a, b], "changes": {"document_type": "Evidence / exhibit"}}).json()
    assert again["changed"] == 0 and again["failed"] == 0


def test_a_bad_bulk_value_changes_nothing(client, cast, matter):
    a = _ingest(client, cast["associate"], matter)
    h = as_member(cast["associate"])
    for changes in ({"status": "Nope"}, {"profile": {"zzz": 1}}, {"title": "Same"}, {}):
        r = client.post("/api/documents/profile/bulk", headers=h, json={"document_ids": [a], "changes": changes})
        assert r.status_code == 422, changes
    assert client.post("/api/documents/profile/bulk", headers=h, json={"document_ids": [], "changes": {"status": "Final"}}).status_code == 422
    assert client.post("/api/documents/profile/bulk", headers=h, json={"document_ids": [f"DOC-{i}" for i in range(501)], "changes": {"status": "Final"}}).status_code == 422


# ── finding by profile ───────────────────────────────────────────────────────

def test_the_list_filters_by_status_and_finds_by_profile_values(client, cast, matter):
    token = f"EXH-{uuid.uuid4().hex[:8].upper()}"
    a, b = _ingest(client, cast["associate"], matter, "Exhibit A"), _ingest(client, cast["associate"], matter, "Exhibit B")
    h = as_member(cast["associate"])
    client.patch(f"/api/documents/{a}/profile", headers=h, json={"changes": {"status": "Filed", "profile": {"court_filing_ref": token}}})
    found = client.get("/api/documents", params={"q": token, "matter_id": matter}, headers=h).json()["items"]
    assert [d["document_id"] for d in found] == [a] and found[0]["profile"]["court_filing_ref"] == token
    filed = {d["document_id"] for d in client.get("/api/documents", params={"matter_id": matter, "status": "filed"}, headers=h).json()["items"]}
    assert a in filed and b not in filed
