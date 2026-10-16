#!/usr/bin/env python3
"""Give the request and sign-in logins a password, so the API can run under row-level security (plan 25 S2).

The migration 20261016d_rls.sql creates the roles ``precentis_app`` and ``precentis_auth`` without a login.
This script, run as the database owner, turns them into logins and prints the two URLs to put in the API's
environment as APP_DATABASE_URL and AUTH_DATABASE_URL.

Usage:
    python scripts/provision_roles.py                       # passwords from APP_DB_PASSWORD / AUTH_DB_PASSWORD
    python scripts/provision_roles.py --dev                 # fixed development passwords (never in production)
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from psycopg import sql  # noqa: E402

from app.config import settings  # noqa: E402
from app.db.connection import system_connect as connect  # noqa: E402

ROLES = {"precentis_app": "APP_DB_PASSWORD", "precentis_auth": "AUTH_DB_PASSWORD"}


def _url_as(role: str, password: str) -> str:
    parts = urlsplit(settings.database_url)
    host = parts.hostname or "localhost"
    netloc = f"{role}:{quote(password, safe='')}@{host}" + (f":{parts.port}" if parts.port else "")
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dev", action="store_true", help="use the role name as its password (local development only)")
    args = ap.parse_args()
    if args.dev and settings.env == "production":
        sys.exit("--dev passwords are refused when ENV=production")
    with connect() as conn:
        for role, env in ROLES.items():
            if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone():
                sys.exit(f"role {role} does not exist: run scripts/migrate.py first")
            password = role if args.dev else (os.environ.get(env) or secrets.token_urlsafe(24))
            conn.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role), sql.Literal(password)))
            name = "APP_DATABASE_URL" if role == "precentis_app" else "AUTH_DATABASE_URL"
            print(f"{name}={_url_as(role, password)}")
        conn.commit()


if __name__ == "__main__":
    main()
