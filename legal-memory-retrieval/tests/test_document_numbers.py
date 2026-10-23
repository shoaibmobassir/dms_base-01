"""Plan 21 S3: permanent document numbers, go-to by number, numbered downloads."""
from __future__ import annotations

import pytest

from app.db.connection import connect
from app.documents import numbers


# ── pure functions ───────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "ref,expected",
    [
        ("85423", (85423, None)),
        (" 85423 ", (85423, None)),
        ("#85423", (85423, None)),
        ("85423.4", (85423, 4)),
        ("85423 v4", (85423, 4)),
        ("85423-v4", (85423, 4)),
        ("85423v4", (85423, 4)),
        ("Doc 85423.4", (85423, 4)),
        ("document #7", (7, None)),
    ],
)
def test_parse_accepts_the_ways_people_write_a_number(ref, expected):
    assert numbers.parse(ref) == expected


@pytest.mark.parametrize("ref", ["", "abc", "85423.", "85423.0", "0", "8.5.4", "DOC-00071", "12 34", "85423.4x", "-5", "1" * 13])
def test_parse_refuses_what_is_not_a_number(ref):
    assert numbers.parse(ref) is None


def test_display():
    assert numbers.display(85423) == "85423"
    assert numbers.display(85423, 4) == "85423.4"
    assert numbers.display(None, 4) is None


@pytest.mark.parametrize(
    "title,ext,number,version,expected",
    [
        ("Share Purchase Agreement", ".docx", 85423, 4, "85423.4 - Share Purchase Agreement.docx"),
        ("Share Purchase Agreement.docx", ".docx", 85423, 4, "85423.4 - Share Purchase Agreement.docx"),
        ("Share Purchase Agreement.DOCX", ".docx", 85423, 1, "85423.1 - Share Purchase Agreement.docx"),
        ("scan.pdf", "", 9, 1, "9.1 - scan.pdf"),
        ('Re: A/B <draft> "final"?', ".eml", 12, 2, "12.2 - Re A B draft final.eml"),
        ("", ".pdf", 5, 1, "5.1 - document.pdf"),
        ("Notes", "txt", None, None, "Notes.txt"),
        ("x" * 400, ".pdf", 1, 1, "1.1 - " + "x" * 150 + ".pdf"),
    ],
)
def test_download_name(title, ext, number, version, expected):
    got = numbers.download_name(title, ext, number, version)
    assert " ".join(got.split()) == expected
    assert not any(ch in got for ch in '<>:"/\\|?*')


# ── database and API ─────────────────────────────────────────────────────────

def test_every_document_has_a_unique_number(seeded):
    with connect("system") as conn:
        # Numbers are per firm (firm_counters), so uniqueness and the counter are checked inside each firm.
        rows = conn.execute(
            """SELECT d.firm_id, count(*) AS n, count(d.doc_number) AS numbered, count(DISTINCT d.doc_number) AS distinct_n,
                      min(d.doc_number) AS lo, max(d.doc_number) AS hi,
                      (SELECT c.value FROM firm_counters c WHERE c.firm_id = d.firm_id AND c.name = 'document') AS counter
               FROM documents d GROUP BY d.firm_id""").fetchall()
    assert rows
    for row in rows:
        assert row["n"] == row["numbered"] == row["distinct_n"] and row["lo"] >= 1, row["firm_id"]
        assert row["counter"] is not None and row["counter"] >= row["hi"], "the counter must be at or past the highest number so none is issued twice"


def test_a_new_document_gets_the_next_number_and_a_deleted_number_is_not_reused(seeded):
    with connect() as conn:
        matter = conn.execute("SELECT matter_id, matter_code, client_id FROM matters ORDER BY matter_id LIMIT 1").fetchone()
        ids = []
        try:
            got = []
            for i in range(2):
                doc_id = f"DOC-NUMTEST{i}"
                ids.append(doc_id)
                conn.execute(
                    """INSERT INTO documents (document_id, matter_id, matter_code, client_id, title, document_type, body)
                       VALUES (%s, %s, %s, %s, 'number test', 'Note', 'x')""",
                    (doc_id, matter["matter_id"], matter["matter_code"], matter["client_id"]),
                )
                got.append(conn.execute("SELECT doc_number FROM documents WHERE document_id = %s", (doc_id,)).fetchone()["doc_number"])
                if i == 0:
                    conn.execute("DELETE FROM documents WHERE document_id = %s", (doc_id,))
            conn.commit()
            assert got[1] > got[0], "a number freed by a delete must never come back"
        finally:
            conn.execute("DELETE FROM documents WHERE document_id = ANY(%s)", (ids,))
            conn.commit()


@pytest.fixture(scope="module")
def versioned(seeded) -> dict:
    """A matter document that has at least two live versions, and a member who can read it."""
    with connect() as conn:
        row = conn.execute(
            """
            SELECT d.document_id, d.doc_number, d.matter_id, d.title, d.current_version_id,
                   (SELECT version_number FROM document_versions WHERE version_id = d.current_version_id) AS current_n,
                   (SELECT min(version_number) FROM document_versions v WHERE v.document_id = d.document_id AND v.deleted_at IS NULL) AS first_n
            FROM documents d
            JOIN permissions p ON p.matter_id = d.matter_id
            WHERE d.home_kind = 'matter' AND NOT p.restricted AND d.archived_at IS NULL AND d.visible_to IS NULL
              AND d.current_version_id IS NOT NULL
              AND (SELECT count(*) FROM document_versions v WHERE v.document_id = d.document_id AND v.deleted_at IS NULL) >= 2
            ORDER BY d.doc_number LIMIT 1
            """
        ).fetchone()
        member = conn.execute("SELECT member_id FROM members WHERE active ORDER BY member_id LIMIT 1").fetchone()["member_id"]
    if row is None:
        pytest.skip("no open matter document with two versions in the seeded data")
    return {**row, "member": member}


def test_go_to_by_number(client, versioned):
    h = {"X-Member-Id": versioned["member"]}
    n = versioned["doc_number"]
    r = client.get(f"/api/documents/by-number/{n}", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["document_id"] == versioned["document_id"]
    assert body["version_id"] == versioned["current_version_id"]
    assert body["display_number"] == f"{n}.{versioned['current_n']}"
    assert body["is_current_version"] is True

    first = client.get(f"/api/documents/by-number/{n}.{versioned['first_n']}", headers=h).json()
    assert first["document_id"] == versioned["document_id"]
    assert first["version_number"] == versioned["first_n"]
    assert first["is_current_version"] is (versioned["first_n"] == versioned["current_n"])

    # other spellings
    assert client.get(f"/api/documents/by-number/%23{n}", headers=h).status_code == 200
    assert client.get(f"/api/documents/by-number/{n} v{versioned['first_n']}", headers=h).json()["version_number"] == versioned["first_n"]


def test_unknown_numbers_versions_and_junk_are_404(client, versioned):
    h = {"X-Member-Id": versioned["member"]}
    with connect() as conn:
        beyond = conn.execute("SELECT max(doc_number) + 100000 AS n FROM documents").fetchone()["n"]
    assert client.get(f"/api/documents/by-number/{beyond}", headers=h).status_code == 404
    assert client.get(f"/api/documents/by-number/{versioned['doc_number']}.9999", headers=h).status_code == 404
    assert client.get("/api/documents/by-number/not-a-number", headers=h).status_code == 404
    assert client.get("/api/documents/by-number/0", headers=h).status_code == 404


def test_a_walled_document_number_looks_like_it_does_not_exist(client, walls):
    wall = walls[0]
    with connect() as conn:
        n = conn.execute("SELECT doc_number FROM documents WHERE document_id = %s", (wall.document_id,)).fetchone()["doc_number"]
        beyond = conn.execute("SELECT max(doc_number) + 100000 AS n FROM documents").fetchone()["n"]
    inside = client.get(f"/api/documents/by-number/{n}", headers={"X-Member-Id": wall.insider})
    assert inside.status_code == 200 and inside.json()["document_id"] == wall.document_id
    outside = client.get(f"/api/documents/by-number/{n}", headers={"X-Member-Id": wall.outsider})
    missing = client.get(f"/api/documents/by-number/{beyond}", headers={"X-Member-Id": wall.outsider})
    assert outside.status_code == missing.status_code == 404
    assert outside.json() == missing.json(), "a walled number must be indistinguishable from an unused one"


def test_a_never_reversioned_document_is_its_own_version_one(client, seeded):
    with connect() as conn:
        row = conn.execute(
            """SELECT d.document_id, d.doc_number FROM documents d JOIN permissions p ON p.matter_id = d.matter_id
               WHERE d.home_kind = 'matter' AND NOT p.restricted AND d.current_version_id IS NULL AND d.visible_to IS NULL
                 AND d.archived_at IS NULL ORDER BY d.doc_number LIMIT 1"""
        ).fetchone()
        member = conn.execute("SELECT member_id FROM members WHERE active ORDER BY member_id LIMIT 1").fetchone()["member_id"]
    if row is None:
        pytest.skip("every seeded document has versions")
    h = {"X-Member-Id": member}
    plain = client.get(f"/api/documents/by-number/{row['doc_number']}", headers=h).json()
    assert plain["display_number"] == f"{row['doc_number']}.1" and plain["version_number"] == 1
    assert client.get(f"/api/documents/by-number/{row['doc_number']}.1", headers=h).json()["document_id"] == row["document_id"]
    assert client.get(f"/api/documents/by-number/{row['doc_number']}.2", headers=h).status_code == 404
    detail = client.get(f"/api/documents/{row['document_id']}?lean=true", headers=h).json()
    assert detail["doc_number"] == row["doc_number"] and detail["display_number"] == f"{row['doc_number']}.1"


def test_detail_and_list_carry_the_number_and_the_list_finds_by_number(client, versioned):
    h = {"X-Member-Id": versioned["member"]}
    n = versioned["doc_number"]
    detail = client.get(f"/api/documents/{versioned['document_id']}?lean=true", headers=h).json()
    assert detail["doc_number"] == n and detail["display_number"] == f"{n}.{versioned['current_n']}"

    found = client.get(f"/api/documents?q={n}&homes=all&limit=200", headers=h).json()["items"]
    assert versioned["document_id"] in {d["document_id"] for d in found}
    assert all("doc_number" in d for d in found)
    with_version = client.get(f"/api/documents?q={n}.{versioned['current_n']}&homes=all&limit=200", headers=h).json()["items"]
    assert versioned["document_id"] in {d["document_id"] for d in with_version}

    by_number = client.get(f"/api/documents?matter_id={versioned['matter_id']}&sort=number&dir=asc&limit=200", headers=h).json()["items"]
    order = [d["doc_number"] for d in by_number]
    assert order == sorted(order)


def test_download_carries_number_and_version(client, seeded):
    from urllib.parse import unquote

    with connect() as conn:
        rows = conn.execute(
            """SELECT d.document_id, d.doc_number, v.version_number, v.storage_uri
               FROM documents d JOIN document_versions v ON v.version_id = d.current_version_id
               JOIN permissions p ON p.matter_id = d.matter_id
               WHERE d.home_kind = 'matter' AND NOT p.restricted AND d.visible_to IS NULL AND d.archived_at IS NULL
                 AND v.storage_uri IS NOT NULL AND v.deleted_at IS NULL
               ORDER BY d.doc_number DESC LIMIT 25"""
        ).fetchall()
        member = conn.execute("SELECT member_id FROM members WHERE active ORDER BY member_id LIMIT 1").fetchone()["member_id"]
    h = {"X-Member-Id": member}
    for row in rows:
        r = client.get(f"/api/documents/{row['document_id']}/download", headers=h)
        if r.status_code != 200:
            continue  # the file itself is not in this checkout's object store
        name = unquote(r.headers["content-disposition"].split("filename*=UTF-8''", 1)[1])
        assert name.startswith(f"{row['doc_number']}.{row['version_number']} - "), name
        assert name.lower().endswith(row["storage_uri"].rsplit(".", 1)[-1].lower())
        return
    pytest.skip("no seeded matter document has a stored file in this object store")


def test_global_search_finds_by_number_and_shows_numbers_not_keys(client, versioned):
    """Decision record 21c §3: people type and see numbers; internal keys stay internal."""
    h = {"X-Member-Id": versioned["member"]}
    n = versioned["doc_number"]
    docs = [r for r in client.get(f"/api/search?q={n}&kind=document&limit=50", headers=h).json()["results"]]
    hit = next(r for r in docs if r["id"] == versioned["document_id"])
    assert hit["code"] == str(n)

    with connect() as conn:
        m = conn.execute("SELECT matter_id, matter_number, matter_code FROM matters WHERE matter_id = %s", (versioned["matter_id"],)).fetchone()
        c = conn.execute("SELECT client_id, client_number FROM clients WHERE client_number IS NOT NULL ORDER BY client_seq LIMIT 1").fetchone()
    matters = client.get(f"/api/search?q={m['matter_number']}&kind=matter&limit=50", headers=h).json()["results"]
    hit = next(r for r in matters if r["id"] == m["matter_id"])
    assert hit["code"] == m["matter_number"] and hit["reference"] == m["matter_code"]
    # The older reference still finds the matter.
    assert m["matter_id"] in {r["id"] for r in client.get(f"/api/search?q={m['matter_code']}&kind=matter&limit=50", headers=h).json()["results"]}

    clients = client.get(f"/api/search?q={c['client_number']}&kind=client&limit=50", headers=h).json()["results"]
    assert any(r["id"] == c["client_id"] and r["code"] == c["client_number"] for r in clients)
