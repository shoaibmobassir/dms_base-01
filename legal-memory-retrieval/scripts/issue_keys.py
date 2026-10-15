#!/usr/bin/env python3
"""Issue API keys (plan 25, A5). Each key is printed once and stored only as a hash.

    python scripts/issue_keys.py --member MEM-00011 --scope full --label "Practice-system sync" --days 365
    python scripts/issue_keys.py --member MEM-00001 --scope mcp --label "Claude on Helena's laptop" --days 30
    python scripts/issue_keys.py --all --scope full --days 7        # development: one key per active member

Scopes: full (everything the person may do), read (reads and MCP), mcp (only /api/mcp), addin (only /api/addin/).
A key without --days never expires; prefer an end date.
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
from app.db.connection import connect  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    who = ap.add_mutually_exclusive_group(required=True)
    who.add_argument("--member", help="member id, e.g. MEM-00011")
    who.add_argument("--all", action="store_true", help="every active member (development)")
    ap.add_argument("--scope", choices=keys.SCOPES, default="full")
    ap.add_argument("--days", type=int, default=None, help="days until the key stops working")
    ap.add_argument("--label", default="", help="what the key is for")
    args = ap.parse_args()

    with connect() as conn:
        if args.all:
            members = [r["member_id"] for r in conn.execute("SELECT member_id FROM members WHERE active ORDER BY member_id").fetchall()]
        else:
            if not conn.execute("SELECT 1 FROM members WHERE member_id = %s", (args.member,)).fetchone():
                sys.exit(f"No member {args.member}")
            members = [args.member]
        print(f"{'MEMBER_ID':<15}  {'KEY_ID':<17}  {'SCOPE':<6}  {'EXPIRES':<26}  API_KEY")
        for mid in members:
            k = keys.issue(conn, mid, scope=args.scope, days=args.days, label=args.label or "issued from the script")
            print(f"{mid:<15}  {k['key_id']:<17}  {k['scope']:<6}  {k['expires_at'] or 'never':<26}  {k['key']}")


if __name__ == "__main__":
    main()
