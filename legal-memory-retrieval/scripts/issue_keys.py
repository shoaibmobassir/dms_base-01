#!/usr/bin/env python3
"""Issue personal API keys from the command line (development and first set-up).

Keys are made for people already in the database, in one firm, with a label, scopes and an expiry, exactly as
the Keys screen makes them; each secret is printed once. Within the app, people make their own keys (Profile ->
Keys) and administrators make service accounts (Admin -> Keys).

Usage:
    python scripts/issue_keys.py --member MEM-00001 --label "Local scripts"
    python scripts/issue_keys.py --all --label "Demo" --days 7             # everyone active in the firm
    python scripts/issue_keys.py --member MEM-00003 --scopes read --firm FIRM-00002
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from app.auth import keys  # noqa: E402
from app.config import settings  # noqa: E402
from app.db.connection import system_connect as connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    who = ap.add_mutually_exclusive_group(required=True)
    who.add_argument("--member", action="append", help="member id (repeatable)")
    who.add_argument("--all", action="store_true", help="every active person (not service accounts) in the firm")
    ap.add_argument("--firm", default=settings.default_firm_id)
    ap.add_argument("--label", default="Issued from the command line")
    ap.add_argument("--scopes", "--scope", default="full", help="comma-separated: " + ",".join(keys.PERSON_SCOPES))
    ap.add_argument("--days", type=int, default=90, help=f"days the key lasts (1-{keys.MAX_DAYS})")
    a = ap.parse_args()
    scopes = [s.strip() for s in a.scopes.split(",") if s.strip()]

    with use_firm(a.firm), connect() as conn:
        if a.all:
            people = conn.execute("SELECT member_id, name FROM members WHERE firm_id = %s AND active AND NOT is_service ORDER BY member_id",
                                  (a.firm,)).fetchall()
        else:
            people = conn.execute("SELECT member_id, name FROM members WHERE firm_id = %s AND member_id = ANY(%s) ORDER BY member_id",
                                  (a.firm, a.member)).fetchall()
            missing = sorted(set(a.member) - {p["member_id"] for p in people})
            if missing:
                sys.exit(f"not in {a.firm}: {', '.join(missing)}")
        print(f"{'MEMBER_ID':<12}  {'NAME':<30}  {'KEY_ID':<18}  SECRET (shown once)")
        for p in people:
            try:
                made = keys.issue_own(conn, p["member_id"], label=a.label, scopes=scopes, expires_in_days=a.days)
            except keys.KeyError_ as exc:
                sys.exit(f"{p['member_id']}: {exc.detail}")
            print(f"{p['member_id']:<12}  {p['name'][:30]:<30}  {made['key_id']:<18}  {made['secret']}")


if __name__ == "__main__":
    main()
