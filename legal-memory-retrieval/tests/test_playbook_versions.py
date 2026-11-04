"""Playbooks keep every version, copies know when their origin moved on, and playbooks carry positions, asks and
forum (plan 38, phase 5.4)."""
from __future__ import annotations

from app import playbooks
from app.db.connection import connect
from tests.conftest import as_member
from tests.test_playbooks import mine, plain  # noqa: F401  (fixtures)
from tests.test_tabular import model, reviews  # noqa: F401  (fixtures)
from tests.test_workspaces import _ok, _project, _upload, cast, made  # noqa: F401  (fixtures)

BODY = {"kind": "instructions", "title": "E2E-TMP NDA review", "body_md": "Check the term.\nCheck the carve-outs.",
        "positions": [{"topic": "Term", "standard": "Two years", "fallback": "Three years", "walk_away": "Perpetual"}],
        "asks": [{"id": "side", "question": "Do we disclose or receive?", "kind": "choice",
                  "options": ["Disclose", "Receive"]}],
        "forum": ["india"]}


def _make(client, who, mine, body=BODY):
    pb = _ok(client.post("/api/playbooks", json=body, headers=as_member(who)), 201)
    mine.append(pb["playbook_id"])
    return pb


def test_every_edit_is_kept_as_a_version(client, plain, mine):
    a = plain["a"]
    pb = _make(client, a, mine)
    assert pb["positions"][0]["standard"] == "Two years" and pb["asks"][0]["options"] == ["Disclose", "Receive"]
    assert pb["forum"] == ["india"]
    for text in ("Check the term.\nCheck the carve-outs.\nCheck residuals.", "Check everything."):
        pb = _ok(client.patch(f"/api/playbooks/{pb['playbook_id']}", json={"body_md": text, "row_version": pb["row_version"]},
                              headers=as_member(a)))
    versions = _ok(client.get(f"/api/playbooks/{pb['playbook_id']}/versions", headers=as_member(a)))["items"]
    assert [v["version"] for v in versions] == [3, 2, 1]
    first = _ok(client.get(f"/api/playbooks/{pb['playbook_id']}/versions/1", headers=as_member(a)))
    assert first["body_md"] == BODY["body_md"] and first["positions"][0]["topic"] == "Term"
    assert client.get(f"/api/playbooks/{pb['playbook_id']}/versions/1", headers=as_member(plain["b"])).status_code == 404


def test_a_copy_is_told_its_origin_changed_sees_the_diff_and_can_take_it(client, plain, mine):
    a = plain["a"]
    origin = _make(client, a, mine)
    copy = _ok(client.post(f"/api/playbooks/{origin['playbook_id']}/duplicate", headers=as_member(a)), 201)
    mine.append(copy["playbook_id"])
    assert copy["origin_version"] == 1 and copy["update_available"] is None
    _ok(client.patch(f"/api/playbooks/{origin['playbook_id']}",
                     json={"body_md": "Check the term.\nCheck the carve-outs.\nCheck the governing law.",
                           "row_version": origin["row_version"]}, headers=as_member(a)))
    copy = _ok(client.get(f"/api/playbooks/{copy['playbook_id']}", headers=as_member(a)))
    assert copy["update_available"] == {"from_version": 1, "to_version": 2, "origin_title": BODY["title"]}
    diff = _ok(client.get(f"/api/playbooks/{copy['playbook_id']}/update", headers=as_member(a)))
    assert "+Check the governing law." in diff["origin_changes"]["instructions"]
    assert diff["your_changes"]["instructions"] == []
    taken = _ok(client.post(f"/api/playbooks/{copy['playbook_id']}/update", headers=as_member(a)))
    assert taken["update_available"] is None and taken["origin_version"] == 2
    assert taken["body_md"].endswith("Check the governing law.") and taken["version"] == 2
    with connect() as conn:
        audit = conn.execute("SELECT detail FROM audit_events WHERE action = 'playbook.update_taken' AND object_id = %s",
                             (copy["playbook_id"],)).fetchone()
    assert audit["detail"]["from_version"] == 1 and audit["detail"]["to_version"] == 2


def test_positions_asks_and_forum_are_checked(client, plain, mine):
    a = plain["a"]
    for bad in ({"positions": [{"topic": "Term"}]}, {"forum": ["mars"]}, {"asks": [{"question": ""}]}):
        r = client.post("/api/playbooks", json={**BODY, **bad}, headers=as_member(a))
        assert r.status_code == 422, (bad, r.text)


def test_the_shipped_msa_playbook_gives_the_assistant_its_positions_and_asks(seeded):
    with connect() as conn:
        playbooks.sync_shipped(conn, force=True)
        read = playbooks.for_assistant_read(conn, "MEM-00001", "PBK-MSA-REVIEW", "n0nce")
    assert [p["topic"] for p in read["positions"]] == ["Liability cap", "Termination for convenience", "Price changes"]
    assert read["asks"][0]["id"] == "client_side" and "ask_inputs" in read["before_you_start"]
    assert "walk-away" in read["how_to_use_positions"]


def test_a_review_records_the_playbook_version_and_its_risk_columns(client, cast, made, model, reviews):
    who = cast["outsider"]
    pid = _project(client, who, made)["project_id"]
    doc, _, _ = _upload(client, who, made, kind="project", cid=pid, body=b"E2E-TMP Liability is capped at the fees paid.")
    with connect() as conn:
        playbooks.sync_shipped(conn, force=True)
        version = conn.execute("SELECT version FROM playbooks WHERE playbook_id = 'PBK-CONTRACT-KEY-TERMS-COLUMNS'").fetchone()["version"]
    view = _ok(client.post("/api/tabular/reviews", headers=as_member(who),
                           json={"title": "From playbook", "kind": "project", "id": pid, "document_ids": [doc],
                                 "playbook_id": "PBK-CONTRACT-KEY-TERMS-COLUMNS", "run": False}), 201)
    reviews.append(view["review_id"])
    assert view["playbook_version"] == version
    cap = next(c for c in view["columns"] if c["label"] == "Liability cap")
    assert cap["assess"] == "risk" and cap["risk_position"].startswith("Each party's liability capped")
