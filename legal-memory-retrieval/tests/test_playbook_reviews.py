"""A lawyer of the firm reviews a version of a playbook; an edit makes the review out of date; the Assistant says
whether the playbook it follows was approved (plan 38, 5.6)."""
from __future__ import annotations

import pytest

from app import playbooks
from app.db.connection import connect
from tests.conftest import as_member
from tests.test_playbooks import mine, publisher  # noqa: F401  (fixtures)
from tests.test_workspaces import _ok


@pytest.fixture
def people(seeded):
    """An author and two lawyers who are not the author, plus someone who is not a lawyer."""
    with connect() as conn:
        lawyers = [r["member_id"] for r in conn.execute("SELECT member_id FROM members WHERE active AND is_lawyer ORDER BY member_id")]
        others = [r["member_id"] for r in conn.execute("SELECT member_id FROM members WHERE active AND NOT is_lawyer "
                                                        "AND NOT coalesce(is_service, false) ORDER BY member_id")]
    if len(lawyers) < 3 or not others:
        pytest.skip("needs three lawyers and one member who is not a lawyer")
    return {"author": lawyers[0], "reviewer": lawyers[1], "second": lawyers[2], "staff": others[0]}


def _publish(client, people, mine, publisher):
    pb = _ok(client.post("/api/playbooks", json={"kind": "instructions", "title": "E2E-TMP NDA positions",
                                                 "body_md": "Check the term.",
                                                 "positions": [{"topic": "Term", "standard": "Two years", "fallback": "Three years",
                                                                "walk_away": "Perpetual"}]},
                         headers=as_member(people["author"])), 201)
    mine.append(pb["playbook_id"])
    # Shared with the firm so the reviewers can read it.
    _ok(client.post(f"/api/playbooks/{pb['playbook_id']}/publish", headers=as_member(publisher)))
    return pb


def test_a_lawyer_approves_a_version_and_an_edit_makes_it_out_of_date(client, people, mine, publisher):
    pb = _publish(client, people, mine, publisher)
    assert pb["review"] == {"status": "unreviewed"}
    pid = pb["playbook_id"]
    reviewed = _ok(client.post(f"/api/playbooks/{pid}/review", json={"decision": "approved", "note": "Matches our stance."},
                               headers=as_member(people["reviewer"])))
    assert reviewed["review"]["status"] == "approved" and reviewed["review"]["version"] == reviewed["version"]
    edited = _ok(client.patch(f"/api/playbooks/{pid}", json={"body_md": "Check the term and the carve-outs.",
                                                            "row_version": reviewed["row_version"]}, headers=as_member(publisher)))
    assert edited["review"]["status"] == "changed_since_review"
    with connect() as conn:
        audit = conn.execute("SELECT detail FROM audit_events WHERE action = 'playbook.reviewed' AND object_id = %s",
                             (pid,)).fetchone()
    assert audit["detail"] == {"version": 1, "decision": "approved"}


def test_only_a_lawyer_who_did_not_write_the_version_reviews_and_a_refusal_says_why(client, people, mine, publisher):
    pid = _publish(client, people, mine, publisher)["playbook_id"]
    staff = client.post(f"/api/playbooks/{pid}/review", json={"decision": "approved"}, headers=as_member(people["staff"]))
    assert staff.status_code == 403
    own = client.post(f"/api/playbooks/{pid}/review", json={"decision": "approved"}, headers=as_member(people["author"]))
    assert own.status_code == 409
    silent = client.post(f"/api/playbooks/{pid}/review", json={"decision": "changes_requested"}, headers=as_member(people["second"]))
    assert silent.status_code == 422  # a request for changes says what to change
    asked = _ok(client.post(f"/api/playbooks/{pid}/review", json={"decision": "changes_requested", "note": "Add the residuals clause."},
                            headers=as_member(people["second"])))
    assert asked["review"]["status"] == "changes_requested" and asked["review"]["note"] == "Add the residuals clause."


def test_the_assistant_is_told_whether_the_version_it_follows_was_approved(client, people, mine, publisher):
    pid = _publish(client, people, mine, publisher)["playbook_id"]
    with connect() as conn:
        before = playbooks.for_assistant_read(conn, people["reviewer"], pid, "n0nce")
    assert before["lawyer_review"].startswith("Not yet approved")
    _ok(client.post(f"/api/playbooks/{pid}/review", json={"decision": "approved"}, headers=as_member(people["reviewer"])))
    with connect() as conn:
        after = playbooks.for_assistant_read(conn, people["reviewer"], pid, "n0nce")
    assert after["lawyer_review"].startswith("Approved by ")
