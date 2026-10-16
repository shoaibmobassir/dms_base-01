#!/usr/bin/env python3
"""Prepare people for the browser sign-in tests (frontend/e2e/signin.spec.ts). Test and development databases only.

Switches passwords on for the default firm, requires an authenticator code, and gives each named person a known
password with no authenticator yet. Prints the people as JSON.

    python scripts/e2e_signin_setup.py MEM-00011 MEM-00001 --password "a long walk to the harbour at dawn"
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from app.auth import passwords  # noqa: E402
from app.config import settings  # noqa: E402
from app.db.connection import system_connect as connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("members", nargs="+")
    ap.add_argument("--password", required=True)
    ap.add_argument("--firm", default=settings.default_firm_id)
    a = ap.parse_args()
    if settings.env == "production":
        sys.exit("refusing to run with ENV=production")
    out = []
    with use_firm(a.firm), connect() as conn:
        for key, value in (("auth.password_enabled", "true"), ("auth.require_mfa", "true")):
            conn.execute("""INSERT INTO firm_settings (firm_id, key, value) VALUES (%s, %s, %s::jsonb)
                            ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value""", (a.firm, key, value))
        for mid in a.members:
            person = conn.execute("SELECT member_id, name, email FROM members WHERE member_id = %s AND firm_id = %s", (mid, a.firm)).fetchone()
            if person is None or not person["email"]:
                sys.exit(f"{mid}: no such person with an email in {a.firm}")
            for table in ("member_totp", "member_recovery_codes", "auth_mfa_challenges"):
                conn.execute(f"DELETE FROM {table} WHERE member_id = %s", (mid,))
            conn.execute("""INSERT INTO member_credentials (member_id, firm_id, password_hash) VALUES (%s, %s, %s)
                            ON CONFLICT (member_id) DO UPDATE SET password_hash = EXCLUDED.password_hash, failed_count = 0, locked_until = NULL""",
                         (mid, a.firm, passwords.hash_password(a.password)))
            out.append({"member_id": mid, "name": person["name"], "email": person["email"].lower()})
        conn.commit()
    print(json.dumps(out))


if __name__ == "__main__":
    main()
