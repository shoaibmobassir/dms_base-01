"""Live check of the Supabase project used as Precentis's sign-in provider.

Prints whether the published discovery document matches firm sign-in, whether the
JWKS key is asymmetric, and whether the OAuth server is switched on.
"""
from __future__ import annotations

import json
import os
import sys

import httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from app.auth.supabase_idp import ASYMMETRIC_ALGS, sign_in_gaps  # noqa: E402

ISSUER = "https://rlinmgdscdfcjvamhiyt.supabase.co/auth/v1"


def main() -> int:
    discovery_url = f"{ISSUER}/.well-known/openid-configuration"
    response = httpx.get(discovery_url, timeout=10)
    response.raise_for_status()
    discovery = response.json()
    gaps = sign_in_gaps(discovery)
    keys = httpx.get(discovery["jwks_uri"], timeout=10)
    keys.raise_for_status()
    algs = sorted({key.get("alg") for key in keys.json().get("keys", []) if key.get("alg")})
    if not any(alg in ASYMMETRIC_ALGS for alg in algs):
        gaps.append(f"JWKS algorithms {algs or ['none']} are not asymmetric")

    authorize = httpx.get(
        discovery["authorization_endpoint"],
        params={"response_type": "code", "client_id": "probe", "redirect_uri": "https://example.com/cb",
                "scope": "openid", "code_challenge": "abc", "code_challenge_method": "S256"},
        timeout=10,
        follow_redirects=False,
    )
    disabled = authorize.headers.get("x-sb-error-code") == "feature_disabled" or "feature_disabled" in authorize.text

    report = {
        "issuer": discovery.get("issuer"),
        "jwks_algs": algs,
        "gaps": gaps,
        "oauth_server_enabled": not disabled,
        "authorize_status": authorize.status_code,
    }
    print(json.dumps(report, indent=2))
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
