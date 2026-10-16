#!/usr/bin/env python3
"""Make a new firm in this database, with its first administrator (plan 25 S2d). Operator use only.

    python scripts/create_firm.py --name "Northgate Legal LLP" --slug northgate \
        --admin-name "Priya Rao" --admin-email priya@northgate.example --domain northgate.example

    python scripts/create_firm.py --list
    python scripts/create_firm.py --suspend FIRM-00002      # nobody in it can sign in
    python scripts/create_firm.py --reactivate FIRM-00002
    python scripts/create_firm.py --firm FIRM-00002 --add-domain northgate.co.uk
    python scripts/create_firm.py --firm FIRM-00002 --remove-domain old-name.example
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

from app import firms  # noqa: E402
from app.db.connection import connect  # noqa: E402  (the owner login: firms span the database)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--name")
    ap.add_argument("--slug", help="short name used in addresses, e.g. northgate")
    ap.add_argument("--admin-name")
    ap.add_argument("--admin-email")
    ap.add_argument("--domain", action="append", default=[], help="an email domain the firm signs in from (repeatable)")
    ap.add_argument("--office")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--suspend")
    ap.add_argument("--reactivate")
    ap.add_argument("--firm", help="the firm to change (with --add-domain / --remove-domain)")
    ap.add_argument("--add-domain")
    ap.add_argument("--remove-domain")
    a = ap.parse_args()
    with connect("system") as conn:
        try:
            if a.list:
                for r in conn.execute("SELECT firm_id FROM firms WHERE status <> 'system' ORDER BY firm_id").fetchall():
                    print(json.dumps(firms.firm_summary(conn, r["firm_id"]), default=str))
                return
            if a.add_domain or a.remove_domain:
                if not a.firm:
                    sys.exit("name the firm with --firm")
                (firms.add_domain if a.add_domain else firms.remove_domain)(conn, a.firm, a.add_domain or a.remove_domain)
                print(json.dumps(firms.firm_summary(conn, a.firm), default=str))
                return
            if a.suspend or a.reactivate:
                firms.set_status(conn, a.suspend or a.reactivate, "suspended" if a.suspend else "active")
                print(json.dumps(firms.firm_summary(conn, a.suspend or a.reactivate), default=str))
                return
            made = firms.create_firm(conn, name=a.name or "", slug=a.slug or "", admin_name=a.admin_name or "",
                                     admin_email=a.admin_email or "", domains=a.domain, office=a.office)
        except firms.FirmError as exc:
            sys.exit(f"error: {exc}")
    print(json.dumps({"firm_id": made.firm_id, "admin_member_id": made.admin_member_id}))
    print("The administrator signs in through the firm's identity provider, or is given a password with "
          "scripts/set_password.py once passwords are switched on.", file=sys.stderr)


if __name__ == "__main__":
    main()
