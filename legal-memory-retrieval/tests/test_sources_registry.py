"""Where documents come from, and the one row shape agents read (plan 32, phase 3)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from app.db.connection import connect
from app.sources import registry


def test_the_kinds_say_which_are_live_and_which_are_planned():
    kinds = {k.kind: k for k in registry.all_kinds()}
    assert {"upload", "corpus", "connector"} <= {k for k, v in kinds.items() if v.live}
    assert {"email", "imanage", "netdocuments"} <= {k for k, v in kinds.items() if not v.live}
    assert kinds["connector"].permission_model == registry.MIRRORED and kinds["upload"].permission_model == registry.OWN_ACL
    assert all({"kind", "label", "status", "permission_model", "systems"} <= set(k.describe()) for k in kinds.values())


def test_a_planned_kind_cannot_be_filed_under_yet():
    assert registry.require_live("upload").live
    with pytest.raises(registry.SourceNotAvailable, match="Email is not available yet"):
        registry.require_live("email")
    with pytest.raises(registry.SourceNotAvailable, match="Unknown source kind"):
        registry.require_live("fax")


def test_an_outside_system_maps_to_its_kind():
    assert registry.kind_for_system("google_drive") == registry.CONNECTOR
    assert registry.kind_for_system("imanage") == registry.IMANAGE
    assert registry.kind_for_system("netdocuments") == registry.NETDOCUMENTS
    assert registry.kind_for_system("some_new_system") == registry.CONNECTOR
    assert registry.kind_for_system(None) == registry.UPLOAD


def test_a_new_kind_is_one_registration(monkeypatch):
    monkeypatch.setattr(registry, "_KINDS", dict(registry._KINDS))
    registry.register(registry.SourceKind("email", "Email", registry.LIVE, registry.OWN_ACL))
    assert registry.require_live("email").label == "Email"


# ── the context_items view ───────────────────────────────────────────────────

@pytest.fixture
def items(seeded):
    """Documents of every authority, made straight in the table and removed afterwards."""
    tag = uuid.uuid4().hex[:8]
    with connect() as conn:
        matter = conn.execute("SELECT matter_id FROM matters ORDER BY matter_id LIMIT 1").fetchone()["matter_id"]
    ids = {k: f"DOC-T{tag}-{k}" for k in ("final", "draft", "parent", "child", "library", "trash", "synced", "odd")}

    def add(conn, key, *, status, home="matter", archived=False, parent=None, provider=None, kind="upload"):
        conn.execute(
            """INSERT INTO documents (document_id, matter_id, title, document_type, body, status, home_kind, home_id,
                                      archived_at, parent_document_id, provider, provider_file_id, source_kind, source_system, source_ref)
               VALUES (%s, %s, %s, 'Agreement', 'text', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (ids[key], matter if home == "matter" else None, f"{key} {tag}", status, home,
             f"lib-{tag}" if home == "library" else None, datetime.now(UTC) if archived else None,
             parent, provider, "ext-1" if provider else None, kind, provider, "ext-1" if provider else None))

    with connect() as conn:
        add(conn, "final", status="Final")
        add(conn, "draft", status="Draft")
        add(conn, "parent", status="Draft")
        add(conn, "child", status="Final", parent=ids["parent"])
        add(conn, "library", status="Final", home="library")
        add(conn, "trash", status="Final", archived=True)
        add(conn, "synced", status="Active", provider="google_drive", kind="connector")
        add(conn, "odd", status="Active")
        conn.commit()
    yield ids
    with connect() as conn:
        conn.execute("DELETE FROM documents WHERE document_id = ANY(%s)", (list(ids.values()),))
        conn.commit()


def test_authority_is_read_from_status_versions_and_family(items):
    with connect() as conn:
        rows = {r["item_id"]: r for r in conn.execute("SELECT * FROM context_items WHERE item_id = ANY(%s)", (list(items.values()),))}
    authority = {k: rows[v]["authority"] for k, v in items.items()}
    assert authority == {"final": "final", "draft": "draft", "parent": "superseded", "child": "final", "library": "reference",
                         "trash": "withdrawn", "synced": "unspecified", "odd": "unspecified"}


def test_the_source_travels_with_the_item(items):
    with connect() as conn:
        synced = conn.execute("SELECT * FROM context_items WHERE item_id = %s", (items["synced"],)).fetchone()
        plain = conn.execute("SELECT * FROM context_items WHERE item_id = %s", (items["final"],)).fetchone()
    assert (synced["source_kind"], synced["source_system"], synced["source_ref"]) == ("connector", "google_drive", "ext-1")
    assert (plain["source_kind"], plain["source_system"]) == ("upload", None)


def test_the_view_shows_only_this_firms_rows_and_none_without_a_firm(items):
    from app.config import settings

    if not settings.app_database_url:
        pytest.skip("needs APP_DATABASE_URL (row-level security)")
    from app.db.firm_context import use_firm

    with use_firm("FIRM-NOT-A-FIRM"), connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM context_items").fetchone()["n"] == 0
