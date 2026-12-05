"""Versions you can trust (plan 38, phase 1): numbers allocated under a lock, files that no save can overwrite,
and a fingerprint of the stored bytes on every version.

Uses the throwaway Word document from test_document_editor (a real open matter, deleted afterwards).
"""
from __future__ import annotations

import hashlib

from app.db.connection import connect
from app.db.firm_context import ContextThreadPoolExecutor
from app.documents import create_version, editing
from app.storage.object_store import get_object_store
from tests.test_document_editor import doc, people  # noqa: F401  (fixtures)


def _versions(doc_id: str) -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT version_id, version_number, storage_uri, file_sha256, content_sha256, body FROM document_versions "
            "WHERE document_id = %s ORDER BY version_number", (doc_id,))]


def test_versions_made_at_the_same_moment_get_consecutive_numbers(doc):
    """Twenty saves of one document at once: numbers 2..21, none refused, the document points at the last."""
    def save(i: int) -> int:
        return create_version(document_id=doc, body=f"Concurrent text {i}.", author_name="Test")["version_number"]

    with ContextThreadPoolExecutor(max_workers=20) as pool:
        numbers = list(pool.map(save, range(20)))
    assert sorted(numbers) == list(range(2, 22))
    rows = _versions(doc)
    assert [r["version_number"] for r in rows] == list(range(1, 22))
    with connect() as conn:
        current = conn.execute("SELECT current_version_id FROM documents WHERE document_id = %s", (doc,)).fetchone()
    assert current["current_version_id"] == rows[-1]["version_id"]


def test_uploads_at_the_same_moment_never_overwrite_each_others_file(doc, people):
    """Before plan 38 a version's file was stored under its number, so two uploads that read the same number wrote
    to one key and the earlier version silently took the later one's bytes."""
    files = {f"Memo {i}.txt": f"Memo number {i}: the parties agree to item {i}.".encode() for i in range(10)}

    def upload(name: str) -> dict | None:
        with connect() as conn:
            try:
                return editing.upload_version(conn, doc, people["editor"], name, files[name], None, note=f"upload {name}")
            except editing.EditError as exc:
                # Since MVP1 a version checks the version it was based on: an upload that lost the race is refused
                # ("a newer version was saved"), never written over another.
                assert exc.status == 409, exc
                return None

    with ContextThreadPoolExecutor(max_workers=10) as pool:
        results = dict(zip(files, pool.map(upload, files)))
    made = {name: m for name, m in results.items() if m}
    assert made, "at least one upload is saved"
    assert sorted(m["version_number"] for m in made.values()) == list(range(2, 2 + len(made)))
    store = get_object_store()
    by_id = {r["version_id"]: r for r in _versions(doc)}
    assert len(by_id) == 1 + len(made)  # a refused upload leaves no version behind
    for name, m in made.items():
        row = by_id[m["version_id"]]
        stored = store.get(row["storage_uri"])
        assert stored == files[name]  # each version holds exactly the bytes uploaded for it
        assert row["file_sha256"] == hashlib.sha256(stored).hexdigest()
    assert len({by_id[m["version_id"]]["storage_uri"] for m in made.values()}) == len(made)


def test_every_version_records_the_hash_of_its_stored_bytes(doc):
    """The fixture stores v1's file itself and does not pass a hash: the version reads the file back and hashes it."""
    v1 = _versions(doc)[0]
    assert v1["file_sha256"] == hashlib.sha256(get_object_store().get(v1["storage_uri"])).hexdigest()
    assert v1["file_sha256"] != v1["content_sha256"]  # bytes, not extracted text
    text_only = create_version(document_id=doc, body="A version with no file.", author_name="Test")
    assert text_only["file_sha256"] is None  # nothing stored: "not verifiable", never a made-up hash


def test_the_same_bytes_are_stored_once(doc, people):
    """Content-addressed: uploading identical bytes again makes a new version that shares the stored file."""
    data = b"Identical memo text."
    with connect() as conn:
        a = editing.upload_version(conn, doc, people["editor"], "Same.txt", data, None, note="first")
        b = editing.upload_version(conn, doc, people["editor"], "Same.txt", data, None, note="again")
    rows = {r["version_id"]: r for r in _versions(doc)}
    assert a["version_number"] != b["version_number"]
    assert rows[a["version_id"]]["storage_uri"] == rows[b["version_id"]]["storage_uri"]
    assert rows[a["version_id"]]["file_sha256"] == rows[b["version_id"]]["file_sha256"]


def test_the_daily_check_reports_a_stored_file_whose_bytes_changed(doc):
    """A version file altered in the store is found by the sample check and written to the audit trail."""
    from app.storage import integrity

    v1 = _versions(doc)[0]
    store = get_object_store()
    original = store.get(v1["storage_uri"])
    store.put(v1["storage_uri"], original + b"tampered")
    try:
        counts = integrity.check_sample(sample=100_000)  # every stored version, so the altered one is in the sample
    finally:
        store.put(v1["storage_uri"], original)
    assert counts["mismatched"] >= 1
    with connect() as conn:
        row = conn.execute("SELECT outcome, detail FROM audit_events WHERE action = 'document.version.integrity' "
                           "AND detail->>'version_id' = %s ORDER BY seq DESC LIMIT 1", (v1["version_id"],)).fetchone()
    assert row["outcome"] == "failure" and row["detail"]["problem"] == "bytes changed"
    assert row["detail"]["expected_sha256"] == v1["file_sha256"]
