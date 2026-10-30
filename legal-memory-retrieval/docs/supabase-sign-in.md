# Supabase Auth as the sign-in provider

Precentis already speaks OpenID Connect (`app/auth/oidc.py`). Supabase Auth can be that provider once its OAuth 2.1 server is switched on and this app is registered as a confidential client. The consent page lives at `/ui/oauth/consent`.

Checked against project `rlinmgdscdfcjvamhiyt` on 29 October 2026.

## What already matches

The discovery document at `https://rlinmgdscdfcjvamhiyt.supabase.co/auth/v1/.well-known/openid-configuration` advertises everything firm sign-in uses:

| Sign-in behaviour | Supabase discovery |
| --- | --- |
| Issuer | `https://rlinmgdscdfcjvamhiyt.supabase.co/auth/v1` |
| Authorization code | `response_types_supported` includes `code` |
| PKCE S256 | `code_challenge_methods_supported` includes `S256` |
| Client secret in the token-request body | `client_secret_post` is supported |
| ID token audience is the client id | ID token `aud` is the client id (the access token's `aud` is `authenticated`; sign-in verifies the ID token) |
| Nonce | `nonce` is listed and echoed into the ID token |
| Verified email | `email` and `email_verified` are listed. A token with `email_verified: false` is refused |
| Asymmetric signature | JWKS publishes an ES256 key (`kid` `f9d6fdbf-9eec-4d56-a4c8-ccb6d1697c91`). HS256 ID tokens are refused |

`python scripts/check_supabase_idp.py` repeats this against the live project. `tests/test_supabase_idp_compat.py` locks the document captured on that date.

## What is still off

`GET /auth/v1/oauth/authorize` returns `404` with `error_code: feature_disabled` and the message "OAuth server is disabled". Discovery is published, but a browser sign-in cannot finish until the server is enabled.

## Turn it on

In the project dashboard:

1. Authentication → OAuth Server: enable OAuth 2.1.
2. Authorization path: `/ui/oauth/consent`. Supabase joins this to the Site URL. Site URL is the public origin that serves the app (`PUBLIC_BASE_URL`), for example `https://app.example.com`, so the consent page is `https://app.example.com/ui/oauth/consent`.
3. Authentication → URL Configuration: set that Site URL. For a Vite-only session the origin is `http://localhost:5173` instead. A project has one Site URL.
4. Authentication → OAuth Apps: add a confidential client.
   - Redirect URI, exact: `{PUBLIC_BASE_URL}/api/auth/callback` (for local API, `http://localhost:8000/api/auth/callback`). No wildcards.
   - Token endpoint auth method: `client_secret_post`. The dashboard default for a confidential client is `client_secret_basic`, and sign-in posts the secret in the form body, so the default will fail at the token endpoint.
5. Keep asymmetric JWT signing (ES256 or RS256). ID tokens are not issued under HS256.
6. Put the publishable key in the frontend env (`frontend/.env.example`). Do not put the secret key in the frontend.

Then set the API:

```
OIDC_ISSUER=https://rlinmgdscdfcjvamhiyt.supabase.co/auth/v1
OIDC_CLIENT_ID=<client id>
OIDC_CLIENT_SECRET=<client secret>
OIDC_SCOPES=openid email profile
OIDC_REDIRECT_URI=https://<public host>/api/auth/callback
```

Leave `OIDC_TENANT_ID` empty. That setting is for Microsoft Entra.

People who sign in need a confirmed email. The consent page signs them into Supabase with email and password, then they allow or refuse. Allowing returns them to `/api/auth/callback`, which creates the Precentis session. The Supabase account and the Precentis session are separate: the consent page must not send them through the firm's own sign-in, or the two redirects loop.

Re-run `python scripts/check_supabase_idp.py` after enabling the server. `oauth_server_enabled` should be true. A full browser sign-in still needs the client registration above and one confirmed user.
