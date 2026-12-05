"""Review answers go stale when what they read changes; a worker that lost its lease writes nothing (plan 38, 5.1)."""
from __future__ import annotations

from app.db.connection import connect
from app.documents import editing
from app.tabular import runner
from tests.conftest import as_member
from tests.test_tabular import _cells, _review, model, reviews  # noqa: F401  (fixtures)
from tests.test_workspaces import _ok, _project, _upload, cast, made  # noqa: F401  (fixtures)


import pytest


@pytest.fixture(autouse=True)
def _indexing_done_before_cleanup(made):  # noqa: F811 — set up after ``made``, so it is torn down before it
    """New versions are indexed in the background; let that finish before ``made`` deletes the documents."""
    yield
    editing.wait_for_indexing()


def _view(client, member, rid):
    return _ok(client.get(f"/api/tabular/reviews/{rid}", headers=as_member(member)))


def test_a_new_version_makes_only_its_answers_stale_and_a_run_refreshes_only_them(client, cast, made, model, reviews):
    who = cast["outsider"]
    pid = _project(client, who, made)["project_id"]
    a, _, _ = _upload(client, who, made, kind="project", cid=pid, body=b"E2E-TMP The notice period is ninety days.")
    b, _, _ = _upload(client, who, made, kind="project", cid=pid, body=b"E2E-TMP Liability is capped at the fees.")
    rid = _review(client, who, reviews, title="DD", kind="project", id=pid, document_ids=[a, b],
                  columns=[{"label": "Notice", "question": "What is the notice period?"}])["review_id"]
    before = _view(client, who, rid)
    assert all(c["status"] == "done" for c in before["cells"]) and model.calls == 2
    with connect() as conn:
        editing.upload_version(conn, a, who, "Notice v2.txt", b"E2E-TMP The notice period is thirty days.", None,
                               note="shorter notice")
    view = _view(client, who, rid)
    row_a = next(r["row_id"] for r in view["rows"] if r["document_id"] == a)
    stale = [c for c in view["cells"] if c["status"] == "stale"]
    assert [c["row_id"] for c in stale] == [row_a]
    assert "changed (v1 → v2)" in stale[0]["stale_reason"]
    _ok(client.post(f"/api/tabular/reviews/{rid}/run", json={"scope": "open"}, headers=as_member(who)))
    assert model.calls == 3  # only the stale row was asked again
    fresh = {c["row_id"]: c for c in _view(client, who, rid)["cells"]}
    assert fresh[row_a]["status"] == "done" and "thirty" in fresh[row_a]["answer"] and fresh[row_a]["stale_reason"] is None


def test_a_lawyers_own_answer_is_not_marked_stale(client, cast, made, model, reviews):
    who = cast["outsider"]
    pid = _project(client, who, made)["project_id"]
    a, _, _ = _upload(client, who, made, kind="project", cid=pid, body=b"E2E-TMP Governing law is England.")
    rid = _review(client, who, reviews, title="Law", kind="project", id=pid, document_ids=[a],
                  columns=[{"label": "Law", "question": "Which law governs?"}])["review_id"]
    with connect() as conn:
        conn.execute("""UPDATE tab_cells c SET edited_by = %s, answer = 'English law (checked)'
                        FROM tab_rows r WHERE r.row_id = c.row_id AND r.review_id = %s""", (who, rid))
        conn.commit()
        editing.upload_version(conn, a, who, "Law v2.txt", b"E2E-TMP Governing law is India.", None, note="law")
    cell = _view(client, who, rid)["cells"][0]
    assert cell["status"] == "done" and cell["answer"] == "English law (checked)"


def test_a_folder_row_goes_stale_when_its_folder_changes(client, cast, made, model, reviews):
    who = cast["outsider"]
    pid = _project(client, who, made)["project_id"]
    _upload(client, who, made, kind="project", cid=pid, folder="Leases", body=b"E2E-TMP Rent is due quarterly.")
    rid = _review(client, who, reviews, title="Folders", kind="project", id=pid, group_by="folder", folders=["Leases"],
                  columns=[{"label": "Rent", "question": "When is rent due?"}])["review_id"]
    assert _view(client, who, rid)["cells"][0]["status"] == "done"
    _upload(client, who, made, kind="project", cid=pid, folder="Leases/Unit 9", body=b"E2E-TMP Unit nine rent is monthly.")
    cell = _view(client, who, rid)["cells"][0]
    assert cell["status"] == "stale" and cell["stale_reason"] == "Folder changed: 1 added"


def test_a_worker_whose_row_was_claimed_again_writes_nothing(client, cast, made, model, reviews, monkeypatch):
    who = cast["outsider"]
    pid = _project(client, who, made)["project_id"]
    a, _, _ = _upload(client, who, made, kind="project", cid=pid, body=b"E2E-TMP Payment is due in fifteen days.")
    monkeypatch.setattr(runner, "start", lambda review_id, workers=None: None)  # nothing runs on its own
    rid = _review(client, who, reviews, title="Lease", kind="project", id=pid, document_ids=[a],
                  columns=[{"label": "Pay", "question": "When is payment due?"}])["review_id"]
    with connect() as conn:
        review = dict(conn.execute("SELECT * FROM tab_reviews WHERE review_id = %s", (rid,)).fetchone())
        slow = runner._claim(conn, rid, "worker-A")
        assert slow is not None
        # Worker A's lease lapses and worker B claims the row and answers it.
        conn.execute("UPDATE tab_rows SET lease_until = now() - interval '1 second' WHERE row_id = %s", (slow["row_id"],))
        conn.commit()
        quick = runner._claim(conn, rid, "worker-B")
        runner._process(conn, review, quick)
        answered = conn.execute("SELECT answer FROM tab_cells WHERE row_id = %s", (quick["row_id"],)).fetchone()["answer"]
        # Worker A finally comes back with a different answer: it no longer holds the lease, so nothing is written.
        conn.execute("UPDATE tab_cells SET status = 'running' WHERE row_id = %s", (slow["row_id"],))
        conn.commit()
        cols = [dict(r) for r in conn.execute("SELECT * FROM tab_columns WHERE review_id = %s", (rid,))]
        runner._write(conn, slow, cols, [{"answer": "a stale answer from worker A", "quote": "", "page": None,
                                          "not_found": False, "error": None}], [], [a])
        after = conn.execute("SELECT answer, status FROM tab_cells WHERE row_id = %s", (slow["row_id"],)).fetchone()
    assert after["answer"] == answered and after["answer"] != "a stale answer from worker A"
