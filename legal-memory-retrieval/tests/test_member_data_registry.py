"""Every column that names a person is classified for export and erasure (plan 38, R8.6). Mike's exports silently
missed newer tables; here a new table that refers to a person fails this test until someone decides what happens to it."""
from __future__ import annotations

from app.db.connection import connect
from app.privacy import registry

PERSON_LIKE = (r"(member|^created_by|^updated_by|owner|author|^actor|^requested_by|^decided_by|uploaded_by|_by$|^user_id$|"
               r"reviewer|assignee|sender|recipient)")


def _catalogue() -> set[tuple[str, str]]:
    with connect("system") as conn:
        fks = conn.execute("""
            SELECT kcu.table_name AS t, kcu.column_name AS c FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu ON kcu.constraint_name = tc.constraint_name AND kcu.table_schema = tc.table_schema
            JOIN information_schema.constraint_column_usage ccu ON ccu.constraint_name = tc.constraint_name AND ccu.table_schema = tc.table_schema
            WHERE tc.constraint_type = 'FOREIGN KEY' AND tc.table_schema = 'public' AND ccu.table_name = 'members' AND ccu.column_name = 'member_id'""").fetchall()
        named = conn.execute("""
            SELECT c.table_name AS t, c.column_name AS c FROM information_schema.columns c
            JOIN information_schema.tables tb ON tb.table_name = c.table_name AND tb.table_schema = c.table_schema AND tb.table_type = 'BASE TABLE'
            WHERE c.table_schema = 'public' AND c.column_name ~ %s""", (PERSON_LIKE,)).fetchall()
    found = {(r["t"], r["c"]) for r in fks} | {(r["t"], r["c"]) for r in named}
    found.discard(("members", "member_id"))
    return found


def test_every_column_that_names_a_person_is_classified():
    missing = sorted(_catalogue() - registry.covered())
    assert not missing, ("Decide what export and erasure do with these (app/privacy/registry.py): "
                         + ", ".join(f"{t}.{c}" for t, c in missing))


def test_the_registry_names_only_real_columns():
    with connect("system") as conn:
        cols = {(r["table_name"], r["column_name"]) for r in conn.execute(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'").fetchall()}
    stale = sorted(registry.covered() - cols)
    assert not stale, "Listed in the registry but not in the database: " + ", ".join(f"{t}.{c}" for t, c in stale)


def test_children_of_erased_rows_are_known():
    """A table pointing at a table whose rows are erased must be listed as a child (or the erasure would fail or orphan it)."""
    erased = {r.table for r in registry.entries() if r.erase == "delete"}
    with connect("system") as conn:
        refs = conn.execute("""
            SELECT DISTINCT kcu.table_name AS child, ccu.table_name AS parent FROM information_schema.referential_constraints rc
            JOIN information_schema.key_column_usage kcu ON kcu.constraint_name = rc.constraint_name
            JOIN information_schema.constraint_column_usage ccu ON ccu.constraint_name = rc.constraint_name
            WHERE ccu.table_name = ANY(%s) AND kcu.table_name <> ccu.table_name""", (sorted(erased),)).fetchall()
    unknown = sorted({(r["child"], r["parent"]) for r in refs
                      if r["child"] not in registry.CHILDREN and r["parent"] != "members"
                      and not any(e.table == r["child"] for e in registry.entries())})
    assert not unknown, "Rows that hang off erased rows: " + ", ".join(f"{c} → {p}" for c, p in unknown)


def test_erase_actions_are_known_and_secrets_are_never_exported():
    for r in registry.entries():
        assert r.erase in {"delete", "revoke", "keep"}, r
    secrets = {"member_credentials", "member_totp", "member_recovery_codes", "password_tokens", "auth_sessions",
               "auth_mfa_challenges", "auth_handoff_tickets", "agent_oauth_codes", "agent_oauth_grants", "agent_oauth_families"}
    assert not [r for r in registry.entries() if r.table in secrets and r.export]
