#!/usr/bin/env python3
"""Print the current six-digit sign-in code for a demo person, from var/demo-firm-logins.md.

    python scripts/demo_code.py "Clara Dufour"      # by name (or part of it)
    python scripts/demo_code.py anya.shah@asterrowe.example
    python scripts/demo_code.py                      # the codes for everyone in the file

A code lasts thirty seconds; the sign-in refuses a code it has already accepted, so wait for the next one if you
have just used it. Development and staging only.
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.auth import totp  # noqa: E402


def people() -> list[tuple[str, str, str, str]]:
    """(firm, name, email, authenticator secret) for everyone in the logins file."""
    path = ROOT / "var" / "demo-firm-logins.md"
    if not path.is_file():
        raise SystemExit("No var/demo-firm-logins.md: run python scripts/write_demo_firm_logins.py")
    out = []
    for firm in path.read_text(encoding="utf-8").split("\n## ")[1:]:
        firm_name = firm.splitlines()[0]
        for block in firm.split("\n### ")[1:]:
            name = block.splitlines()[0].split(" — ")[0]
            email = re.search(r"^Email: (.+)$", block, re.M).group(1).strip()
            secret = re.search(r"^Authenticator secret: (.+)$", block, re.M).group(1).strip()
            out.append((firm_name, name, email, secret))
    return out


def main() -> None:
    wanted = " ".join(sys.argv[1:]).strip().lower()
    rows = [r for r in people() if not wanted or wanted in r[1].lower() or wanted in r[2].lower()]
    if not rows:
        raise SystemExit(f"Nobody in var/demo-firm-logins.md matches {wanted!r}")
    left = 30 - int(time.time()) % 30
    for firm, name, email, secret in rows:
        print(f"{totp.code_at(secret)}   {name} <{email}> — {firm}")
    print(f"(valid for about {left} more seconds)")


if __name__ == "__main__":
    main()
