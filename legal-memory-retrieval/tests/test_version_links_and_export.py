"""A citation keeps opening the version it quoted, and a matter can be handed over with every version and a signed
manifest of their hashes (plan 38, phase 1).

Uses the throwaway Word document from test_document_editor (a real open matter, deleted afterwards).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile

from app import records
from app.audit.manifest_signer import get_manifest_signer
from app.db.connection import connect
from tests.conftest import as_member
from tests.test_document_editor import _model, _save, doc, people  # noqa: F401  (fixtures)
from tests.test_version_purge import lead  # noqa: F401  (fixture)

NEW_TEXT = "The Supplier shall deliver the Services within ten (10) days."


def _two_versions(client, doc_id, people) -> tuple[str, str]:
    first = _model(client, doc_id, people["editor"])["base_version_id"]
    r = _save(client, doc_id, people["editor"], first, [{"op": "replace", "pid": 2, "text": NEW_TEXT}], note="ten days")
    assert r.status_code == 201, r.text
    return first, r.json()["version_id"]


def test_the_text_of_a_cited_version_is_the_text_it_had(client, doc, people):
    first, second = _two_versions(client, doc, people)
    h = as_member(people["editor"])
    old = client.get(f"/api/documents/{doc}/text", params={"version_id": first}, headers=h).json()
    now = client.get(f"/api/documents/{doc}/text", headers=h).json()
    assert "two (2) years" in old["text"] and NEW_TEXT not in old["text"]
    assert old["is_current"] is False and old["version_id"] == first and old["version_number"] == 1
    assert old["current_version_id"] == second and old["current_version_number"] == 2
    assert NEW_TEXT in now["text"] and now["is_current"] is True and now["version_number"] == 2
    assert old["pages"] and all(p["text"] for p in old["pages"])
    other = client.get(f"/api/documents/{doc}/text", params={"version_id": "VER-NOT-THIS-DOC"}, headers=h)
    assert other.status_code == 404


def test_a_deleted_version_says_it_is_gone(client, doc, people, lead):
    first, _ = _two_versions(client, doc, people)
    r = client.post(f"/api/editor/documents/{doc}/versions/{first}/purge", json={"reason": "client asked"},
                    headers=as_member(lead))
    assert r.status_code == 200, r.text
    assert client.get(f"/api/documents/{doc}/text", params={"version_id": first},
                      headers=as_member(people["editor"])).status_code == 410


def test_every_version_export_has_a_signed_manifest_and_the_audit_trail(client, doc, people, lead):
    first, second = _two_versions(client, doc, people)
    with connect() as conn:
        data, name = records.export_matter(conn, lead, people["matter_id"], all_versions=True)
    assert name.startswith("client-file-") and "-all-versions-" in name
    z = zipfile.ZipFile(io.BytesIO(data))
    raw = z.read("MANIFEST.json").decode()
    assert get_manifest_signer().verify_manifest(raw)
    manifest = json.loads(raw)
    mine = {e["version_id"]: e for e in manifest["versions"] if e["document_id"] == doc}
    assert set(mine) == {first, second}
    old, cur = mine[first], mine[second]
    assert cur["current"] and not old["current"] and old["path"].startswith("versions/")
    for e in (old, cur):  # the exported bytes are the bytes hashed when each version was made
        assert e["matches_record"] is True and e["exported_sha256"] == e["recorded_file_sha256"]
        assert e["exported_sha256"] == hashlib.sha256(z.read(e["path"])).hexdigest()
    assert manifest["audit_chain"]["intact"] is True

    trail = list(csv.DictReader(io.StringIO(z.read("audit.csv").decode())))
    edits = [r for r in trail if r["object_id"] == doc and r["action"] == "document.edit"]
    assert edits and json.loads(edits[-1]["detail"])["version_id"] == second and edits[-1]["hash"]

    tampered = json.loads(raw)
    tampered["versions"][0]["exported_sha256"] = "0" * 64
    assert not get_manifest_signer().verify_manifest(json.dumps(tampered))


def test_the_manifest_lists_a_deleted_version_with_its_reason_and_original_hashes(client, doc, people, lead):
    first, _ = _two_versions(client, doc, people)
    with connect() as conn:
        before = conn.execute("SELECT content_sha256, file_sha256 FROM document_versions WHERE version_id = %s",
                              (first,)).fetchone()
    client.post(f"/api/editor/documents/{doc}/versions/{first}/purge", json={"reason": "client asked"},
                headers=as_member(lead))
    with connect() as conn:
        data, _ = records.export_matter(conn, lead, people["matter_id"], all_versions=True)
    manifest = json.loads(zipfile.ZipFile(io.BytesIO(data)).read("MANIFEST.json"))
    gone = next(e for e in manifest["versions"] if e["version_id"] == first)
    assert gone["deleted"] and gone["reason"] == "client asked" and gone["path"] is None
    assert gone["recorded_text_sha256"] == before["content_sha256"] and gone["recorded_file_sha256"] == before["file_sha256"]


def test_a_copied_version_says_where_it_came_from_to_those_who_can_open_the_source(client, doc, people, monkeypatch):
    """Copy lineage (plan 38): the history names the source document and version; others see only that it was a copy."""
    import uuid

    from app import access
    from app.documents import create_version, editing

    src = f"DOC-{uuid.uuid4().hex[:10].upper()}"
    with connect() as conn:
        conn.execute("INSERT INTO documents (document_id, matter_id, client_id, title, document_type, body) "
                     "VALUES (%s, %s, %s, 'Precedent memo.txt', 'Memo', '')", (src, people["matter_id"], people["client_id"]))
        conn.commit()
    try:
        made = create_version(document_id=src, body="Precedent memo text.", author_name="Test")
        base = _model(client, doc, people["editor"])["base_version_id"]
        with connect() as conn:
            out = editing.copy_from(conn, doc, people["editor"], src, None, base)
            log = editing.commits(conn, doc, people["editor"])
        top = next(c for c in log if c["version_id"] == out["version_id"])
        assert top["copied_from"] == {"document_id": src, "title": "Precedent memo.txt",
                                      "version_number": made["version_number"], "matter": top["copied_from"]["matter"]}
        real = access.document_access
        monkeypatch.setattr(access, "document_access",
                            lambda conn, m, d: {"level": "none", "privileged": False} if d == src else real(conn, m, d))
        with connect() as conn:
            hidden = next(c for c in editing.commits(conn, doc, people["editor"]) if c["version_id"] == out["version_id"])
        assert hidden["copied_from"] == {"hidden": True}
    finally:
        with connect() as conn:
            for t in ("document_events", "chunks", "document_blocks"):
                conn.execute(f"DELETE FROM {t} WHERE document_id = %s", (src,))
            conn.execute("UPDATE documents SET current_version_id = NULL WHERE document_id = %s", (src,))
            conn.execute("DELETE FROM document_versions WHERE document_id = %s", (src,))
            conn.execute("DELETE FROM documents WHERE document_id = %s", (src,))
            conn.commit()
