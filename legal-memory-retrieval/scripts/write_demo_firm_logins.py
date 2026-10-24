#!/usr/bin/env python3
"""Build one local, private login sheet for the two seeded demo firms (plan 33 §5).

For each firm it picks real, staffed people — one per role a demo needs (administrator, partner, associate,
paralegal, risk & compliance, read-only) — verifies each one's password and authenticator against the database,
and writes ``var/demo-firm-logins.md`` (git-ignored, mode 0600). The seeds give every person a password and an
authenticator and record them in ``var/dummy-firm-accounts.txt`` and ``var/aster-rowe-accounts.txt``.
Nothing containing a password or an authenticator secret is printed.
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from app.auth.key_vault import get_key_vault  # noqa: E402
from app.auth.passwords import verify  # noqa: E402
from app.config import settings  # noqa: E402
from app.db.connection import connect  # noqa: E402

FIRMS = (("Harbour International Chambers", "FIRM-00002", "dummy-firm-accounts.txt"),
         ("Aster Rowe Legal LLP", "FIRM-00003", "aster-rowe-accounts.txt"))
# (what the person is for in a demo, the role that picks them); the best-staffed holder of that role wins.
PERSONAS = (("Administrator and partner — every screen, Admin included", "firm_admin"),
            ("Partner — leads matters", "partner"),
            ("Associate — drafts and files", "fee_earner"),
            ("Paralegal — bundles and filing", "paralegal"),
            ("Risk & compliance — conflicts, walls, holds", "risk_compliance"),
            ("Read-only — can look, cannot change", "read_only"))


def _accounts(filename: str) -> tuple[str, dict[str, str]]:
    """The shared password and each email's authenticator secret, from a seed's accounts file."""
    text = (ROOT / "var" / filename).read_text(encoding="utf-8")
    password = re.search(r"^Password \(all\): (.+)$", text, re.M).group(1).strip()
    secrets = {m.group(1).lower(): m.group(2).strip()
               for m in re.finditer(r"<([^>]+)>[^\n]*\n\s+secret: (\S+)", text)}
    return password, secrets


def _pick(conn, firm_id: str, role: str, taken: set[str]) -> dict | None:
    return conn.execute(
        """SELECT m.member_id, m.name, m.email, m.role AS title,
                  (SELECT count(*) FROM matter_members mm WHERE mm.member_id = m.member_id) AS matters,
                  (SELECT string_agg(r2.role_key, ', ' ORDER BY r2.role_key) FROM member_roles r2
                    WHERE r2.member_id = m.member_id) AS roles
             FROM members m JOIN member_roles r ON r.member_id = m.member_id AND r.role_key = %s
            WHERE m.firm_id = %s AND m.active AND m.name NOT ILIKE 'Test %%' AND m.name NOT ILIKE 'E2E%%'
              AND NOT (m.member_id = ANY(%s))
              AND (%s <> 'partner' OR NOT EXISTS (SELECT 1 FROM member_roles x WHERE x.member_id = m.member_id
                                                    AND x.role_key = 'firm_admin'))
            ORDER BY matters DESC, m.member_id LIMIT 1""",
        (role, firm_id, list(taken), role),
    ).fetchone()


def main() -> None:
    if settings.env == "production":
        raise SystemExit("Demo credentials cannot be exported in production")
    vault = get_key_vault()
    sections = []
    with connect("system") as conn:
        for firm_name, firm_id, filename in FIRMS:
            password, secrets = _accounts(filename)
            rows, taken = [], set()
            for purpose, role in PERSONAS:
                person = _pick(conn, firm_id, role, taken)
                if not person:
                    raise SystemExit(f"{firm_name}: nobody holds the {role} role")
                taken.add(person["member_id"])
                email = person["email"].lower()
                secret = secrets.get(email)
                check = conn.execute(
                    """SELECT c.password_hash, t.secret_enc, t.confirmed_at FROM member_credentials c
                         JOIN member_totp t ON t.member_id = c.member_id WHERE c.member_id = %s""",
                    (person["member_id"],)).fetchone()
                if not (secret and check and check["confirmed_at"] and verify(password, check["password_hash"])
                        and vault.decrypt_key(check["secret_enc"]) == secret):
                    raise SystemExit(f"{firm_name}: saved login details for {email} are stale; reseed that firm")
                rows.append((purpose, person, secret))
            sections.append((firm_name, password, rows))

    text = [
        "# Precentis demo firm logins",
        "",
        "Local/staging test accounts only. Do not send this file or commit it.",
        "Start the app with sign-in on: `scripts/run_demo.sh` (http://localhost:8000/ui/). Plain `uvicorn` uses the",
        "development setting AUTH_ENABLED=false, which shows a person picker instead of a sign-in page.",
        "Sign in with the email and password below, then the 6-digit code: `python scripts/demo_code.py \"Clara Dufour\"`",
        "(or paste the authenticator secret into any authenticator app). Each code works once; wait for the next.",
        "",
    ]
    for firm_name, password, rows in sections:
        text += [f"## {firm_name}", "", f"Password (every account below): {password}", ""]
        for purpose, p, secret in rows:
            text += [f"### {p['name']} — {purpose}", "", f"Email: {p['email']}", f"Authenticator secret: {secret}",
                     f"Title: {p['title'] or '—'}; roles: {p['roles']}; on {p['matters']} matter teams", ""]
    target = ROOT / "var" / "demo-firm-logins.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, pending = tempfile.mkstemp(prefix=".demo-firm-logins-", dir=target.parent, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            output.write("\n".join(text))
        os.chmod(pending, 0o600)
        os.replace(pending, target)
    finally:
        if os.path.exists(pending):
            os.unlink(pending)
    print(f"Verified {sum(len(r) for _, _, r in sections)} logins in {len(sections)} firms; wrote private file: {target}")


if __name__ == "__main__":
    main()
