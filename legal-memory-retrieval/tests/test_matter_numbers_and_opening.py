"""Plan 21 S4: client and matter numbers, the matter lifecycle (Pending → Open ⇄ On hold →
Closed → Archived) and the conflict check a matter needs before it opens.

Through the HTTP API against the real database. Everything created here is removed.
"""
from __future__ import annotations

import json
import uuid

import pytest

from app import access
from app.db.connection import connect
from app.firm import FirmError, numbering
from tests.conftest import as_member

CLIENT = "CLI-00901"  # Acme Technologies (active)
_MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                  "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")


@pytest.fixture(scope="module")
def cast(seeded):
    with connect() as conn:
        def holders(role):
            return [r["member_id"] for r in conn.execute(
                "SELECT mr.member_id FROM member_roles mr JOIN members m USING (member_id) WHERE mr.role_key = %s AND m.active ORDER BY 1", (role,))]
        partners = [m for m in holders("partner") if access.has_permission(conn, m, "matters.create")]
        # Plain fee earners (associates): no firm-wide powers beyond opening matters (they may open them, plan 29 Q2).
        earners = [m for m in holders("fee_earner") if not access.has_permission(conn, m, "walls.manage") and not access.has_permission(conn, m, "roles.manage") and access.member_roles(conn, m) == ["fee_earner"]]
        risk = holders("risk_compliance")
        admins = [m for m in holders("firm_admin") if access.has_permission(conn, m, "settings.manage")]
        acme = conn.execute("SELECT name, status FROM clients WHERE client_id = %s", (CLIENT,)).fetchone()
    if not partners or not earners or not risk or not admins or not acme or acme["status"] != "active":
        pytest.skip("needs a partner, a fee earner, a risk officer, an admin and the seeded Acme client")
    return {"partner": partners[0], "associate": earners[0], "risk": risk[0], "admin": admins[0], "client_name": acme["name"]}


@pytest.fixture
def made():
    """Collect what a test creates; remove it afterwards and put firm settings back."""
    with connect() as conn:
        settings_before = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM firm_settings").fetchall()}
    box = {"matters": [], "clients": [], "checks": [], "documents": []}
    yield box
    with connect() as conn:
        for doc in box["documents"]:
            conn.execute("DELETE FROM documents WHERE document_id = %s", (doc,))
        for mid in box["matters"]:
            conn.execute("DELETE FROM documents WHERE matter_id = %s", (mid,))
            for t in _MATTER_TABLES:
                conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM matter_links WHERE related_matter_id = %s", (mid,))
            conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        for cid in box["clients"]:
            conn.execute("DELETE FROM clients WHERE client_id = %s", (cid,))
        for chk in box["checks"]:
            conn.execute("DELETE FROM conflict_checks WHERE check_id = %s", (chk,))
        conn.execute("DELETE FROM firm_settings")
        for key, value in settings_before.items():
            conn.execute("INSERT INTO firm_settings (key, value) VALUES (%s, %s::jsonb)", (key, json.dumps(value)))
        conn.commit()


def _setting(client, cast, key, value):
    r = client.put(f"/api/settings/{key}", json={"value": value}, headers=as_member(cast["admin"]))
    assert r.status_code == 200, r.text


def _check(client, cast, made, names, matter_id=None) -> dict:
    r = client.post("/api/conflicts/check", json={"names": names, "purpose": "matter opening", "matter_id": matter_id},
                    headers=as_member(cast["partner"]))
    assert r.status_code == 201, r.text
    made["checks"].append(r.json()["check_id"])
    return r.json()


def _matter(client, cast, made, expect=201, **extra):
    body = {"title": f"Lifecycle test {uuid.uuid4().hex[:6]}", "client_id": CLIENT, "practice_area": "Corporate", **extra}
    r = client.post("/api/matters", json=body, headers=as_member(cast["partner"]))
    assert r.status_code == expect, r.text
    if r.status_code == 201:
        made["matters"].append(r.json()["matter_id"])
        # Opening a matter queues a rebuild of its search profile; let it finish before the next step
        # (two cold loads of the embedding model at once can stall) and before the rows are removed.
        from app.documents.editing import wait_for_indexing

        wait_for_indexing()
    return r.json()


def _unique_party() -> str:
    return f"Zyqx {uuid.uuid4().hex[:10]} Holdings"


# ── numbers ──────────────────────────────────────────────────────────────────

def test_render_fills_only_plain_tokens():
    assert numbering.render("{client}-{seq:04}", client="00042", seq=7) == "00042-0007"
    assert numbering.render("{year}/{seq}", year=2026, seq=12) == "2026/12"
    for bad in ("{nope}", "{seq.__class__}", "{seq!r}", "{seq:>5}"):
        with pytest.raises(FirmError):
            numbering.render(bad, seq=1)


def test_existing_clients_and_matters_have_unique_numbers(seeded):
    with connect() as conn:
        # Numbers are each firm's own; the owner login used here sees every firm, so check the seeded firm.
        c = conn.execute("SELECT count(*) AS n, count(client_number) AS numbered, count(DISTINCT lower(client_number)) AS uniq "
                         "FROM clients WHERE firm_id = 'FIRM-00001'").fetchone()
        m = conn.execute(
            """SELECT count(*) FILTER (WHERE matter_number IS NOT NULL) AS numbered,
                      count(DISTINCT lower(matter_number)) AS uniq
               FROM matters WHERE firm_id = 'FIRM-00001'"""
        ).fetchone()
    assert c["n"] == c["numbered"] == c["uniq"]
    assert m["numbered"] == m["uniq"] and m["numbered"] > 0


def test_matter_numbers_run_per_client_in_the_firms_format(client, cast, made):
    _setting(client, cast, "matters.require_conflict_check", False)
    with connect() as conn:
        client_number = conn.execute("SELECT client_number FROM clients WHERE client_id = %s", (CLIENT,)).fetchone()["client_number"]
        last = conn.execute("SELECT coalesce(max(client_matter_seq), 0) AS n FROM matters WHERE client_id = %s", (CLIENT,)).fetchone()["n"]
    a = _matter(client, cast, made)
    b = _matter(client, cast, made)
    assert a["matter_number"] == f"{client_number}-{last + 1:04d}"
    assert b["matter_number"] == f"{client_number}-{last + 2:04d}"

    _setting(client, cast, "numbering.matter_format", "{client}.{year}.{seq:03}")
    c = _matter(client, cast, made, opened_date="2031-02-03")
    assert c["matter_number"] == f"{client_number}.2031.{last + 3:03d}"
    # Numbers already given do not change when the format does.
    again = client.get(f"/api/matters/{a['matter_id']}", headers=as_member(cast["partner"])).json()
    assert again["matter"]["matter_number"] == a["matter_number"]


def test_a_new_client_gets_the_next_number_in_the_firms_format(client, cast, made):
    _setting(client, cast, "numbering.client_format", "C{seq:06}")
    name = f"Numbering Test {uuid.uuid4().hex[:8]} Pvt Ltd"
    check = _check(client, cast, made, [name])
    assert check["decision"] == "clear"
    with connect() as conn:
        before = conn.execute("SELECT coalesce(max(value), 0) AS n FROM firm_counters WHERE name = 'client'").fetchone()["n"]
    r = client.post("/api/clients", json={"name": name, "check_id": check["check_id"]}, headers=as_member(cast["partner"]))
    assert r.status_code == 201, r.text
    made["clients"].append(r.json()["client_id"])
    with connect() as conn:
        row = conn.execute("SELECT client_seq, client_number FROM clients WHERE client_id = %s", (r.json()["client_id"],)).fetchone()
    assert r.json()["client_number"] == row["client_number"] == f"C{row['client_seq']:06d}"
    # The running number is the firm's own and follows on without a gap; the internal key (CLI-nnnnn) is a
    # database-wide sequence, so it need not match.
    assert row["client_seq"] == before + 1
    assert r.json()["client_id"].startswith("CLI-")


# ── a matter is Pending until a conflict check clears it ─────────────────────

def test_without_a_conflict_check_a_new_matter_is_pending(client, cast, made):
    _setting(client, cast, "matters.require_conflict_check", True)
    m = _matter(client, cast, made, opposing_party=_unique_party())
    assert m["status"] == "Pending" and m["conflict_check_id"] is None

    h = as_member(cast["partner"])
    # It cannot be opened, edited open, or closed yet.
    r = client.post(f"/api/matters/{m['matter_id']}/open", headers=h)
    assert r.status_code == 409 and "conflict check" in r.json()["detail"]["message"]
    assert client.patch(f"/api/matters/{m['matter_id']}", json={"changes": {"status": "Open"}}, headers=h).status_code == 409
    assert client.post(f"/api/matters/{m['matter_id']}/close", json={"outcome": "n/a"}, headers=h).status_code == 409
    # Other details can still be edited while it waits.
    assert client.patch(f"/api/matters/{m['matter_id']}", json={"changes": {"court": "Delhi High Court"}}, headers=h).status_code == 200


def test_documents_cannot_be_filed_into_a_pending_matter(client, cast, made):
    _setting(client, cast, "matters.require_conflict_check", True)
    m = _matter(client, cast, made)
    h = as_member(cast["partner"])
    r = client.post("/api/documents/ingest", headers=h, json={"title": "early note", "matter_id": m["matter_id"], "body": "x", "document_type": "Note"})
    assert r.status_code == 409 and "pending" in r.json()["detail"].lower()
    r = client.post("/api/uploads/batches", data={"matter_id": m["matter_id"]}, headers=h,
                    files=[("files", ("note.txt", b"hello", "text/plain"))])
    assert r.status_code == 409 and "pending" in r.json()["detail"].lower()

    # A firm can allow it.
    _setting(client, cast, "matters.pending_accepts_documents", True)
    r = client.post("/api/documents/ingest", headers=h, json={"title": "early note", "matter_id": m["matter_id"], "body": "x", "document_type": "Note"})
    assert r.status_code == 200, r.text
    made["documents"].append(r.json()["document_id"])


def test_a_clear_check_covering_the_other_side_opens_the_matter(client, cast, made):
    _setting(client, cast, "matters.require_conflict_check", True)
    party = _unique_party()
    m = _matter(client, cast, made, opposing_party=party)
    h = as_member(cast["partner"])

    # A check that does not name the other side is refused.
    wrong = _check(client, cast, made, [_unique_party()])
    r = client.post(f"/api/matters/{m['matter_id']}/conflict-check", json={"check_id": wrong["check_id"]}, headers=h)
    assert r.status_code == 422 and party in r.json()["detail"]["message"]
    assert client.post(f"/api/matters/{m['matter_id']}/conflict-check", json={"check_id": "CHK-NOPE"}, headers=h).status_code == 422

    # Run for this matter, the check does not trip over the matter's own other side…
    good = _check(client, cast, made, [party], matter_id=m["matter_id"])
    assert good["decision"] == "clear"
    # …while a check run without saying so does find it (another team asking about the same party must see it).
    assert _check(client, cast, made, [party])["decision"] is None
    r = client.post(f"/api/matters/{m['matter_id']}/conflict-check", json={"check_id": good["check_id"]}, headers=h)
    assert r.status_code == 200 and r.json()["conflict_check_id"] == good["check_id"] and r.json()["status"] == "Pending"

    r = client.post(f"/api/matters/{m['matter_id']}/open", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "Open"
    assert client.post(f"/api/matters/{m['matter_id']}/open", headers=h).status_code == 409  # already open

    with connect() as conn:
        actions = [r["action"] for r in conn.execute(
            "SELECT action FROM audit_events WHERE matter_id = %s ORDER BY seq", (m["matter_id"],)).fetchall()]
    assert "matter.conflict_recorded" in actions and "matter.status_changed" in actions


def test_a_check_with_hits_waits_for_risk(client, cast, made):
    _setting(client, cast, "matters.require_conflict_check", True)
    # The other side is an existing client of the firm: the check finds it and waits for Risk.
    m = _matter(client, cast, made, opposing_party=cast["client_name"])
    h = as_member(cast["partner"])
    check = _check(client, cast, made, [cast["client_name"]])
    assert check["decision"] is None
    assert client.post(f"/api/matters/{m['matter_id']}/conflict-check", json={"check_id": check["check_id"]}, headers=h).status_code == 200
    r = client.post(f"/api/matters/{m['matter_id']}/open", headers=h)
    assert r.status_code == 409 and "Risk" in r.json()["detail"]["message"]

    decided = client.post(f"/api/conflicts/{check['check_id']}/decision", json={"decision": "waived", "notes": "informed consent on file"},
                          headers=as_member(cast["risk"]))
    assert decided.status_code == 200, decided.text
    assert client.post(f"/api/matters/{m['matter_id']}/open", headers=h).json()["status"] == "Open"


def test_a_conflict_blocks_the_matter(client, cast, made):
    _setting(client, cast, "matters.require_conflict_check", True)
    m = _matter(client, cast, made, opposing_party=cast["client_name"])
    h = as_member(cast["partner"])
    check = _check(client, cast, made, [cast["client_name"]])
    assert client.post(f"/api/conflicts/{check['check_id']}/decision", json={"decision": "conflict", "notes": "acts against a current client"},
                       headers=as_member(cast["risk"])).status_code == 200
    r = client.post(f"/api/matters/{m['matter_id']}/conflict-check", json={"check_id": check["check_id"]}, headers=h)
    assert r.status_code == 409 and "conflict" in r.json()["detail"]["message"].lower()
    assert client.post(f"/api/matters/{m['matter_id']}/open", headers=h).status_code == 409


def test_a_cleared_check_at_creation_opens_the_matter_at_once(client, cast, made):
    _setting(client, cast, "matters.require_conflict_check", True)
    party = _unique_party()
    check = _check(client, cast, made, [party, "Second Respondent Ltd " + uuid.uuid4().hex[:6]])
    m = _matter(client, cast, made, opposing_party=party, conflict_check_id=check["check_id"])
    assert m["status"] == "Open" and m["conflict_check_id"] == check["check_id"] and m["conflict_decision"] == "clear"

    # Two parties on the other side: both must have been checked.
    two = f"{party}; {_unique_party()}"
    r = client.post("/api/matters", headers=as_member(cast["partner"]), json={
        "title": "two parties", "client_id": CLIENT, "practice_area": "Corporate", "opposing_party": two, "conflict_check_id": check["check_id"]})
    assert r.status_code == 422


def test_no_other_side_named_the_check_must_cover_the_client(client, cast, made):
    _setting(client, cast, "matters.require_conflict_check", True)
    stranger = _check(client, cast, made, [_unique_party()])
    r = client.post("/api/matters", headers=as_member(cast["partner"]), json={
        "title": "advisory", "client_id": CLIENT, "practice_area": "Corporate", "conflict_check_id": stranger["check_id"]})
    assert r.status_code == 422 and cast["client_name"] in r.json()["detail"]["message"]


def test_a_firm_can_switch_the_requirement_off(client, cast, made):
    _setting(client, cast, "matters.require_conflict_check", False)
    assert _matter(client, cast, made, opposing_party=_unique_party())["status"] == "Open"


def test_only_someone_who_manages_the_matter_can_open_it(client, cast, made):
    _setting(client, cast, "matters.require_conflict_check", True)
    party = _unique_party()
    m = _matter(client, cast, made, opposing_party=party, team=[{"member_id": cast["associate"], "role": "Associate"}])
    check = _check(client, cast, made, [party], matter_id=m["matter_id"])
    assoc = as_member(cast["associate"])
    assert client.post(f"/api/matters/{m['matter_id']}/conflict-check", json={"check_id": check["check_id"]}, headers=assoc).status_code == 403
    assert client.post(f"/api/matters/{m['matter_id']}/open", headers=assoc).status_code == 403


# ── closed → archived ────────────────────────────────────────────────────────

def test_archive_and_bring_back(client, cast, made):
    _setting(client, cast, "matters.require_conflict_check", False)
    m = _matter(client, cast, made)
    h = as_member(cast["partner"])
    mid = m["matter_id"]
    assert client.post(f"/api/matters/{mid}/archive", headers=h).status_code == 409  # only a closed matter
    assert client.post(f"/api/matters/{mid}/close", json={"outcome": "Completed"}, headers=h).status_code == 200
    r = client.post(f"/api/matters/{mid}/archive", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "Archived"

    # An archived matter is not edited, reopened or re-closed in place.
    assert client.patch(f"/api/matters/{mid}", json={"changes": {"status": "Open"}}, headers=h).status_code == 409
    assert client.post(f"/api/matters/{mid}/reopen", json={"reason": "new instruction"}, headers=h).status_code == 409
    assert client.post(f"/api/matters/{mid}/close", json={"outcome": "again"}, headers=h).status_code == 409
    assert client.post(f"/api/matters/{mid}/unarchive", json={"reason": ""}, headers=h).status_code == 422

    r = client.post(f"/api/matters/{mid}/unarchive", json={"reason": "client asked for the file"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "Closed"
    assert client.post(f"/api/matters/{mid}/reopen", json={"reason": "new instruction"}, headers=h).json()["status"] == "Open"
    with connect() as conn:
        row = conn.execute(
            "SELECT detail FROM audit_events WHERE matter_id = %s AND action = 'matter.status_changed' AND detail->>'from' = 'Archived'", (mid,)
        ).fetchone()
    assert row["detail"]["reason"] == "client asked for the file"


def test_status_edit_rules(client, cast, made):
    _setting(client, cast, "matters.require_conflict_check", False)
    m = _matter(client, cast, made)
    h = as_member(cast["partner"])
    mid = m["matter_id"]
    assert client.patch(f"/api/matters/{mid}", json={"changes": {"status": "On hold"}}, headers=h).json()["status"] == "On hold"
    assert client.patch(f"/api/matters/{mid}", json={"changes": {"status": "Open"}}, headers=h).json()["status"] == "Open"
    for refused in ("Pending", "Archived", "Dormant"):
        assert client.patch(f"/api/matters/{mid}", json={"changes": {"status": refused}}, headers=h).status_code == 422, refused


def test_matter_lists_and_pages_carry_the_number(client, cast, made):
    _setting(client, cast, "matters.require_conflict_check", False)
    m = _matter(client, cast, made)
    h = as_member(cast["partner"])
    detail = client.get(f"/api/matters/{m['matter_id']}", headers=h).json()
    assert detail["matter"]["matter_number"] == m["matter_number"]
    found = client.get(f"/api/matters?q={m['matter_number']}&status=all", headers=h).json()["items"]
    assert [x["matter_id"] for x in found] == [m["matter_id"]]
    assert found[0]["matter_number"] == m["matter_number"]
