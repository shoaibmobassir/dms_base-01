#!/usr/bin/env python3
"""Create sign-in accounts for a demo firm: the owner's admin login and one limited, expiring account per investor (plan 36).

    python scripts/create_demo_access.py --firm <slug> --admin "Name <email>" \
        --investor "Ada Lovelace <ada@example.com>" --investor "..." --days 30 --mcp-keys --out var/demo-access.md

Each account gets a generated password (Precentis password sign-in; the authenticator app is set up at first sign-in when
the firm requires it), daily limits (AI requests, uploads, requests from AI tools, model tokens) and, for investors, an
end date. ``--mcp-keys`` also makes each investor a personal key for an AI client (Claude, an MCP client, an agent),
limited by the same daily caps. ``--supabase`` also creates each person in Supabase Auth (needs SUPABASE_URL and
SUPABASE_SECRET_KEY, as environment variables or files in SECRETS_DIR), so they can sign in through it once the firm's
identity provider points there.

Everything secret goes only into ``--out`` (written owner-only, 0600); the terminal shows a summary without secrets.
Running it again for an existing person keeps their password unless ``--reset`` is given.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PERSON = re.compile(r"^\s*(?P<name>[^<]+?)\s*<(?P<email>[^>]+)>\s*$")
WORDS = ("amber", "harbour", "ledger", "meadow", "copper", "lantern", "quarry", "willow", "summit", "orchard", "beacon", "atlas")


def parse_person(text: str) -> tuple[str, str]:
    m = PERSON.match(text or "")
    if not m or "@" not in m["email"]:
        raise SystemExit(f'Write a person as "Full Name <email@example.com>", not {text!r}')
    return " ".join(m["name"].split()), m["email"].strip().lower()


def new_password() -> str:
    """Three words and a number joined by hyphens, about 70 bits: long, typeable, not on any common list."""
    return "-".join(secrets.choice(WORDS) + str(secrets.randbelow(90) + 10) for _ in range(3)) + "-" + secrets.token_hex(2)


def _secret(name: str) -> str:
    value = os.environ.get(name.upper(), "")
    folder = os.environ.get("SECRETS_DIR")
    if not value and folder and (Path(folder) / name.lower()).is_file():
        value = (Path(folder) / name.lower()).read_text().strip()
    return value


def supabase_user(email: str, password: str, name: str) -> str:
    """Create (or find) the person in Supabase Auth with a confirmed email. Returns 'created', 'exists' or an error."""
    url, key = _secret("supabase_url").rstrip("/"), _secret("supabase_secret_key")
    if not url or not key:
        return "skipped (no SUPABASE_URL / SUPABASE_SECRET_KEY)"
    body = json.dumps({"email": email, "password": password, "email_confirm": True, "user_metadata": {"name": name}}).encode()
    req = urllib.request.Request(f"{url}/auth/v1/admin/users", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {key}", "apikey": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20):
            return "created"
    except urllib.error.HTTPError as exc:
        text = exc.read().decode(errors="replace")
        return "exists" if exc.code in (409, 422) and ("already" in text or "registered" in text) else f"error {exc.code}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--firm", required=True, help="the demo firm's short name (slug)")
    ap.add_argument("--admin", help='the owner\'s admin login, "Name <email>"')
    ap.add_argument("--investor", action="append", default=[], help='an investor, "Name <email>" (repeat)')
    ap.add_argument("--investor-role", default="partner", help="firm role for investors (default partner: reads the demo matters)")
    ap.add_argument("--days", type=int, default=30, help="investor access lasts this many days")
    ap.add_argument("--ai-requests", type=int, default=60)
    ap.add_argument("--uploads", type=int, default=25)
    ap.add_argument("--agent-calls", type=int, default=600)
    ap.add_argument("--ai-tokens", type=int, default=400_000)
    ap.add_argument("--mcp-keys", action="store_true", help="also make each investor a personal AI-client key")
    ap.add_argument("--supabase", action="store_true", help="also create each person in Supabase Auth")
    ap.add_argument("--reset", action="store_true", help="give existing people a new password")
    ap.add_argument("--out", default=str(ROOT / "var" / f"demo-access-{datetime.now(UTC):%Y%m%d-%H%M}.md"))
    a = ap.parse_args()

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    from app.auth import keys, passwords
    from app.db.connection import connect
    from app.db.firm_context import use_firm

    people = ([("admin", *parse_person(a.admin))] if a.admin else []) + [("investor", *parse_person(p)) for p in a.investor]
    if not people:
        raise SystemExit("Name an --admin and/or at least one --investor")
    with connect("system") as conn:
        firm = conn.execute("SELECT firm_id, name FROM firms WHERE slug = %s AND status = 'active'", (a.firm,)).fetchone()
    if firm is None:
        raise SystemExit(f"No active firm with short name {a.firm!r} (scripts/create_firm.py --list)")
    firm_id = firm["firm_id"]
    ends = datetime.now(UTC) + timedelta(days=a.days)
    lines = [f"# Precentis access — {firm['name']}", "", f"Created {datetime.now(UTC):%Y-%m-%d %H:%M} UTC. Keep this file private.", ""]
    summary = []
    with use_firm(firm_id), connect("system", fallback_firm=firm_id) as conn:
        conn.execute("""INSERT INTO firm_settings (firm_id, key, value) VALUES (%s, 'auth.password_enabled', 'true'::jsonb)
                        ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value""", (firm_id,))
        for kind, name, email in people:
            row = conn.execute("SELECT member_id FROM members WHERE firm_id = %s AND lower(email) = %s", (firm_id, email)).fetchone()
            created = row is None
            if created:
                n = conn.execute("SELECT nextval('member_id_seq') AS n").fetchone()["n"]
                member_id = f"MEM-{n:05d}"
                conn.execute("""INSERT INTO members (member_id, firm_id, name, role, email, is_lawyer, practice_areas, specializations)
                                VALUES (%s, %s, %s, %s, %s, true, '{}', '{}')""",
                             (member_id, firm_id, name, "Administrator" if kind == "admin" else "Investor (demo)", email))
                role = "firm_admin" if kind == "admin" else a.investor_role
                conn.execute("INSERT INTO member_roles (member_id, firm_id, role_key, granted_by) VALUES (%s, %s, %s, 'demo-access')",
                             (member_id, firm_id, role))
            else:
                member_id = row["member_id"]
            password = None
            has = conn.execute("SELECT 1 FROM member_credentials WHERE member_id = %s", (member_id,)).fetchone()
            if created or a.reset or not has:
                password = new_password()
                assert not passwords.problems(password, min_length=12, email=email, name=name)
                conn.execute("""INSERT INTO member_credentials (member_id, firm_id, password_hash) VALUES (%s, %s, %s)
                                ON CONFLICT (member_id) DO UPDATE SET password_hash = EXCLUDED.password_hash, failed_count = 0, locked_until = NULL""",
                             (member_id, firm_id, passwords.hash_password(password)))
            if kind == "investor":
                conn.execute("UPDATE members SET expires_at = %s WHERE member_id = %s", (ends, member_id))
                conn.execute("""INSERT INTO member_limits (member_id, firm_id, daily_ai_requests, daily_uploads, daily_agent_calls, daily_ai_tokens, note,
                                                           updated_at)
                                VALUES (%s, %s, %s, %s, %s, %s, 'investor demo', now())
                                ON CONFLICT (member_id) DO UPDATE SET daily_ai_requests = EXCLUDED.daily_ai_requests, daily_uploads = EXCLUDED.daily_uploads,
                                    daily_agent_calls = EXCLUDED.daily_agent_calls, daily_ai_tokens = EXCLUDED.daily_ai_tokens, updated_at = now()""",
                             (member_id, firm_id, a.ai_requests, a.uploads, a.agent_calls, a.ai_tokens))
            key = None
            if kind == "investor" and a.mcp_keys:
                made = keys._insert(conn, member_id=member_id, label="AI client (investor demo)", kind="person", scopes=["context"],
                                    expires_at=ends, created_by=member_id)
                key = made["secret"]
            conn.commit()
            sb = supabase_user(email, password, name) if (a.supabase and password) else None
            lines += [f"## {name} ({'admin' if kind == 'admin' else 'investor'})", f"- Email: {email}", f"- Member: {member_id}"]
            lines.append(f"- Password: {password}" if password else "- Password: unchanged (use --reset for a new one)")
            if kind == "investor":
                lines += [f"- Access ends: {ends:%Y-%m-%d} (UTC)",
                          f"- Daily limits: {a.ai_requests} AI requests, {a.uploads} uploads, {a.agent_calls} AI-tool requests, {a.ai_tokens:,} model tokens"]
            if key:
                lines += [f"- AI-client key (MCP / context API, until {ends:%Y-%m-%d}): {key}"]
            if sb:
                lines.append(f"- Supabase Auth: {sb}")
            lines.append("")
            summary.append(f"{kind:8} {email:40} {'new' if created else 'existing'}{' +password' if password else ''}{' +key' if key else ''}"
                           f"{f' supabase:{sb}' if sb else ''}")
    lines += ["First sign-in: open the site, sign in with email and password; if the firm requires it, scan the code shown with an",
              "authenticator app. AI tools: Settings → Connect an AI tool shows the server address (…/api/mcp)."]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(out, 0o600)
    print("\n".join(summary))
    print(f"\nCredentials written to {out} (owner-only). Nothing secret was printed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
