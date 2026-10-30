"""Plan 36: Supabase Auth as the firm's sign-in provider — the discovery check and the approval page's security policy."""
from __future__ import annotations

from app.auth.supabase_idp import sign_in_gaps
from app.api import security_headers
from app.config import settings

GOOD = {
    "issuer": "https://abc.supabase.co/auth/v1", "authorization_endpoint": "https://abc.supabase.co/auth/v1/oauth/authorize",
    "token_endpoint": "https://abc.supabase.co/auth/v1/oauth/token", "jwks_uri": "https://abc.supabase.co/auth/v1/.well-known/jwks.json",
    "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post", "none"],
    "id_token_signing_alg_values_supported": ["RS256", "HS256", "ES256"],
    "claims_supported": ["sub", "aud", "iss", "nonce", "email", "email_verified", "exp", "iat"],
    "scopes_supported": ["openid", "email", "profile"], "response_types_supported": ["code"],
}


def test_a_complete_supabase_discovery_has_no_gaps():
    assert sign_in_gaps(GOOD) == []


def test_each_missing_promise_is_named():
    assert any("issuer" in g for g in sign_in_gaps({**GOOD, "issuer": "https://abc.supabase.co"}))
    assert any("S256" in g for g in sign_in_gaps({**GOOD, "code_challenge_methods_supported": ["plain"]}))
    assert any("asymmetric" in g for g in sign_in_gaps({**GOOD, "id_token_signing_alg_values_supported": ["HS256"]}))
    assert any("client_secret_post" in g for g in sign_in_gaps({**GOOD, "token_endpoint_auth_methods_supported": ["client_secret_basic"]}))
    assert any("email_verified" in g for g in sign_in_gaps({**GOOD, "claims_supported": ["sub", "aud", "iss", "nonce", "email"]}))
    assert any("jwks_uri" in g for g in sign_in_gaps({k: v for k, v in GOOD.items() if k != "jwks_uri"}))


def test_the_spa_policy_lets_the_approval_page_reach_supabase_only_when_configured(monkeypatch):
    monkeypatch.setattr(settings, "supabase_url", "")
    assert "supabase" not in security_headers.csp_for("/ui/oauth/consent")
    monkeypatch.setattr(settings, "supabase_url", "https://rlinmgdscdfcjvamhiyt.supabase.co")
    csp = security_headers.csp_for("/ui/oauth/consent")
    assert "connect-src 'self' https://rlinmgdscdfcjvamhiyt.supabase.co;" in csp and "script-src 'self'" in csp
    monkeypatch.setattr(settings, "supabase_url", "http://insecure.example")
    assert "insecure" not in security_headers.csp_for("/ui/")
