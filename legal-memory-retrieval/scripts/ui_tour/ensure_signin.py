#!/usr/bin/env python3
"""Put back the two firm settings the UI tour's test people sign in with (password + authenticator code).

The backend test suite deletes every firm-setting row with no recorded author when it finishes, and these two rows
(made by scripts/create_test_accounts.py) have none. Run this after any pytest run, before a UI tour:
    .venv/bin/python scripts/ui_tour/ensure_signin.py
It changes nothing else: not the people, their password, authenticators or recovery codes.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.config import settings  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.firm_context import use_firm  # noqa: E402

firm = sys.argv[1] if len(sys.argv) > 1 else settings.default_firm_id
with use_firm(firm), connect("system", fallback_firm=firm) as conn:
    for key in ("auth.password_enabled", "auth.require_mfa"):
        conn.execute("""INSERT INTO firm_settings (firm_id, key, value) VALUES (%s, %s, 'true'::jsonb)
                        ON CONFLICT (firm_id, key) DO UPDATE SET value = EXCLUDED.value""", (firm, key))
    conn.commit()
print(f"sign-in settings restored for {firm}")
