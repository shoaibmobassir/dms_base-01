#!/usr/bin/env python3
"""Print the current authenticator code for a secret (testing without a phone).

    python scripts/totp_code.py JBSWY3DPEHPK3PXP
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.auth import totp  # noqa: E402


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__.strip())
    secret = sys.argv[1].replace(" ", "").upper()
    left = totp.STEP_SECONDS - int(time.time()) % totp.STEP_SECONDS
    print(f"{totp.code_at(secret)}   (changes in {left} s)")


if __name__ == "__main__":
    main()
