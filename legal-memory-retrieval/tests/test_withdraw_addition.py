"""Taking back a document added by mistake (plan 29 W6): the person who added it, soon after, before anyone else
works on it. It is archived (restorable), never erased; anything later is for the matter's managers."""
from __future__ import annotations

from app.db.connection import connect
from tests.conftest import as_member
from tests.test_document_editor import doc, people  # noqa: F401  (fixtures)


def _added_by(doc_id: str, member: str, minutes_ago: int = 0) -> None:
    with connect() as conn:
        conn.execute("""UPDATE document_versions SET created_by_member_id = %s, created_at = now() - make_interval(mins => %s)
                        WHERE document_id = %s""", (member, minutes_ago, doc_id))
        conn.commit()


def _archived(doc_id: str) -> bool:
    with connect() as conn:
        return conn.execute("SELECT archived_at FROM documents WHERE document_id = %s", (doc_id,)).fetchone()["archived_at"] is not None


def test_the_person_who_added_it_takes_it_back_out_and_can_restore_it(client, doc, people):
    _added_by(doc, people["editor"])
    r = client.post(f"/api/documents/{doc}/withdraw", headers=as_member(people["editor"]))
    assert r.status_code == 200, r.text
    assert _archived(doc)
    assert client.get(f"/api/documents/{doc}", headers=as_member(people["editor2"])).status_code == 404
    with connect() as conn:
        assert conn.execute("SELECT 1 FROM document_events WHERE document_id = %s AND action = 'withdraw'", (doc,)).fetchone()
    r = client.post(f"/api/documents/{doc}/restore", headers=as_member(people["editor"]))
    assert r.status_code == 200, r.text
    assert not _archived(doc)


def test_someone_else_or_too_late_cannot(client, doc, people):
    _added_by(doc, people["editor"])
    assert client.post(f"/api/documents/{doc}/withdraw", headers=as_member(people["editor2"])).status_code == 409
    assert client.post(f"/api/documents/{doc}/withdraw", headers=as_member(people["outsider"])).status_code in (403, 404)  # reads an open matter, changes nothing
    _added_by(doc, people["editor"], minutes_ago=45)
    assert client.post(f"/api/documents/{doc}/withdraw", headers=as_member(people["editor"])).status_code == 409
    assert not _archived(doc)


def test_not_once_a_colleague_has_worked_on_it(client, doc, people):
    _added_by(doc, people["editor"])
    from app.documents.editing import record_event

    with connect() as conn:
        record_event(conn, doc, people["editor2"], "checkout", None, {})
        conn.commit()
    r = client.post(f"/api/documents/{doc}/withdraw", headers=as_member(people["editor"]))
    assert r.status_code == 409 and "Someone else" in r.json()["detail"]
