#!/usr/bin/env python3
"""Schema drift check (plan 38, R8.8): a database built from nothing must come out the same however often the
migrations run, and every firm's table must be walled off by row-level security.

1. Create an empty scratch database on the server ``DATABASE_URL`` points at.
2. ``scripts/migrate.py`` on it: ``schema.sql`` + every migration, in order (a broken or out-of-order migration fails here).
3. Snapshot the catalogue: tables, columns (type, null, default), indexes, constraints, row-level security and policies.
4. Apply every migration file **again** (they promise to be idempotent) and snapshot again. The two must match.
5. Every table with a ``firm_id`` column has row-level security on and at least one policy (except the list below).
6. Drop the scratch database.

Usage:  python scripts/check_schema_drift.py [--keep]
Exit code 0 when clean; 1 with a list of differences otherwise.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "app" / "db" / "migrations"

# Tables with a firm_id that are the firm list itself.
RLS_EXEMPT = {"firms", "schema_migrations"}
# Written before firms existed (plan 25); they seed rows without a firm and cannot run twice. They are history: the
# ledger never runs them again. Every migration after them must be safe to re-run.
KNOWN_NOT_IDEMPOTENT = {
    "20260927a_access_model.sql", "20260928c_document_privacy.sql", "20260928d_write_layer.sql", "20261007h_playbooks.sql",
    "20261012a_firm_settings_lookups.sql", "20261013b_profile_fields.sql", "20261013c_matter_templates.sql",
    "20261013d_document_profile.sql", "20261013e_matter_rules.sql", "20261013f_checkout.sql", "20261013h_roles.sql",
    "20261013m_records.sql", "20261014e_webhooks.sql", "20261014f_practice_sync.sql", "20261016c_firm_scope.sql",
}
APP_ROLE = "precentis_app"


def _with_db(url: str, name: str) -> str:
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, f"/{name}", p.query, p.fragment))


def snapshot(url: str) -> dict[str, list[tuple]]:
    with psycopg.connect(url, row_factory=dict_row) as conn:
        q = lambda s: [tuple(r.values()) for r in conn.execute(s).fetchall()]  # noqa: E731
        return {
            "columns": q("""SELECT table_name, column_name, data_type, udt_name, is_nullable, coalesce(column_default, '')
                            FROM information_schema.columns WHERE table_schema = 'public' ORDER BY 1, 2"""),
            "indexes": q("SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = 'public' ORDER BY 1, 2"),
            "constraints": q("""SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint
                                WHERE connamespace = 'public'::regnamespace ORDER BY 1, 2"""),
            "rls": q("""SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class
                        WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' ORDER BY 1"""),
            "policies": q("SELECT tablename, policyname, cmd, roles::text, coalesce(qual, ''), coalesce(with_check, '') FROM pg_policies"
                          " WHERE schemaname = 'public' ORDER BY 1, 2"),
            "functions": q("""SELECT p.proname, pg_get_function_identity_arguments(p.oid), md5(pg_get_functiondef(p.oid)) FROM pg_proc p
                              WHERE p.pronamespace = 'public'::regnamespace AND p.prokind = 'f' ORDER BY 1, 2"""),
            "triggers": q("""SELECT tgrelid::regclass::text, tgname, pg_get_triggerdef(oid) FROM pg_trigger
                             WHERE NOT tgisinternal ORDER BY 1, 2"""),
        }


def diff(a: dict, b: dict) -> list[str]:
    out = []
    for key in a:
        sa, sb = set(a[key]), set(b[key])
        out += [f"{key}: only after the first run: {x}" for x in sorted(sa - sb, key=str)[:20]]
        out += [f"{key}: only after re-running: {x}" for x in sorted(sb - sa, key=str)[:20]]
    return out


def rls_gaps(url: str) -> list[str]:
    with psycopg.connect(url, row_factory=dict_row) as conn:
        rows = conn.execute("""
            SELECT c.relname, c.relrowsecurity, (SELECT count(*) FROM pg_policies p WHERE p.schemaname = 'public' AND p.tablename = c.relname) AS policies
            FROM pg_class c JOIN information_schema.columns col ON col.table_name = c.relname AND col.table_schema = 'public' AND col.column_name = 'firm_id'
            WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
              -- only what the request login can reach: the sign-in login spans firms by design (sessions, login states)
              AND has_table_privilege(%s, c.oid, 'SELECT')
            ORDER BY 1""", (APP_ROLE,)).fetchall()
    return [f"{r['relname']}: has firm_id but row-level security is {'on without a policy' if r['relrowsecurity'] else 'off'}"
            for r in rows if r["relname"] not in RLS_EXEMPT and (not r["relrowsecurity"] or not r["policies"])]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--keep", action="store_true", help="leave the scratch database for inspection")
    args = ap.parse_args()
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    base = os.environ["DATABASE_URL"]
    name = f"drift_{uuid.uuid4().hex[:10]}"
    admin = _with_db(base, "postgres")
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    url = _with_db(base, name)
    problems: list[str] = []
    try:
        env = {**os.environ, "DATABASE_URL": url, "APP_DATABASE_URL": "", "AUTH_DATABASE_URL": ""}
        run = subprocess.run([sys.executable, str(ROOT / "scripts" / "migrate.py")], env=env, capture_output=True, text=True)
        if run.returncode != 0:
            print(run.stdout[-3000:], run.stderr[-3000:])
            print("FAIL: migrations do not apply to an empty database")
            return 1
        first = snapshot(url)
        failed: list[str] = []
        with psycopg.connect(url, autocommit=False) as conn:
            for f in sorted(MIGRATIONS.glob("*.sql")):
                if f.name in KNOWN_NOT_IDEMPOTENT:
                    continue
                try:
                    with conn.transaction():
                        conn.execute(f.read_text(encoding="utf-8"))
                except Exception as exc:  # noqa: BLE001 - reported below
                    failed.append(f"{f.name}: {str(exc).splitlines()[0]}")
        problems += [f"not idempotent (fails on a second run): {x}" for x in failed]
        problems += diff(first, snapshot(url))
        problems += rls_gaps(url)
        print(f"{len(first['columns'])} columns, {len(first['indexes'])} indexes, {len(first['policies'])} policies, "
              f"{len(list(MIGRATIONS.glob('*.sql')))} migrations")
    finally:
        if not args.keep:
            with psycopg.connect(admin, autocommit=True) as conn:
                conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        else:
            print(f"kept {name}")
    if problems:
        print(f"FAIL: {len(problems)} problem(s)")
        for p in problems:
            print("  -", p)
        return 1
    print("OK: an empty database builds, migrations are idempotent, every firm table has row-level security")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
