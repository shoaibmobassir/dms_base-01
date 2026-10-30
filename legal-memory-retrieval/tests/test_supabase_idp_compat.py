"""The published Supabase Auth discovery document, checked against firm sign-in.

The fixture is the document fetched from project rlinmgdscdfcjvamhiyt on 2026-10-29.
``scripts/check_supabase_idp.py`` repeats the check against the live project.
"""
from __future__ import annotations

from app.auth.supabase_idp import sign_in_gaps

# Captured from https://rlinmgdscdfcjvamhiyt.supabase.co/auth/v1/.well-known/openid-configuration
LIVE_ON_2026_10_29 = {
    "issuer": "https://rlinmgdscdfcjvamhiyt.supabase.co/auth/v1",
    "authorization_endpoint": "https://rlinmgdscdfcjvamhiyt.supabase.co/auth/v1/oauth/authorize",
    "token_endpoint": "https://rlinmgdscdfcjvamhiyt.supabase.co/auth/v1/oauth/token",
    "jwks_uri": "https://rlinmgdscdfcjvamhiyt.supabase.co/auth/v1/.well-known/jwks.json",
    "userinfo_endpoint": "https://rlinmgdscdfcjvamhiyt.supabase.co/auth/v1/oauth/userinfo",
    "scopes_supported": ["openid", "profile", "email", "phone", "offline_access"],
    "response_types_supported": ["code"],
    "response_modes_supported": ["query"],
    "grant_types_supported": ["authorization_code", "refresh_token"],
    "subject_types_supported": ["public"],
    "id_token_signing_alg_values_supported": ["RS256", "HS256", "ES256"],
    "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post", "none"],
    "claims_supported": [
        "sub", "aud", "iss", "exp", "iat", "auth_time", "nonce", "email", "email_verified",
        "phone_number", "phone_number_verified", "name", "picture", "preferred_username", "updated_at",
    ],
    "code_challenge_methods_supported": ["S256", "plain"],
}


def test_recorded_supabase_discovery_matches_sign_in():
    assert sign_in_gaps(LIVE_ON_2026_10_29) == []


def test_project_origin_is_not_a_valid_issuer():
    bad = {**LIVE_ON_2026_10_29, "issuer": "https://rlinmgdscdfcjvamhiyt.supabase.co"}
    assert any("Auth URL" in gap for gap in sign_in_gaps(bad))


def test_missing_post_secret_method_is_rejected():
    bad = {**LIVE_ON_2026_10_29, "token_endpoint_auth_methods_supported": ["client_secret_basic", "none"]}
    assert any("client_secret_post" in gap for gap in sign_in_gaps(bad))
