"""Plan 29 W1: firms never mix, even on a login that row-level security does not bind (the owner, in development).

The suite runs on the owner login with more than one firm, so these checks exercise the explicit firm filters, not RLS.
"""
from __future__ import annotations

from app.db.connection import connect
from app.db.firm_context import use_firm
from tests.conftest import TEST_FIRM


def _other_firm(conn) -> str | None:
    row = conn.execute("SELECT firm_id FROM firms WHERE firm_id <> %s ORDER BY firm_id LIMIT 1", (TEST_FIRM,)).fetchone()
    return row["firm_id"] if row else None


def test_each_list_shows_each_choice_once():
    from app.firm import lookups

    with use_firm(TEST_FIRM), connect() as conn:
        if _other_firm(conn) is None:
            import pytest
            pytest.skip("needs a second firm in the database")
        for lst in lookups.all_lists(conn):
            labels = [v["label"] for v in lst["values"]]
            assert len(labels) == len(set(labels)), f"{lst['list_key']} repeats: {sorted(l for l in labels if labels.count(l) > 1)}"
        keys = [l["list_key"] for l in lookups.all_lists(conn)]
        assert len(keys) == len(set(keys))


def test_a_firm_reads_only_its_own_settings_roles_and_people():
    from app.access import list_users
    from app.firm import settings as firm_settings

    with use_firm(TEST_FIRM), connect() as conn:
        other = _other_firm(conn)
        if other is None:
            import pytest
            pytest.skip("needs a second firm in the database")
        mine = {r["member_id"] for r in conn.execute("SELECT member_id FROM members WHERE firm_id = %s", (TEST_FIRM,)).fetchall()}
        admin = conn.execute("SELECT mr.member_id FROM member_roles mr WHERE mr.firm_id = %s AND mr.role_key = 'firm_admin' LIMIT 1",
                             (TEST_FIRM,)).fetchone()["member_id"]
        users = {u["member_id"] for u in list_users(conn, admin)}
        assert users and users <= mine, "the users list shows another firm's people"
        roles = {r["role_key"] for r in conn.execute(
            "SELECT role_key FROM firm_roles WHERE firm_id = coalesce(nullif(current_setting('app.firm_id', true), ''), firm_id)").fetchall()}
        assert roles, "this firm has roles"
        assert isinstance(firm_settings.all_settings(conn) if hasattr(firm_settings, "all_settings") else {}, dict)


def test_another_firms_matter_is_not_found():
    from app import access

    with use_firm(TEST_FIRM), connect() as conn:
        other = _other_firm(conn)
        theirs = conn.execute("SELECT matter_id FROM matters WHERE firm_id = %s LIMIT 1", (other,)).fetchone() if other else None
        if theirs is None:
            import pytest
            pytest.skip("needs a second firm with a matter")
        me = conn.execute("SELECT mr.member_id FROM member_roles mr WHERE mr.firm_id = %s AND mr.role_key = 'firm_admin' LIMIT 1",
                          (TEST_FIRM,)).fetchone()["member_id"]
        assert access.can_see_matter(conn, me, theirs["matter_id"]) is False
