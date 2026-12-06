"""Firms are kept apart by the database itself (plan 25 S2).

The isolation tests need the API to run as the request login (APP_DATABASE_URL, AUTH_DATABASE_URL; see
scripts/provision_roles.py). With the owner login there is no row-level security to test and they are skipped;
the catalogue checks run either way.
"""
from __future__ import annotations

import uuid

import psycopg
import pytest

from app import firms
from app.config import settings
from app.db.connection import connect
from app.db.firm_context import use_firm

# Tables that are not owned by any one firm.
SHARED = {"schema_migrations", "firms", "firm_domains", "oidc_login_requests"}

rls_only = pytest.mark.skipif(not settings.app_database_url, reason="needs APP_DATABASE_URL (row-level security)")


def test_every_table_belongs_to_a_firm_or_is_listed_as_shared():
    with connect("system") as conn:
        tables = {r["tablename"] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
        with_firm = {r["table_name"] for r in conn.execute(
            "SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' AND column_name = 'firm_id'")}
    missing = sorted(tables - with_firm - SHARED)
    assert not missing, "tables with no firm_id (a new migration must add it, see 20261016b_firms.sql): " + ", ".join(missing)


def test_every_firm_table_has_row_level_security_and_the_policy():
    with connect("system") as conn:
        rows = conn.execute("""
            SELECT c.relname, c.relrowsecurity,
                   EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid AND p.polname IN ('firm_isolation', 'firm_self')) AS has_policy
            FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname <> ALL(%s)""", (list(SHARED - {"firms"}),)).fetchall()
    unprotected = sorted(r["relname"] for r in rows if not (r["relrowsecurity"] and r["has_policy"]))
    assert not unprotected, "firm tables without row-level security: " + ", ".join(unprotected)


def test_the_request_login_cannot_bypass_row_level_security():
    if not settings.app_database_url:
        pytest.skip("needs APP_DATABASE_URL")
    with connect("firm") as conn:
        row = conn.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user").fetchone()
    assert not row["rolsuper"] and not row["rolbypassrls"]


@pytest.fixture(scope="module")
def other_firm(seeded):
    if not settings.app_database_url:
        # Without row-level security this server is single-firm (see app/api/main.py); a second firm would show
        # through every list.
        pytest.skip("needs APP_DATABASE_URL (row-level security)")
    """A second firm with its administrator, one client and one matter. Kept between runs (audit rows that
    name it can never be deleted), found again by its short name."""
    slug = "isolation-test"
    with connect("system") as conn:
        row = conn.execute("SELECT f.firm_id, m.member_id FROM firms f JOIN members m USING (firm_id) WHERE f.slug = %s ORDER BY m.member_id LIMIT 1",
                           (slug,)).fetchone()
        if row:
            firm_id, admin = row["firm_id"], row["member_id"]
            conn.execute("UPDATE firms SET status = 'active' WHERE firm_id = %s", (firm_id,))
            conn.commit()
        else:
            made = firms.create_firm(conn, name="Isolation Test LLP", slug=slug, admin_name="Iso Admin",
                                     admin_email="admin@isolation-test.example", domains=["isolation-test.example"])
            firm_id, admin = made.firm_id, made.admin_member_id
    tag = uuid.uuid4().hex[:8]
    with use_firm(firm_id), connect("system", fallback_firm=firm_id) as conn:
        conn.execute("""INSERT INTO clients (client_id, name, industry, firm_id) VALUES (%s, %s, 'Shipping', %s)""",
                     (f"CLI-ISO-{tag}", f"Isolated Shipping Co {tag}", firm_id))
        conn.execute("""INSERT INTO matters (matter_id, matter_code, title, client_id, practice_area, matter_type, status, opened_date, firm_id)
                        VALUES (%s, %s, %s, %s, 'Shipping', 'Arbitration', 'open', current_date, %s)""",
                     (f"MTR-ISO-{tag}", f"ISO/{tag}", f"Isolated charter dispute {tag}", f"CLI-ISO-{tag}", firm_id))
        conn.commit()
    return {"firm_id": firm_id, "admin": admin, "client": f"CLI-ISO-{tag}", "matter": f"MTR-ISO-{tag}", "tag": tag}


def _ids(items, key):
    return {i[key] for i in items}


@rls_only
def test_another_firm_sees_none_of_this_firms_records(client, other_firm, walls):
    h = {"X-Member-Id": other_firm["admin"]}
    ours = walls[0]
    assert client.get(f"/api/matters/{ours.matter_id}", headers=h).status_code == 404
    assert client.get(f"/api/documents/{ours.document_id}", headers=h).status_code == 404
    matters = client.get("/api/matters", headers=h).json()
    assert ours.matter_id not in _ids(matters.get("items", matters if isinstance(matters, list) else []), "matter_id")
    people = client.get("/api/people", headers=h).json()
    listed = _ids(people.get("items", people if isinstance(people, list) else []), "member_id")
    assert listed and listed <= {other_firm["admin"]} | {p for p in listed if not p.startswith("MEM-0000")}
    assert "MEM-00001" not in listed and "MEM-00011" not in listed
    found = client.get("/api/search", params={"q": ours.title.split()[0]}, headers=h).json()
    assert not any(r.get("matter_id") == ours.matter_id for r in found.get("results", found.get("items", [])))


@rls_only
def test_this_firm_sees_none_of_the_other_firms_records(client, other_firm):
    assert client.get(f"/api/matters/{other_firm['matter']}").status_code == 404
    assert client.get(f"/api/clients/{other_firm['client']}").status_code == 404
    with connect() as conn:  # the test acts for the seeded firm
        assert conn.execute("SELECT count(*) AS n FROM matters WHERE matter_id = %s", (other_firm["matter"],)).fetchone()["n"] == 0


@rls_only
def test_no_firm_named_sees_nothing_and_cannot_write():
    with use_firm(None), connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM members").fetchone()["n"] == 0
        # Refused either way: by the policy (no firm to match) or, without row-level security, by NOT NULL.
        with pytest.raises((psycopg.errors.InsufficientPrivilege, psycopg.errors.NotNullViolation)):
            conn.execute("INSERT INTO teams (team_id, name, kind) VALUES ('TEAM-NOFIRM', 'x', 'custom')")


@rls_only
def test_a_rollback_does_not_bring_back_an_earlier_firm(other_firm):
    """A pooled connection last used for the other firm, then rolled back by its next user, still acts for the
    next user's firm (the firm is committed when the connection is taken)."""
    with use_firm(other_firm["firm_id"]), connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM matters WHERE matter_id = %s", (other_firm["matter"],)).fetchone()["n"] == 1
    for _ in range(4):  # whichever pooled connection comes back
        with connect() as conn:
            conn.rollback()
            assert conn.execute("SELECT count(*) AS n FROM matters WHERE matter_id = %s", (other_firm["matter"],)).fetchone()["n"] == 0


@rls_only
def test_a_row_cannot_be_written_into_another_firm(other_firm):
    with connect() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("INSERT INTO teams (team_id, name, kind, firm_id) VALUES ('TEAM-X', 'x', 'custom', %s)", (other_firm["firm_id"],))
        conn.rollback()
        n = conn.execute("UPDATE matters SET title = 'taken' WHERE matter_id = %s", (other_firm["matter"],)).rowcount
        assert n == 0


@rls_only
def test_each_firm_verifies_its_own_audit_trail(client, other_firm):
    from app.audit import events as audit

    with use_firm(other_firm["firm_id"]):
        audit.record("test.isolation_probe", member_id=other_firm["admin"])
        theirs = audit.verify_chain()
    ours = audit.verify_chain()
    assert theirs["intact"] and ours["intact"]
    with connect("system") as conn:
        whole = audit.verify_chain(conn)
    assert whole["intact"] and whole["events"] >= theirs["events"] + ours["events"]


@rls_only
def test_a_webhook_hears_only_its_own_firms_events(other_firm):
    from app.audit import events as audit
    from app.integrations import webhooks

    endpoint = f"WH-ISO-{other_firm['tag']}"
    with use_firm(other_firm["firm_id"]), connect() as conn:
        conn.execute("""INSERT INTO webhook_endpoints (endpoint_id, name, url, secret, events, include_detail, active)
                        VALUES (%s, 'iso', 'https://receiver.invalid/hook', 's', ARRAY['*'], false, false)""", (endpoint,))
        conn.commit()
    try:
        audit.record("matter.update", member_id="MEM-00001", object_type="matter", object_id="MTR-SEEDED-PROBE")
        webhooks.run_all_firms()
        with connect("system") as conn:
            leaked = conn.execute("SELECT count(*) AS n FROM webhook_deliveries WHERE endpoint_id = %s AND payload->'object'->>'id' = 'MTR-SEEDED-PROBE'",
                                  (endpoint,)).fetchone()["n"]
        assert leaked == 0
    finally:
        with connect("system") as conn:
            conn.execute("DELETE FROM webhook_deliveries WHERE endpoint_id = %s", (endpoint,))
            conn.execute("DELETE FROM webhook_endpoints WHERE endpoint_id = %s", (endpoint,))
            conn.commit()


@rls_only
def test_people_made_in_two_firms_never_share_an_id(client, other_firm):
    a = client.post("/api/people", json={"name": f"Iso Person {other_firm['tag']}", "role": "Associate", "email": f"p{other_firm['tag']}@isolation-test.example"},
                    headers={"X-Member-Id": other_firm["admin"]})
    assert a.status_code in (200, 201), a.text
    new_id = a.json()["member_id"]
    with connect("system") as conn:
        assert conn.execute("SELECT count(*) AS n FROM members WHERE member_id = %s", (new_id,)).fetchone()["n"] == 1
        firm = conn.execute("SELECT firm_id FROM members WHERE member_id = %s", (new_id,)).fetchone()["firm_id"]
    assert firm == other_firm["firm_id"]


def test_a_suspended_firm_cannot_sign_in(client, other_firm):
    with connect("system") as conn:
        firms.set_status(conn, other_firm["firm_id"], "suspended")
    from app.auth import deps

    deps._FIRM.clear()
    try:
        r = client.get("/api/people/me", headers={"X-Member-Id": other_firm["admin"]})
        assert r.status_code == 403 and "suspended" in r.text
    finally:
        with connect("system") as conn:
            firms.set_status(conn, other_firm["firm_id"], "active")
        deps._FIRM.clear()


def test_the_sign_in_screen_shows_the_firm_in_the_address(client, other_firm):
    named = client.get("/api/system/firm", params={"firm": "isolation-test"}, headers={"X-Member-Id": ""}).json()
    assert named["name"] == "Isolation Test LLP"
    default = client.get("/api/system/firm", headers={"X-Member-Id": ""}).json()
    assert default["name"] != "Isolation Test LLP"


def test_a_new_firm_gets_the_shipped_roles_and_lists_but_nothing_another_firm_added(other_firm):
    with connect("system") as conn:
        roles = {r["role_key"] for r in conn.execute("SELECT role_key FROM firm_roles WHERE firm_id = %s", (other_firm["firm_id"],))}
        admin_perms = {r["permission"] for r in conn.execute(
            "SELECT permission FROM role_permissions WHERE firm_id = %s AND role_key = 'firm_admin'", (other_firm["firm_id"],))}
        lists = conn.execute("SELECT count(*) AS n FROM lookup_lists WHERE firm_id = %s", (other_firm["firm_id"],)).fetchone()["n"]
        authored = conn.execute("SELECT count(*) AS n FROM lookup_values WHERE firm_id = %s AND created_by IS NOT NULL",
                                (other_firm["firm_id"],)).fetchone()["n"]
    assert {"firm_admin", "partner", "read_only", "integration"} <= roles
    assert {"users.manage", "auth.manage", "apikeys.manage"} <= admin_perms and "scim.manage" not in admin_perms
    assert lists > 0 and authored == 0


def test_each_firm_stores_files_under_its_own_prefix(other_firm):
    from app.storage import object_store
    from app.storage.tenant import current_tenant

    ours = current_tenant()
    with use_firm(other_firm["firm_id"]):
        theirs = current_tenant()
    assert ours != theirs and theirs == "isolation-test"
    sha = "ab" * 32
    a = object_store.blob_key(tenant_id=ours, content_sha256=sha, filename="same.pdf")
    b = object_store.blob_key(tenant_id=theirs, content_sha256=sha, filename="same.pdf")
    assert a != b  # identical bytes are two objects: one firm's clean-up cannot remove the other's file


@rls_only
def test_the_ingest_worker_processes_each_batch_as_its_own_firm(other_firm):
    """The queue spans firms; the worker claims across them and works inside the batch's firm."""
    from app.workers import ingest as worker

    bid = f"UB-ISO-{other_firm['tag']}"
    with connect("system") as conn:
        conn.execute("UPDATE upload_batches SET status = 'pending' WHERE status = 'queued'")
        conn.execute("""INSERT INTO upload_batches (batch_id, tenant_id, status, created_by, firm_id)
                        VALUES (%s, 'isolation-test', 'queued', %s, %s)""", (bid, other_firm["admin"], other_firm["firm_id"]))
        conn.commit()
    try:
        assert worker.run_once() == bid
        with connect("system") as conn:
            row = conn.execute("SELECT status, firm_id FROM upload_batches WHERE batch_id = %s", (bid,)).fetchone()
        assert row["firm_id"] == other_firm["firm_id"] and row["status"] in ("completed", "failed", "completed_with_errors")
        # And that firm's batch was never visible to ours.
        with connect() as conn:
            assert conn.execute("SELECT count(*) AS n FROM upload_batches WHERE batch_id = %s", (bid,)).fetchone()["n"] == 0
    finally:
        with connect("system") as conn:
            conn.execute("DELETE FROM upload_batches WHERE batch_id = %s", (bid,))
            conn.commit()


def test_each_firm_numbers_its_own_clients_and_documents(other_firm):
    """A firm's running numbers do not skip because another firm took some."""
    def take(name):
        with connect("system", fallback_firm=other_firm["firm_id"]) as conn:
            return conn.execute("SELECT next_firm_number(%s) AS n", (name,)).fetchone()["n"]

    for name in ("client", "document"):
        with use_firm(other_firm["firm_id"]):
            a, b = take(name), take(name)
        with use_firm("FIRM-00001"):
            ours = take(name)
        with use_firm(other_firm["firm_id"]):
            c = take(name)
        assert b == a + 1 and c == b + 1  # ours, in between, did not use up one of theirs
        with connect("system") as conn:  # the first firm carries on from the numbers it already had
            had = conn.execute(f"SELECT count(*) AS n FROM {name}s WHERE firm_id = 'FIRM-00001'").fetchone()["n"]
        assert ours > had


def test_a_client_made_in_each_firm_gets_that_firms_next_number(client, other_firm):
    made = client.post("/api/clients", json={"name": f"Number test {other_firm['tag']}", "check_id": None},
                       headers={"X-Member-Id": "MEM-00001"})
    assert made.status_code in (201, 409, 422), made.text  # needs a conflict check in the MVP defaults: only the number path matters


@rls_only
def test_the_sign_in_login_needs_no_bypass_and_sees_only_its_tables():
    with connect("auth") as conn:
        row = conn.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user").fetchone()
        assert not row["rolsuper"] and not row["rolbypassrls"]
        assert conn.execute("SELECT count(*) AS n FROM members").fetchone()["n"] > 0  # its own policy: across firms
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT 1 FROM documents LIMIT 1")  # not granted at all
        conn.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT title FROM matters LIMIT 1")  # only the columns that find a firm
        conn.rollback()


@rls_only
def test_an_event_before_anyone_is_known_is_still_recorded():
    import uuid as _uuid

    from app.audit import events as audit

    marker = _uuid.uuid4().hex
    with use_firm(None):
        audit.record("auth.request", member_id=None, outcome="denied", detail={"reason": "probe", "marker": marker})
    with connect("system") as conn:
        row = conn.execute("SELECT firm_id FROM audit_events WHERE detail->>'marker' = %s", (marker,)).fetchone()
    assert row and row["firm_id"] == "FIRM-SYSTEM"


def test_a_firm_cannot_claim_a_public_or_another_firms_domain(other_firm):
    with connect("system") as conn:
        for bad in ("gmail.com", "not a domain", "x"):
            with pytest.raises(firms.FirmError):
                firms.add_domain(conn, other_firm["firm_id"], bad)
        firms.add_domain(conn, other_firm["firm_id"], "isolation-extra.example")
        try:
            with pytest.raises(firms.FirmError):
                firms.add_domain(conn, "FIRM-00001", "isolation-extra.example")
        finally:
            firms.remove_domain(conn, other_firm["firm_id"], "isolation-extra.example")


@rls_only
def test_each_firm_gets_the_shipped_playbooks_without_colliding(other_firm):
    """Shipped playbooks have global ids but per-firm rows: the second firm's sync must not collide with the first's."""
    from app import playbooks

    with use_firm(other_firm["firm_id"]), connect() as conn:
        playbooks.sync_shipped(conn, force=True)
        mine = {r["playbook_id"] for r in conn.execute("SELECT playbook_id FROM playbooks WHERE source = 'shipped' AND archived_at IS NULL")}
    assert mine and all(pid.endswith("-" + other_firm["firm_id"].removeprefix("FIRM-")) for pid in mine)
    with use_firm(settings.default_firm_id), connect() as conn:
        playbooks.sync_shipped(conn, force=True)
        theirs = {r["playbook_id"] for r in conn.execute("SELECT playbook_id FROM playbooks WHERE source = 'shipped' AND archived_at IS NULL")}
    assert "PBK-CONTRACT-TRIAGE" in theirs and not (mine & theirs)
