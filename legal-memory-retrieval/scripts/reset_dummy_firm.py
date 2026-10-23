#!/usr/bin/env python3
"""Drop and recreate legal_memory_dummy and wipe its object store (plan 28).

Refuses any other database name. Does not touch legal_memory.

    python scripts/reset_dummy_firm.py
    python scripts/reset_dummy_firm.py --migrate   # also migrate + create_firm + provision
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

ALLOWED = "legal_memory_dummy"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--migrate", action="store_true", help="migrate, provision roles, create Harbour firm")
    ap.add_argument("--yes", action="store_true", help="skip confirmation")
    args = ap.parse_args()

    from app.config import settings
    db = urlparse(settings.database_url).path.lstrip("/")
    if db != ALLOWED:
        sys.exit(f"refusing: DATABASE_URL points at {db!r}, expected {ALLOWED}")

    if not args.yes:
        confirm = input(f"Type {ALLOWED} to drop and recreate: ").strip()
        if confirm != ALLOWED:
            sys.exit("aborted")

    # Terminate sessions and recreate
    admin_url = settings.database_url.rsplit("/", 1)[0] + "/postgres"
    import psycopg
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
            (ALLOWED,),
        )
        conn.execute(f'DROP DATABASE IF EXISTS "{ALLOWED}"')
        conn.execute(f'CREATE DATABASE "{ALLOWED}" OWNER legal')
    print(f"recreated {ALLOWED}")

    store = ROOT / "var" / "dummy-firm-object-store"
    if store.exists():
        shutil.rmtree(store)
        print(f"removed {store}")
    store.mkdir(parents=True, exist_ok=True)

    for p in (ROOT / "var" / "dummy-firm-ids.json", ROOT / "var" / "dummy-firm-accounts.txt"):
        if p.exists():
            p.unlink()
            print(f"removed {p}")

    if args.migrate:
        subprocess.check_call([sys.executable, str(ROOT / "scripts" / "migrate.py")], cwd=ROOT)
        subprocess.check_call([sys.executable, str(ROOT / "scripts" / "provision_roles.py"), "--dev"], cwd=ROOT)
        subprocess.check_call([
            sys.executable, str(ROOT / "scripts" / "create_firm.py"),
            "--name", "Harbour International Chambers", "--slug", "harbour",
            "--admin-name", "Clara Dufour", "--admin-email", "clara.dufour@harbourchambers.int",
            "--domain", "harbourchambers.int", "--office", "The Hague",
        ], cwd=ROOT)
        print("migrate + firm ready; set DEFAULT_FIRM_ID to the new harbour firm id in .env if it changed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
