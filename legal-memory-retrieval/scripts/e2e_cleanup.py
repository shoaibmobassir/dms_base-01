#!/usr/bin/env python3
"""Remove what end-to-end tests created (records whose name starts with ``E2E-TMP``).

Run by Playwright's global teardown. Only touches rows carrying that prefix, so it is safe
to run against the demo database.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402

PREFIX = "E2E-TMP"
SAMPLES = ("E2E editor sample", "E2E privacy sample", "E2E review sample")
MATTER_TABLES = ("matter_links", "matter_events", "arguments", "matter_members", "matter_grants", "matter_screens",
                 "access_requests", "member_pins", "court_deadlines", "matter_profiles", "matter_access", "permissions")


def main() -> int:
    with connect() as conn:
        matters = [r["matter_id"] for r in conn.execute("SELECT matter_id FROM matters WHERE title LIKE %s", (PREFIX + "%",))]
        # Test files the specs uploaded into their own E2E-TMP matters (named e2e-…); other documents are left alone.
        from app.ingest.purge import purge_documents

        own_docs = [r["document_id"] for r in conn.execute(
            "SELECT document_id FROM documents WHERE matter_id = ANY(%s) AND lower(title) LIKE '%%e2e-%%'", (matters,))]
        if own_docs:
            with conn.transaction():
                purge_documents(conn, own_docs)
        # Test documents a spec put into a seeded matter (and archived): left there they pile up, run after run,
        # and change what that matter looks like to search. Gone for good, and the matter's profile is rebuilt.
        # The older specs keep one sample document each in a seeded matter and make it again when it is missing.
        # With all three in view that matter's profile reads differently enough to change what Ask resolves.
        strays = conn.execute("""SELECT document_id, matter_id FROM documents
                                 WHERE (title LIKE %s OR title = ANY(%s)) AND NOT (matter_id = ANY(%s))""",
                              (PREFIX + "%", list(SAMPLES), matters)).fetchall()
        touched = sorted({r["matter_id"] for r in strays if r["matter_id"]})
        if strays:
            with conn.transaction():
                purge_documents(conn, [r["document_id"] for r in strays])
        # Opposing-team walls the specs put up (plan 23): their screens go with them.
        if conn.execute("SELECT to_regclass('opposing_walls') IS NOT NULL AS ok").fetchone()["ok"]:
            conn.execute("DELETE FROM matter_screens WHERE via_wall IN (SELECT wall_id FROM opposing_walls WHERE name LIKE %s)", (PREFIX + "%",))
            conn.execute("DELETE FROM opposing_walls WHERE name LIKE %s", (PREFIX + "%",))
        if conn.execute("SELECT to_regclass('webhook_endpoints') IS NOT NULL AS ok").fetchone()["ok"]:
            conn.execute("DELETE FROM webhook_endpoints WHERE name LIKE %s", (PREFIX + "%",))
        if conn.execute("SELECT to_regclass('upload_sessions') IS NOT NULL AS ok").fetchone()["ok"]:
            conn.execute("DELETE FROM upload_sessions WHERE container_id = ANY(%s)", (matters,))
        for mid in matters:
            if conn.execute("SELECT 1 FROM documents WHERE matter_id = %s LIMIT 1", (mid,)).fetchone():
                continue  # never delete a matter that holds documents
            # Rows a source sync left pointing at the matter would block its removal.
            conn.execute("DELETE FROM source_file_permissions WHERE source_file_id IN (SELECT source_file_id FROM source_files WHERE matter_id = %s)", (mid,))
            conn.execute("DELETE FROM source_files WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM workspace_folders WHERE container_kind = 'matter' AND container_id = %s", (mid,))
            conn.execute("DELETE FROM upload_batches WHERE matter_id = %s", (mid,))
            for t in MATTER_TABLES:
                conn.execute(f"DELETE FROM {t} WHERE matter_id = %s", (mid,))
            conn.execute("DELETE FROM matter_links WHERE related_matter_id = %s", (mid,))
            conn.execute("DELETE FROM matters WHERE matter_id = %s", (mid,))
        clients = conn.execute(
            "DELETE FROM clients c WHERE c.name LIKE %s AND NOT EXISTS (SELECT 1 FROM matters m WHERE m.client_id = c.client_id) "
            "RETURNING client_id", (PREFIX + "%",)).fetchall()
        checks = conn.execute("DELETE FROM conflict_checks WHERE EXISTS (SELECT 1 FROM unnest(names) n WHERE n LIKE %s) RETURNING check_id",
                              (PREFIX + "%",)).fetchall()
        people = [r["member_id"] for r in conn.execute("SELECT member_id FROM members WHERE name LIKE %s", (PREFIX + "%",))]
        for pid in people:
            for t in ("matter_members", "member_roles", "team_members", "api_keys"):
                conn.execute(f"DELETE FROM {t} WHERE member_id = %s", (pid,))
            conn.execute("DELETE FROM members WHERE member_id = %s", (pid,))
        conn.commit()
        projects = [r["project_id"] for r in conn.execute("SELECT project_id FROM projects WHERE title LIKE %s", (PREFIX + "%",))]
        shas = [r["content_sha256"] for r in conn.execute(
            """SELECT DISTINCT f.content_sha256 FROM upload_batch_files f JOIN upload_batches b USING (batch_id)
               WHERE b.container_kind = 'project' AND b.container_id = ANY(%s)""", (projects,))]
    # Projects (plan 22): their own documents, links, folders, members; then stored files nothing uses any more.
    from datetime import timedelta

    from app.ingest.purge import purge_projects
    from app.storage.blobs import collect

    purge_projects(projects)
    # Firm templates and library documents the specs made (their titles start with the prefix).
    from app.ingest.purge import purge_documents

    with connect() as conn, conn.transaction():
        stray = [r["document_id"] for r in conn.execute(
            "SELECT document_id FROM documents WHERE home_kind IN ('firm', 'library') AND title LIKE %s", (PREFIX + "%",))]
        if stray:
            shas = [r["content_sha256"] for r in conn.execute(
                "SELECT DISTINCT content_sha256 FROM documents WHERE document_id = ANY(%s) AND content_sha256 IS NOT NULL", (stray,))]
            purge_documents(conn, stray)
            projects_shas = shas
        else:
            projects_shas = []
    if projects_shas:
        with connect() as conn:
            collect(conn, grace=timedelta(0), only=projects_shas)
    with connect() as conn:
        conn.execute("DELETE FROM workbench_state WHERE scope_key = ANY(%s)", ([f"project:{p}" for p in projects],))
        # Profile fields and pick-lists the specs defined ("E2E …"); their matters are gone by now.
        if conn.execute("SELECT to_regclass('profile_fields') IS NOT NULL AS ok").fetchone()["ok"]:
            conn.execute("DELETE FROM profile_fields WHERE NOT is_system AND label LIKE 'E2E %%'")
            conn.execute("DELETE FROM lookup_lists WHERE NOT is_system AND name LIKE 'E2E %%'")
        # Roles, saved searches and deleted-matter records the specs made (plan 21 S8b to S11).
        if conn.execute("SELECT to_regclass('saved_searches') IS NOT NULL AS ok").fetchone()["ok"]:
            conn.execute("DELETE FROM saved_searches WHERE name LIKE 'E2E %%'")
        if conn.execute("SELECT to_regclass('legal_holds') IS NOT NULL AS ok").fetchone()["ok"]:
            conn.execute("DELETE FROM legal_holds WHERE name LIKE 'E2E-TMP%%'")
        if conn.execute("SELECT to_regclass('mail_inbox') IS NOT NULL AS ok").fetchone()["ok"]:
            conn.execute("DELETE FROM mail_inbox WHERE subject LIKE 'E2E%%' OR subject LIKE 'e2e-%%'")
        if conn.execute("SELECT to_regclass('matter_tombstones') IS NOT NULL AS ok").fetchone()["ok"]:
            conn.execute("DELETE FROM matter_tombstones WHERE title LIKE 'E2E-TMP%%'")
        if conn.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'firm_roles' AND column_name = 'is_system'").fetchone():
            spare = [r["role_key"] for r in conn.execute("SELECT role_key FROM firm_roles WHERE NOT is_system AND name LIKE 'E2E %%'").fetchall()]
            if spare:
                conn.execute("DELETE FROM member_roles WHERE role_key = ANY(%s)", (spare,))
                conn.execute("DELETE FROM role_permissions WHERE role_key = ANY(%s)", (spare,))
                conn.execute("DELETE FROM firm_roles WHERE role_key = ANY(%s)", (spare,))
        conn.commit()
        if shas:
            collect(conn, grace=timedelta(0), only=shas)
    if touched:
        from app.documents.editing import wait_for_indexing
        from app.firm import refresh_matter_profile

        for mid in touched:
            refresh_matter_profile(mid)
        wait_for_indexing()
    print(f"e2e cleanup: {len(matters)} matters, {len(clients)} clients, {len(checks)} conflict checks, {len(people)} people, "
          f"{len(projects)} projects, {len(strays)} stray documents")
    return 0


def _firms() -> list[str]:
    """Every firm holding records. Row-level security hides other firms' rows, so each is cleaned in its own context;
    the default firm alone is the empty placeholder on a multi-firm database."""
    with connect("system") as conn:
        rows = conn.execute("SELECT firm_id FROM firms WHERE firm_id <> 'FIRM-SYSTEM' ORDER BY firm_id").fetchall()
    return [r["firm_id"] for r in rows] or [settings.default_firm_id]


if __name__ == "__main__":
    for firm_id in _firms():
        with use_firm(firm_id):
            print(f"{firm_id}: ", end="")
            main()
    sys.exit(0)
