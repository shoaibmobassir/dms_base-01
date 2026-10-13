"""Plan 21 S12: Ask the Firm understands the numbers people see and quote.

A matter number, a client number or a document number in a question (or chosen as its scope) leads to the
right matter; a number the person cannot see, or one that is just a number, scopes nothing.
Against the real database, on seeded matters; nothing is created.
"""
from __future__ import annotations

import pytest

from app.db.connection import connect
from app.km.scope import resolve_scope


@pytest.fixture(scope="module")
def seen(seeded):
    """An open-to-the-firm matter with a number and a document, a walled matter, and someone outside the wall."""
    with connect() as conn:
        open_one = conn.execute("""
            SELECT m.matter_id, m.matter_number, m.client_id, c.client_number, d.doc_number
            FROM matters m JOIN permissions p USING (matter_id) JOIN clients c ON c.client_id = m.client_id
            JOIN documents d ON d.matter_id = m.matter_id AND d.archived_at IS NULL AND d.home_kind = 'matter'
            LEFT JOIN document_access da ON da.document_id = d.document_id
            WHERE NOT p.restricted AND coalesce(p.denied_members, '{}') = '{}' AND m.matter_number IS NOT NULL
              AND c.client_number IS NOT NULL AND d.doc_number IS NOT NULL AND da.document_id IS NULL
            ORDER BY m.matter_id LIMIT 1""").fetchone()
        walled = conn.execute("""
            SELECT m.matter_id, m.matter_number, p.allowed_members FROM matters m JOIN permissions p USING (matter_id)
            WHERE p.restricted AND m.matter_number IS NOT NULL ORDER BY m.matter_id LIMIT 1""").fetchone()
        outsider = None
        if walled:
            row = conn.execute("""SELECT mb.member_id FROM members mb WHERE mb.active AND NOT (mb.member_id = ANY(%s))
                                  AND NOT EXISTS (SELECT 1 FROM member_roles mr JOIN role_permissions rp USING (role_key)
                                                  WHERE mr.member_id = mb.member_id AND rp.permission = 'walls.manage')
                                  ORDER BY mb.member_id LIMIT 1""", (walled["allowed_members"],)).fetchone()
            outsider = row["member_id"] if row else None
        someone = conn.execute("SELECT member_id FROM members WHERE active ORDER BY member_id LIMIT 1").fetchone()["member_id"]
    if not open_one:
        pytest.skip("needs a firm-open matter with a number and a document")
    return {"open": open_one, "walled": walled, "outsider": outsider, "someone": someone}


def _scope(question, member, scope=None):
    with connect() as conn:
        return resolve_scope(conn, question, scope, member)


def test_a_matter_number_in_the_question_scopes_to_that_matter(seen):
    m = seen["open"]
    res = _scope(f"What is the limitation position in {m['matter_number']}?", seen["someone"])
    assert [x.matter_id for x in res.matters] == [m["matter_id"]] and res.kind == "matter" and res.method == "inline_code"
    ended = _scope(f"Summarise the pleadings in matter {m['matter_number']}.", seen["someone"])     # a full stop after the number
    assert [x.matter_id for x in ended.matters] == [m["matter_id"]]


def test_the_scope_box_takes_a_matter_number_or_a_client_number(seen):
    m = seen["open"]
    by_matter = _scope("Who is on the other side?", seen["someone"], {"type": "matter", "value": m["matter_number"]})
    assert [x.matter_id for x in by_matter.matters] == [m["matter_id"]] and not by_matter.unresolved
    by_client = _scope("What have we done for them?", seen["someone"], {"type": "client", "value": m["client_number"]})
    assert by_client.kind == "client" and m["matter_id"] in [x.matter_id for x in by_client.matters] and not by_client.unresolved
    with connect() as conn:
        theirs = {r["matter_id"] for r in conn.execute("SELECT matter_id FROM matters WHERE client_id = %s", (m["client_id"],)).fetchall()}
    assert {x.matter_id for x in by_client.matters} <= theirs


def test_a_document_number_scopes_to_the_matter_it_belongs_to(seen):
    m = seen["open"]
    for wording in (f"What does document {m['doc_number']} say about notice?", f"Summarise doc no. {m['doc_number']}", f"doc #{m['doc_number']}.1 please"):
        res = _scope(wording, seen["someone"])
        assert [x.matter_id for x in res.matters] == [m["matter_id"]] and res.method == "inline_document", wording
    # A bare number is not taken for a document: people write years, amounts and section numbers.
    assert _scope(f"Cases about clause {m['doc_number']} of the lease", seen["someone"]).matters == []


def test_numbers_that_are_not_matters_scope_nothing(seen):
    for question in ("Judgments between 2019-2021 on arbitrability", "Order dated 12/03/2024 under section 9.1", "Call 011-4567-8900 about fees"):
        assert _scope(question, seen["someone"]).matters == [], question
    assert _scope("What is in document 999999999?", seen["someone"]).matters == []


def test_a_number_behind_a_wall_is_as_if_it_did_not_exist(seen):
    if not seen["walled"] or not seen["outsider"]:
        pytest.skip("needs a restricted matter and someone outside it")
    w = seen["walled"]
    assert _scope(f"What is the status of {w['matter_number']}?", seen["outsider"]).matters == []
    asked = _scope("Status?", seen["outsider"], {"type": "matter", "value": w["matter_number"]})
    assert asked.matters == [] and asked.unresolved
