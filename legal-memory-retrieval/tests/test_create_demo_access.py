"""Plan 36: scripts/create_demo_access.py makes working, limited, expiring investor logins and writes secrets only to a file."""
from __future__ import annotations

import os
import stat
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from app.db.connection import system_connect

ROOT = Path(__file__).resolve().parents[1]


def _firm_slug() -> str:
    with system_connect() as conn:
        row = conn.execute("SELECT slug FROM firms WHERE firm_id = 'FIRM-00001' AND status = 'active'").fetchone()
    if row is None:
        pytest.skip("needs the seeded firm")
    return row["slug"]


def test_investor_accounts_are_made_limited_expiring_and_their_secrets_stay_in_the_file(tmp_path):
    tag = uuid.uuid4().hex[:6]
    email = f"investor-{tag}@example.test"
    out = tmp_path / "access.md"
    run = subprocess.run([sys.executable, str(ROOT / "scripts" / "create_demo_access.py"), "--firm", _firm_slug(),
                          "--investor", f"Test Investor {tag} <{email}>", "--days", "30", "--ai-requests", "7", "--mcp-keys",
                          "--out", str(out)], capture_output=True, text=True, cwd=ROOT, env={**os.environ})
    try:
        assert run.returncode == 0, run.stderr[-800:]
        text = out.read_text()
        assert stat.S_IMODE(out.stat().st_mode) == 0o600
        password = next(line.split(": ", 1)[1] for line in text.splitlines() if line.startswith("- Password: "))
        key = next(line.split(": ", 1)[1] for line in text.splitlines() if line.startswith("- AI-client key"))
        assert password not in run.stdout and key not in run.stdout and "Nothing secret was printed" in run.stdout
        with system_connect() as conn:
            m = conn.execute("SELECT member_id, expires_at, active FROM members WHERE lower(email) = %s", (email,)).fetchone()
            lim = conn.execute("SELECT daily_ai_requests FROM member_limits WHERE member_id = %s", (m["member_id"],)).fetchone()
            k = conn.execute("SELECT scopes, expires_at FROM api_keys WHERE member_id = %s", (m["member_id"],)).fetchone()
        assert m["active"] and m["expires_at"] is not None and lim["daily_ai_requests"] == 7 and k["scopes"] == ["context"]
        from app.auth import local

        outcome = local.password_sign_in(email, password, firm_slug=_firm_slug())
        assert outcome.member_id == m["member_id"]                              # the password works (a code may follow)
        again = subprocess.run([sys.executable, str(ROOT / "scripts" / "create_demo_access.py"), "--firm", _firm_slug(),
                                "--investor", f"Test Investor {tag} <{email}>", "--out", str(tmp_path / "again.md")],
                               capture_output=True, text=True, cwd=ROOT, env={**os.environ})
        assert again.returncode == 0 and "unchanged" in (tmp_path / "again.md").read_text()   # re-running keeps the password
    finally:
        with system_connect() as conn:
            conn.execute("UPDATE members SET active = false WHERE lower(email) = %s", (email,))
            conn.execute("UPDATE api_keys SET revoked_at = now() WHERE member_id IN (SELECT member_id FROM members WHERE lower(email) = %s)", (email,))
            conn.commit()
