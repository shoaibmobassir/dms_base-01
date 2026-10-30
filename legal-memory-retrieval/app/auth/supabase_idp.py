"""Checks a provider's OpenID discovery document against what firm sign-in actually verifies.

``app.auth.oidc`` sends an authorization-code request with PKCE S256, posts the client
secret in the token-request body, and accepts an ID token only when it is asymmetrically
signed and carries a verified email. This module names the discovery fields that promise
those behaviours. It does not talk to the network.
"""
from __future__ import annotations

REQUIRED_CLAIMS = ("sub", "aud", "iss", "nonce", "email", "email_verified")
ASYMMETRIC_ALGS = ("RS256", "ES256", "PS256")


def sign_in_gaps(discovery: dict) -> list[str]:
    """Reasons this discovery document cannot be used as Precentis's sign-in provider. Empty means it can."""
    gaps: list[str] = []
    issuer = str(discovery.get("issuer") or "")
    if not issuer.rstrip("/").endswith("/auth/v1"):
        gaps.append("issuer must be the Auth URL ending in /auth/v1, not the project origin")
    for field in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not discovery.get(field):
            gaps.append(f"discovery is missing {field}")
    if "S256" not in (discovery.get("code_challenge_methods_supported") or []):
        gaps.append("PKCE S256 is not advertised")
    if "client_secret_post" not in (discovery.get("token_endpoint_auth_methods_supported") or []):
        gaps.append("token endpoint does not accept client_secret_post, which is how sign-in sends the client secret")
    algs = discovery.get("id_token_signing_alg_values_supported") or []
    if not any(alg in algs for alg in ASYMMETRIC_ALGS):
        gaps.append("no asymmetric ID-token algorithm is advertised; HS256 tokens are refused")
    missing = [claim for claim in REQUIRED_CLAIMS if claim not in (discovery.get("claims_supported") or [])]
    if missing:
        gaps.append("discovery does not list claims: " + ", ".join(missing))
    scopes = discovery.get("scopes_supported") or []
    for scope in ("openid", "email"):
        if scope not in scopes:
            gaps.append(f"scope {scope} is not advertised")
    if "code" not in (discovery.get("response_types_supported") or []):
        gaps.append("the authorization-code response type is not advertised")
    return gaps
