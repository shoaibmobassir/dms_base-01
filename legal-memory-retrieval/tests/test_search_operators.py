"""Plan 21 S12: what a person types in a search box is read as words plus filters.

The parser on its own, then the documents and matters lists through the HTTP API against the real database.
"""
from __future__ import annotations

import io
import uuid
from datetime import date

import pytest

from app import access, search_query
from app.db.connection import connect
from tests.conftest import as_member

CLIENT = "CLI-00901"  # Acme Technologies (active)
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")


# ── the parser ───────────────────────────────────────────────────────────────

def test_words_and_filters_are_told_apart():
    p = search_query.parse('indemnity "limitation of liability" type:agreement status:final -draft')
    assert p.text == 'indemnity "limitation of liability" -draft'
    assert p.filters == {"type": ["agreement"], "status": ["final"]} and not p.excluded and not p.problems


def test_quoted_values_aliases_and_repeats():
    p = search_query.parse('author:"Helena Voss" by:okonkwo class:order -type:draft CLASS:notice')
    assert p.filters == {"author": ["Helena Voss", "okonkwo"], "type": ["order", "notice"]}
    assert p.excluded == {"type": ["draft"]} and p.text == ""
    assert {"operator": "type", "value": "draft", "negated": True} in p.chips()


def test_things_that_only_look_like_filters_stay_words():
    p = search_query.parse("clause 12:30 http://example.com colour:red section:4 foo:")
    assert p.filters == {} and p.text == "clause 12:30 http://example.com colour:red section:4 foo:"


def test_dates_and_flags_are_checked_and_said_back_not_raised():
    p = search_query.parse("after:2026-01 before:2026-13-01 date:soon is:checkedout is:starred is:purple -is:mine notes")
    assert p.filters == {"after": ["2026-01"]} and p.flags == ["checked_out", "favourite"] and p.text == "notes"
    assert len(p.problems) == 4 and any("2026-13-01" in x for x in p.problems) and any("purple" in x for x in p.problems)


@pytest.mark.parametrize("value, expected", [
    ("2026", (date(2026, 1, 1), date(2027, 1, 1))),
    ("2026-12", (date(2026, 12, 1), date(2027, 1, 1))),
    ("2026-02-28", (date(2026, 2, 28), date(2026, 3, 1))),
    ("2026-02-30", None), ("March", None), ("26-01-01", None),
])
def test_a_date_is_a_day_a_month_or_a_year(value, expected):
    assert search_query.day_range(value) == expected


def test_free_words_are_alternatives_of_terms():
    assert search_query.text_groups('lease "break clause" -draft OR licence') == [
        [("lease", False), ("break clause", False), ("draft", True)], [("licence", False)]]
    assert search_query.text_groups("  ") == [] and search_query.text_groups('"unclosed phrase') == [[("unclosed phrase", False)]]
    params: dict = {}
    sql = search_query.text_clause("lease -draft OR licence", params, lambda n: f"t ILIKE %({n})s")
    assert sql == "((t ILIKE %(sq_t_0_0)s AND NOT coalesce(t ILIKE %(sq_t_0_1)s, false)) OR (t ILIKE %(sq_t_1_0)s))"
    assert params == {"sq_t_0_0": "%lease%", "sq_t_0_1": "%draft%", "sq_t_1_0": "%licence%"}
    assert search_query.text_clause("", {}, lambda n: n) is None


def test_matter_operators_are_their_own_set():
    p = search_query.parse('status:open lead:"Helena Voss" type:litigation author:x is:mine', "matter")
    assert p.filters == {"status": ["open"], "lead": ["Helena Voss"], "type": ["litigation"]} and p.flags == ["mine"] and p.text == "author:x"
    assert {o["operator"] for o in search_query.operators("matter")} >= {"status", "client", "lead", "practice"}


# ── through the lists ────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def space(seeded, client):
    """One matter with four documents that differ in class, status, date, author and words."""
    from app.documents.editing import wait_for_indexing
    from app.ingest.purge import purge_documents

    with connect() as conn:
        partners = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'partner' AND m.active ORDER BY 1")
            if access.member_roles(conn, r["member_id"]) == ["partner"]]
        earners = [r["member_id"] for r in conn.execute(
            "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = 'fee_earner' AND m.active ORDER BY 1")
            if access.member_roles(conn, r["member_id"]) == ["fee_earner"]]
    if not partners or not earners:
        pytest.skip("needs a partner and a fee earner")
    lead, member = partners[0], earners[0]
    tag = uuid.uuid4().hex[:8]
    r = client.post("/api/matters", headers=as_member(lead), json={
        "title": f"Operators test {tag}", "client_id": CLIENT, "practice_area": "Disputes", "matter_type": "Litigation", "access_mode": "team",
        "court": f"Tribunal {tag}", "lead_member_id": lead, "team": [{"member_id": member, "role": "Associate"}]})
    assert r.status_code == 201, r.text
    mid = r.json()["matter_id"]
    wait_for_indexing()
    docs = {}
    plan = (
        ("lease", lead, {"document_type": "Contract", "status": "Final", "doc_date": "2026-02-10"}, f"zq{tag} lease with a break clause"),
        ("notice", member, {"document_type": "Correspondence", "status": "Draft", "doc_date": "2026-03-05"}, f"zq{tag} notice to quit"),
        ("order", lead, {"document_type": "Order", "status": "Final", "doc_date": "2025-11-20"}, f"zq{tag} interim order on costs"),
        ("memo", member, {"document_type": "Note", "status": "Draft", "doc_date": "2026-03-28"}, f"zq{tag} memo on the lease and licence"),
    )
    import json

    for label, who, profile, text in plan:
        up = client.post("/api/uploads/batches", data={"matter_id": mid, "profile": json.dumps(profile)}, headers=as_member(who),
                         files=[("files", (f"{label}-{tag}.txt", io.BytesIO(text.encode()), "text/plain"))])
        assert up.status_code == 200, up.text
        assert client.post(f"/api/uploads/batches/{up.json()['batch_id']}/run", headers=as_member(who)).status_code == 200
        wait_for_indexing()
        with connect() as conn:
            docs[label] = conn.execute("SELECT document_id FROM upload_batch_files WHERE batch_id = %s", (up.json()["batch_id"],)).fetchone()["document_id"]
    yield {"matter": mid, "lead": lead, "member": member, "tag": tag, **docs}
    wait_for_indexing()
    with connect() as conn:
        conn.execute("DELETE FROM document_checkouts WHERE document_id = ANY(%s)", (list(docs.values()),))
        conn.execute("DELETE FROM member_favourites WHERE object_id = ANY(%s)", (list(docs.values()),))
        with conn.transaction():
            purge_documents(conn, list(docs.values()))
        conn.execute("DELETE FROM source_file_permissions WHERE source_file_id IN (SELECT source_file_id FROM source_files WHERE matter_id = %s)", (mid,))
        conn.execute("DELETE FROM source_files WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
        conn.execute("DELETE FROM upload_batches WHERE matter_id = %s", (mid,))
        for t in _MATTER_TABLES:
            conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
        conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        conn.commit()


def _found(client, space, q, who="lead") -> set[str]:
    r = client.get("/api/documents", params={"q": q, "matter_id": space["matter"], "limit": 50}, headers=as_member(space[who]))
    assert r.status_code == 200, r.text
    names = {space[k]: k for k in ("lease", "notice", "order", "memo")}
    return {names[d["document_id"]] for d in r.json()["items"] if d["document_id"] in names}


def test_filters_narrow_the_documents_list(client, space):
    tag = f"zq{space['tag']}"
    assert _found(client, space, tag) == {"lease", "notice", "order", "memo"}
    assert _found(client, space, f"{tag} type:contract") == {"lease"}
    assert _found(client, space, f"{tag} status:final") == {"lease", "order"}
    assert _found(client, space, f"{tag} status:final type:order type:contract") == {"lease", "order"}     # two values of one filter widen
    assert _found(client, space, f"{tag} -status:final") == {"notice", "memo"}
    assert _found(client, space, f"{tag} after:2026-03-01") == {"notice", "memo"}
    assert _found(client, space, f"{tag} before:2026-01-01") == {"order"}
    assert _found(client, space, f"{tag} date:2026-03") == {"notice", "memo"} and _found(client, space, f"{tag} date:2025") == {"order"}
    assert _found(client, space, f"{tag} title:notice") == {"notice"}
    assert _found(client, space, f"type:note matter:{space['tag']}") == {"memo"}
    assert _found(client, space, f"{tag} ext:txt") == {"lease", "notice", "order", "memo"} and _found(client, space, f"{tag} ext:pdf") == set()


def test_words_combine_as_all_any_and_not(client, space):
    tag = f"zq{space['tag']}"
    assert _found(client, space, f"{tag} lease") == {"lease", "memo"}
    assert _found(client, space, f"{tag} lease licence") == {"memo"}                         # both words
    assert _found(client, space, f'{tag} "break clause"') == {"lease"}                       # the phrase
    assert _found(client, space, f"{tag} lease -licence") == {"lease"}
    assert _found(client, space, f"{tag} costs OR {tag} quit") == {"order", "notice"}


def test_is_filters_follow_the_person_asking(client, space):
    tag = f"zq{space['tag']}"
    assert _found(client, space, f"{tag} is:mine", "member") == {"notice", "memo"} and _found(client, space, f"{tag} is:mine") == {"lease", "order"}
    assert client.post(f"/api/editor/documents/{space['order']}/checkout", json={}, headers=as_member(space["lead"])).status_code == 200
    assert client.put(f"/api/me/favourites/document/{space['memo']}", headers=as_member(space["member"])).status_code == 200
    assert _found(client, space, f"{tag} is:checkedout", "member") == {"order"}
    assert _found(client, space, f"{tag} is:favourite", "member") == {"memo"} and _found(client, space, f"{tag} is:favourite") == set()


def test_the_list_says_how_it_read_the_search(client, space):
    r = client.get("/api/documents", params={"q": f"zq{space['tag']} type:contract date:soon is:purple", "matter_id": space["matter"]},
                   headers=as_member(space["lead"])).json()
    assert r["search"]["text"] == f"zq{space['tag']}" and r["search"]["filters"] == [{"operator": "type", "value": "contract", "negated": False}]
    assert len(r["search"]["problems"]) == 2 and r["total"] == 1
    plain = client.get("/api/documents", params={"matter_id": space["matter"]}, headers=as_member(space["lead"])).json()
    assert plain["search"] == {"text": "", "filters": [], "problems": []} and plain["total"] == 4
    number = client.get("/api/documents", params={"q": "number:" + str(next(
        d["doc_number"] for d in plain["items"] if d["document_id"] == space["lease"]))}, headers=as_member(space["lead"])).json()
    assert [d["document_id"] for d in number["items"]] == [space["lease"]]


def test_matter_filters_and_the_operator_list(client, space):
    tag, lead = space["tag"], as_member(space["lead"])

    def found(q) -> bool:
        r = client.get("/api/matters", params={"q": q, "limit": 50}, headers=lead)
        assert r.status_code == 200, r.text
        return space["matter"] in {m["matter_id"] for m in r.json()["items"]}
    assert found(tag) and found(f"{tag} status:open type:litigation practice:disputes") and found(f'court:"Tribunal {tag}"')
    assert not found(f"{tag} status:closed") and not found(f"{tag} -type:litigation") and not found(f"{tag} before:2020-01-01")
    assert found(f"{tag} is:mine") and found(f"{tag} client:00901") and found(f"{tag} after:2026")
    said = client.get("/api/matters", params={"q": f"{tag} is:purple"}, headers=lead).json()["search"]
    assert said["text"] == tag and len(said["problems"]) == 1

    ops = client.get("/api/search/operators", headers=lead).json()
    assert {o["operator"] for o in ops["operators"]} >= {"type", "status", "author", "matter", "before", "after", "is"}
    assert all(o["example"] and o["filters"] for o in ops["operators"]) and len(ops["words"]) == 4
    assert client.get("/api/search/operators?kind=matter", headers=lead).json()["kind"] == "matter"


def test_tag_operator_finds_documents_across_the_firm_by_a_tag_a_person_added(client, space):
    """Plan 33: a tag someone puts on a document can be searched for, with tag: in the documents search box."""
    from app.db.connection import connect

    tag = f"zq{space['tag']}"
    label = f"closing{space['tag']}"
    with connect() as conn:
        conn.execute("INSERT INTO document_tags (document_id, tag, created_by) VALUES (%s, %s, %s)", (space["lease"], label, space["lead"]))
        conn.execute("INSERT INTO document_tags (document_id, tag, created_by) VALUES (%s, %s, %s)", (space["order"], label, space["lead"]))
        conn.commit()
    try:
        assert _found(client, space, f"{tag} tag:{label}") == {"lease", "order"}
        assert _found(client, space, f"{tag} tag:#{label.upper()}") == {"lease", "order"}      # case and a leading # do not matter
        assert _found(client, space, f"{tag} tag:{label} status:final type:order") == {"order"}  # combines with other filters
        assert _found(client, space, f"{tag} -tag:{label}") == {"notice", "memo"}
        assert _found(client, space, f"{tag} tag:no-such-tag-{space['tag']}") == set()
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM document_tags WHERE tag = %s", (label,))
            conn.commit()
