#!/usr/bin/env python3
"""Make (or refresh) the accounts for testing every feature by hand. Development and staging only.

    python scripts/create_test_accounts.py                      # the default firm, passwords on, codes required
    python scripts/create_test_accounts.py --password "…"       # choose the shared password
    python scripts/create_test_accounts.py --new-authenticator  # replace the manager's authenticator secret

Three people in the firm, to compare what each may do:

  Test Manager    every person role: administrator, risk & compliance, records, knowledge, partner, fee earner.
                  Manages two open matters, sits in a practice team, holds a read-only personal key.
  Test Employee   fee earner, on one of those matters.
  Test Read-only  read-only, given read access to the other.

All three sign in with the same password and an authenticator code. Each gets an authenticator secret, set up
already, so no phone is needed: `python scripts/totp_code.py <secret>` prints the current code. The accounts and
their secrets are printed once and written to var/test-accounts.txt (gitignored). Running it again keeps the
authenticators (unless --new-authenticator) and resets the passwords and recovery codes.
"""
from __future__ import annotations

import argparse
import hashlib
import secrets
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from app.auth import keys, passwords, totp  # noqa: E402
from app.auth.key_vault import get_key_vault  # noqa: E402
from app.config import settings  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402

DEFAULT_DOMAIN = "harbourchambers.int"
MANAGER_ROLES = ("firm_admin", "risk_compliance", "records_manager", "knowledge_manager", "partner", "fee_earner")
PEOPLE = (
    # local part, name, job title, firm roles
    ("test.manager", "Test Manager", "Managing partner (test)", MANAGER_ROLES),
    ("test.employee", "Test Employee", "Associate (test)", ("fee_earner",)),
    ("test.readonly", "Test Read-only", "Trainee observer (test)", ("read_only",)),
)


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _person(conn, firm_id: str, email: str, name: str, title: str, roles: tuple[str, ...]) -> str:
    row = conn.execute("SELECT member_id FROM members WHERE firm_id = %s AND lower(email) = %s", (firm_id, email)).fetchone()
    if row:
        member_id = row["member_id"]
        conn.execute("UPDATE members SET name = %s, role = %s, active = true, deactivated_at = NULL WHERE member_id = %s",
                     (name, title, member_id))
    else:
        member_id = "MEM-%05d" % conn.execute("SELECT nextval('member_id_seq') AS n").fetchone()["n"]
        conn.execute("""INSERT INTO members (member_id, name, role, email, is_lawyer, practice_areas, office, firm_id)
                        VALUES (%s, %s, %s, %s, true, '{}', 'Test', %s)""", (member_id, name, title, email, firm_id))
    conn.execute("DELETE FROM member_roles WHERE member_id = %s", (member_id,))
    for role in roles:
        conn.execute("INSERT INTO member_roles (member_id, role_key, granted_by, firm_id) VALUES (%s, %s, 'test-accounts', %s)",
                     (member_id, role, firm_id))
    return member_id


def _authenticator(conn, firm_id: str, member_id: str, renew: bool) -> str:
    vault = get_key_vault()
    row = conn.execute("SELECT secret_enc, confirmed_at FROM member_totp WHERE member_id = %s", (member_id,)).fetchone()
    if row and row["confirmed_at"] and not renew:
        return vault.decrypt_key(row["secret_enc"])
    secret = totp.new_secret()
    conn.execute("""INSERT INTO member_totp (member_id, firm_id, secret_enc, confirmed_at, last_step) VALUES (%s, %s, %s, now(), 0)
                    ON CONFLICT (member_id) DO UPDATE SET secret_enc = EXCLUDED.secret_enc, confirmed_at = now(), last_step = 0""",
                 (member_id, firm_id, vault.encrypt_key(secret)))
    return secret


def _recovery_codes(conn, firm_id: str, member_id: str) -> list[str]:
    codes = ["-".join(secrets.token_hex(5) for _ in range(2)) for _ in range(10)]
    conn.execute("DELETE FROM member_recovery_codes WHERE member_id = %s", (member_id,))
    for c in codes:
        conn.execute("INSERT INTO member_recovery_codes (code_hash, member_id, firm_id) VALUES (%s, %s, %s)",
                     (_sha(c.replace("-", "")), member_id, firm_id))
    return codes


def _staff(conn, firm_id: str, matter_id: str, member_id: str, *, level: str, on_team: bool) -> None:
    if on_team:
        conn.execute("DELETE FROM matter_members WHERE matter_id = %s AND member_id = %s", (matter_id, member_id))
        conn.execute("INSERT INTO matter_members (matter_id, member_id, role_on_matter, started_at, firm_id) VALUES (%s, %s, 'Associate', current_date, %s)",
                     (matter_id, member_id, firm_id))
    conn.execute("""INSERT INTO matter_grants (grant_id, matter_id, principal_type, principal_id, level, reason, granted_by, firm_id)
                    VALUES (%s, %s, 'member', %s, %s, 'Test account', 'test-accounts', %s)
                    ON CONFLICT (matter_id, principal_type, principal_id) DO UPDATE SET level = EXCLUDED.level, expires_at = NULL""",
                 (f"GRT-{uuid.uuid4().hex[:10].upper()}", matter_id, member_id, level, firm_id))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--firm", default=settings.default_firm_id)
    ap.add_argument("--password", default=None, help="the shared password (default: a new random passphrase)")
    ap.add_argument("--new-authenticator", action="store_true")
    a = ap.parse_args()
    if settings.env == "production":
        sys.exit("refusing to run with ENV=production: these accounts hold every role")
    password = a.password or "-".join(secrets.choice(("harbour", "ledger", "brief", "clause", "seal", "docket", "chamber", "witness"))
                                      for _ in range(3)) + f"-{secrets.randbelow(9000) + 1000}"
    problems = passwords.problems(password, min_length=12)
    if problems:
        sys.exit("password: " + "; ".join(problems))

    out: list[dict] = []
    with use_firm(a.firm), connect("system", fallback_firm=a.firm) as conn:
        firm = conn.execute("SELECT firm_id, name FROM firms WHERE firm_id = %s AND status = 'active'", (a.firm,)).fetchone()
        if firm is None:
            sys.exit(f"no active firm {a.firm}")
        domain_row = conn.execute("SELECT domain FROM firm_domains WHERE firm_id = %s ORDER BY domain LIMIT 1", (a.firm,)).fetchone()
        domain = domain_row["domain"] if domain_row else DEFAULT_DOMAIN
        if not domain_row and not conn.execute("SELECT 1 FROM firm_domains WHERE domain = %s", (domain,)).fetchone():
            conn.execute("INSERT INTO firm_domains (domain, firm_id, verified_at) VALUES (%s, %s, now())", (domain, a.firm))
        for key, value in (("auth.password_enabled", "true"), ("auth.require_mfa", "true")):
            conn.execute("""INSERT INTO firm_settings (firm_id, key, value) VALUES (%s, %s, %s::jsonb)
                            ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value""", (a.firm, key, value))

        # Two open matters the manager can hold together. Skip a second matter that sits on the
        # other side of an opposing-team wall from the first (that would screen the manager from both).
        open_matters = conn.execute("""SELECT m.matter_id, m.matter_code, m.title, m.client_id FROM matters m
                                       WHERE m.firm_id = %s AND m.status = 'Open' ORDER BY m.matter_id""", (a.firm,)).fetchall()
        matters: list = []
        for m in open_matters:
            if len(matters) >= 2:
                break
            if not matters:
                matters.append(m)
                continue
            opposed = conn.execute(
                """SELECT 1
                     FROM opposing_wall_sides a
                     JOIN opposing_wall_sides b ON b.wall_id = a.wall_id AND b.side <> a.side
                     JOIN opposing_walls w ON w.wall_id = a.wall_id AND w.ended_at IS NULL
                    WHERE a.scope = 'client' AND b.scope = 'client'
                      AND a.scope_id = %s AND b.scope_id = %s""",
                (matters[0]["client_id"], m["client_id"]),
            ).fetchone()
            if opposed:
                continue
            matters.append(m)
        team = conn.execute("SELECT team_id, name FROM teams WHERE firm_id = %s AND kind = 'practice' ORDER BY team_id LIMIT 1", (a.firm,)).fetchone()
        hashed = passwords.hash_password(password)
        ids: dict[str, str] = {}
        for local, name, title, roles in PEOPLE:
            email = f"{local}@{domain}"
            member_id = _person(conn, a.firm, email, name, title, roles)
            ids[local] = member_id
            conn.execute("""INSERT INTO member_credentials (member_id, firm_id, password_hash) VALUES (%s, %s, %s)
                            ON CONFLICT (member_id) DO UPDATE SET password_hash = EXCLUDED.password_hash, failed_count = 0, locked_until = NULL""",
                         (member_id, a.firm, hashed))
            secret = _authenticator(conn, a.firm, member_id, a.new_authenticator)
            codes = _recovery_codes(conn, a.firm, member_id)
            out.append({"name": name, "email": email, "member_id": member_id, "roles": list(roles), "secret": secret,
                        "uri": totp.provisioning_uri(secret, account=email, issuer=f"Precentis ({firm['name']})"), "recovery_codes": codes})

        # Grants only — never matter_members or practice/office teams. Tour accounts sign in
        # and open matters via grant; they must not appear on real matter teams in People/Matter.
        for i, m in enumerate(matters):
            _staff(conn, a.firm, m["matter_id"], ids["test.manager"], level="manage", on_team=False)
        if matters:
            _staff(conn, a.firm, matters[0]["matter_id"], ids["test.employee"], level="edit", on_team=False)
        if len(matters) > 1:
            _staff(conn, a.firm, matters[1]["matter_id"], ids["test.readonly"], level="read", on_team=False)
        test_ids = [ids["test.manager"], ids["test.employee"], ids["test.readonly"]]
        conn.execute(
            "DELETE FROM matter_members WHERE firm_id = %s AND member_id = ANY(%s)",
            (a.firm, test_ids),
        )
        if team:
            conn.execute("""DELETE FROM team_members tm USING teams t
                            WHERE tm.team_id = t.team_id AND t.firm_id = %s
                              AND tm.member_id = ANY(%s) AND t.kind IN ('practice', 'office')""",
                         (a.firm, test_ids))
        conn.execute("UPDATE api_keys SET revoked_at = now(), revoked_by = 'test-accounts' WHERE member_id = %s AND label = 'Test manager key'"
                     " AND revoked_at IS NULL", (ids["test.manager"],))
        conn.commit()
        made = keys.issue(conn, ids["test.manager"], scope="read", days=30, label="Test manager key", actor="test-accounts")

    lines = [f"Precentis test accounts — firm {firm['name']} ({a.firm}), sign in at {settings.public_base_url.rstrip('/')}/ui/",
             f"Password (all three): {password}",
             "Authenticator code: python scripts/totp_code.py <secret>   (or add the otpauth address to an authenticator app)", ""]
    for p in out:
        lines += [f"{p['name']}  <{p['email']}>  {p['member_id']}  roles: {', '.join(p['roles'])}",
                  f"  authenticator secret: {p['secret']}", f"  otpauth: {p['uri']}",
                  f"  recovery codes: {' '.join(p['recovery_codes'])}", ""]
    lines += [f"Manager matters: {', '.join(m['matter_code'] or m['matter_id'] for m in matters) or 'none open'} (not on practice teams)",
              f"Manager's read-only key (30 days, X-Api-Key or Authorization: Bearer): {made['key']}"]
    text = "\n".join(lines) + "\n"
    target = ROOT / "var" / "test-accounts.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    target.chmod(0o600)
    print(text)
    print(f"(also written to {target})", file=sys.stderr)


if __name__ == "__main__":
    main()
