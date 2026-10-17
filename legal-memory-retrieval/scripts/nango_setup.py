#!/usr/bin/env python
"""Set up the firm's OAuth apps in Nango without opening its dashboard (plan 26).

    python scripts/nango_setup.py list                 # every system, and whether this Nango has it
    python scripts/nango_setup.py add gmail            # reads CONNECTOR_GMAIL_CLIENT_ID and CONNECTOR_GMAIL_CLIENT_SECRET
    python scripts/nango_setup.py add box
    python scripts/nango_setup.py add outlook          # reuses OIDC_CLIENT_ID / OIDC_CLIENT_SECRET when CONNECTOR_OUTLOOK_* are not set
    python scripts/nango_setup.py remove box

The client id and secret come from the environment (or ``.env``), never from the command line, and are never printed.
Each system's own console is where the app is registered; ``list`` prints the redirect address to give it, and the
permissions to ask for. Needs NANGO_URL and NANGO_SECRET_KEY.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from app.config import settings  # noqa: E402
from app.connectors import catalog  # noqa: E402


def _env(name: str) -> str:
    value = os.environ.get(name, "")
    if value:
        return value
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _headers() -> dict[str, str]:
    if not (settings.nango_url and settings.nango_secret_key):
        sys.exit("Set NANGO_URL and NANGO_SECRET_KEY first.")
    return {"Authorization": f"Bearer {settings.nango_secret_key}"}


def _call(method: str, path: str, **kw) -> httpx.Response:
    return httpx.request(method, settings.nango_url.rstrip("/") + path, headers=_headers(), timeout=30, **kw)


def _target(key: str) -> tuple[str, str]:
    """(Nango integration id, Nango provider) for a catalogue key."""
    known = catalog.entry(key)
    if known is None or not known.nango_provider or known.use == "elsewhere":
        sys.exit(f"{key}: not a system Nango can connect. Choose one of: " + ", ".join(e.key for e in catalog.ENTRIES if e.nango_provider))
    if key == "outlook":
        return settings.nango_microsoft_integration, "microsoft-tenant-specific" if settings.nango_microsoft_tenant else "microsoft"
    if key == "gmail":
        return settings.nango_google_integration, "google-mail"
    return key, known.nango_provider


def cmd_list() -> None:
    listed = _call("GET", "/integrations").json().get("data", [])
    have = {i["provider"]: i["unique_key"] for i in listed}
    keys = {i["unique_key"]: i["provider"] for i in listed}
    public = (settings.nango_public_url or settings.nango_url).rstrip("/")
    print(f"Redirect address to register in each system's console:  {public}/oauth/callback\n")
    for e in catalog.ENTRIES:
        if not e.nango_provider:
            continue
        unique_key, provider = _target(e.key)
        done = unique_key in keys if e.use == "mail" else provider in have
        state = f"set up as '{unique_key if e.use == 'mail' else have[provider]}'" if done else "not set up"
        print(f"{e.key:14} {e.label:32} {e.use:8} {state}" + (f"   scopes: {e.scopes}" if e.scopes and not done else ""))


def cmd_add(key: str) -> None:
    known = catalog.entry(key)
    unique_key, provider = _target(key)
    prefix = f"CONNECTOR_{key.upper()}_"
    client_id = _env(prefix + "CLIENT_ID") or (_env("OIDC_CLIENT_ID") if key == "outlook" else "")
    client_secret = _env(prefix + "CLIENT_SECRET") or (_env("OIDC_CLIENT_SECRET") if key == "outlook" else "")
    if not client_id or not client_secret:
        sys.exit(f"Put the app's client id and secret in {prefix}CLIENT_ID and {prefix}CLIENT_SECRET (environment or .env).")
    scopes = _env(prefix + "SCOPES") or (known.scopes if known else "")
    body = {"unique_key": unique_key, "provider": provider, "display_name": known.label if known else key,
            "credentials": {"type": "OAUTH2", "client_id": client_id, "client_secret": client_secret,
                            **({"scopes": ",".join(scopes.split())} if scopes else {})}}
    exists = _call("GET", f"/integrations/{unique_key}").status_code == 200
    if exists:       # an existing integration keeps its id and provider; only the name and the app's credentials change
        body = {k: body[k] for k in ("display_name", "credentials")}
    r = _call("PATCH" if exists else "POST", f"/integrations/{unique_key}" if exists else "/integrations", json=body)
    if r.status_code >= 400:
        sys.exit(f"Nango refused ({r.status_code}): {r.text[:300].replace(client_secret, '***')}")
    print(f"{'Updated' if exists else 'Created'} integration '{unique_key}' ({provider}) for {known.label if known else key}.")


def cmd_remove(key: str) -> None:
    unique_key, _ = _target(key)
    r = _call("DELETE", f"/integrations/{unique_key}")
    print("Removed." if r.status_code < 400 else f"Nango answered {r.status_code}.")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["list"]:
        cmd_list()
    elif len(args) == 2 and args[0] == "add":
        cmd_add(args[1])
    elif len(args) == 2 and args[0] == "remove":
        cmd_remove(args[1])
    else:
        sys.exit(__doc__)
