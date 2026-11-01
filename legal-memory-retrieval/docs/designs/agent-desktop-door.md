# The desktop-client door (plan 35 F1, owner decision R5)

Status: **v1.1 — revised after goldfish review** (security; standards and client interop — record in §R, which
overrides anything above it) (29 Oct 2026). Extends `docs/designs/agent-standards.md` §C5. R5 is binding;
this note only decides how.

## Problem

Desktop MCP clients (Claude Desktop, VS Code and the like; see §R for which clients R5 admits) speak OAuth authorization code + PKCE and nothing else. Token
exchange (C5) needs a caller that already holds a fresh ID token from the firm's identity provider, which these clients
never do. Without a door that fits them, lawyers will paste long-lived keys into desktop apps.

## R5, restated as invariants (tests enforce each)

I1 Precentis never asks for a password and never creates an account on this path. The browser goes to the firm's IdP
   and comes back. (Even if the firm lets SSO create people, a sign-in through the door does not.)
I2 Clients are registered in advance by the firm; there is no self-registration endpoint.
I3 Sign-in does not create permission: the lawyer's Allow grant for that client is required. Without it the flow stops
   on a page that says so; no code is issued.
I4 PKCE S256 only. The redirect URI matches a registered one exactly, port included. Loopback addresses are allowed
   (`http://127.0.0.1`, `http://[::1]`, and — owner decision F14 — `http://localhost` when that exact address is
   registered and the parsed host is `localhost` itself; `AGENT_OAUTH_ALLOW_LOCALHOST`, on by default, lets a firm turn
   it off); a custom URL scheme is not. Any-port loopback (RFC 8252 §7.3) is refused (owner decision F15).
I5 The code lives ≤ 60 s, works once, and is bound to client, redirect URI, PKCE challenge and lawyer.
I6 The code exchange issues the same 15-minute token as token exchange (an `api_keys` row, `kind = 'oauth'`).
I7 This grant (only) also gets a refresh token: stored hashed; rotated on every use; for 10 seconds after a rotation the
   same client presenting that same refresh token receives the successor already issued (nothing new is minted; both
   uses are recorded; a different client gets no grace); after that, reuse of an old one revokes the whole chain
   (family) and its live access tokens (owner decision F17); absolute life 12 hours from the sign-in; withdrawing Allow, revoking
   the client, suspending or retiring the agent, or deactivating the lawyer kills the family at once. Token exchange gets
   no refresh token.
I8 The firm's IdP stays the sign-in server: Precentis stores no credential of the lawyer's.

## Flow

```
desktop client ──GET /api/oauth/authorize?response_type=code&client_id&redirect_uri&code_challenge(S256)&state&resource
               │      1. client live? redirect_uri registered exactly?  ── no → error PAGE (never redirect)
               │      2. other parameter errors → redirect to redirect_uri with error=…&state=…&iss=…
               │      3. store pending request (10 min, single use) + set a browser-binding cookie
               └──302→ firm's IdP (existing OIDC begin: state, nonce, PKCE to the IdP; same callback as browser sign-in)
firm's IdP ────302→ /api/auth/callback?code&state     (existing route)
               │      4. complete the IdP login WITHOUT creating a person and WITHOUT a Precentis session
               │      5. the binding cookie must match the pending request (same browser that started step 1)
               │      6. lawyer active, not a service account, firm allows personal keys, agent active, client live,
               │         lawyer's Allow grant present ── no grant → STOP PAGE, no code
               │      7. code (32 random bytes, hash stored; 60 s; client + redirect + challenge + lawyer)
               └──302→ redirect_uri?code&state&iss
desktop client ──POST /api/oauth/token grant_type=authorization_code, code, redirect_uri, code_verifier, client_id
               │      8. client authenticated (public: client_id only, PKCE is the proof; confidential: secret too)
               │      9. code consumed atomically; redirect_uri equal; S256(verifier) == challenge; re-check step 6
               │     10. reuse of a consumed code → revoke everything issued from it (RFC 6749 §4.1.2)
               └──←  access_token (15 min) + refresh_token (rotating, 12 h family)
               ──POST /api/oauth/token grant_type=refresh_token  → new access + new refresh; old refresh dead
```

## Data (migration 20261029a)

- `agent_oauth_clients`: `redirect_uris TEXT[]`, `public BOOLEAN` (desktop apps cannot keep a secret).
- `agent_oauth_authz_requests`: `request_hash` PK, firm, client, redirect_uri, code_challenge, state, resource,
  `binding_hash` (cookie), created/expires (10 min), `used_at`.
- `oidc_login_requests.oauth_request` (the pending request's hash): marks an IdP login as the door's.
- `agent_oauth_codes`: `code_hash` PK, firm, client, member, redirect_uri, code_challenge, `family_id`, expires (60 s),
  `used_at`.
- `agent_oauth_refresh`: `token_hash` PK, firm, client, member, `family_id`, `family_expires_at` (12 h from sign-in),
  created, `used_at`, `revoked_at`.
- `api_keys.oauth_family` — the family an access token belongs to, so killing a family kills its live tokens.
All RLS by firm; the sign-in login reads only what it needs before the firm is known (codes and refresh tokens are
looked up after client authentication, which yields the firm).

## Discovery

Only when `FEATURE_AGENT_OAUTH_DESKTOP` is on (default off; needs `FEATURE_AGENT_OAUTH`): `authorization_endpoint`,
`response_types_supported: ["code"]`, `grant_types_supported` adds `authorization_code` and `refresh_token`,
`code_challenge_methods_supported: ["S256"]`, `token_endpoint_auth_methods_supported` adds `none`,
`authorization_response_iss_parameter_supported: true` (RFC 9207, mix-up defence). Off: discovery stays token-exchange
only, as today.

## Kill switches (I7)

| Event | Effect |
|---|---|
| Lawyer withdraws Allow | families for (client, lawyer) revoked; their access tokens revoked |
| Client revoked | all its families + tokens revoked |
| Agent suspended or retired | families of all its clients revoked (resuming does not revive them) |
| Lawyer deactivated | their families revoked (in the deactivation path), and refresh re-checks `active` |
| Refresh reuse | the family revoked + its live access tokens |
| The client's IdP app list changes (cleared or replaced) | all its families + live access tokens revoked, in the same transaction (owner, 29 Oct) |
| 12 h after sign-in | family expired; a new sign-in is needed |

## Pages

The error page (bad client or redirect) and the stop page (no Allow grant; agent suspended) are server-rendered, escaped,
`Content-Security-Policy: default-src 'none'`, no scripts, and name the client and the redirect host so the lawyer sees
what asked. The stop page tells the lawyer where to Allow (Settings → AI agents acting for you).

## Edge cases (tested)

Unknown client; revoked client; unregistered or near-miss redirect (trailing slash, other port, other case in path,
`localhost`, custom scheme, fragment); `plain` PKCE; missing challenge; challenge of the wrong length; `response_type`
other than `code`; resource not ours; IdP callback in another browser (no/mismatched binding cookie); pending request
expired or replayed; IdP returns an unlinked person (no account created even with `auth.sso_creates_people`); person
from another firm; code replay (→ chain revoked); code after 60 s; wrong verifier; wrong redirect at the token endpoint;
code presented by another client; refresh rotation; refresh reuse (→ family and live tokens dead); refresh after 12 h;
each kill switch; confidential client without its secret; discovery with the door off and on.

## R. Goldfish review record (29 Oct 2026) — what changed

Reviewers: **S** security, **D** standards and client interoperability. Taken unless the decision says otherwise.

| # | Finding | Decision |
|---|---|---|
| S1 | With a live IdP session the flow is all redirects: a phishing link + a local listener on a registered loopback port gets a 12 h family without a click | **Per-sign-in confirmation page.** After the IdP returns, the lawyer sees the client, its agent and the redirect host and port, and must press "Allow this sign-in" (a POST carrying a one-time confirmation token bound to the pending request and the browser cookie). The standing Allow grant stays the precondition. No code without both. |
| S4 | Reusing `complete_login` runs `link_member` (inserts identity links, may create people) and the callback then creates a session | The callback reads the login row's `oauth_request` **from the database** first; door logins branch before `link_member`: lookup only (an existing (issuer, subject) link in the client's firm), never an insert, never `sessions.create`. Tested. |
| S6 | Revoking a family by sweeping rows races a concurrent rotation | `agent_oauth_families (family_id, revoked_at, expires_at)`; rotation, code redemption and revocation lock the family row (`FOR UPDATE`); revocation also revokes the family's access tokens in the same transaction; issuing refuses a revoked family. |
| S5 | Kill-switch gaps | Every refresh re-runs all of step 6 plus firm active, the firm's IdP still configured, both feature switches on, and the identity link still present. Families also die on: an administrator's revoke-sessions (lost device), password change or reset, deactivation, directory deprovisioning (`revoke_all_for`), withdrawing Allow, client revoked, agent suspended/retired, refresh token revoked (RFC 7009). |
| S8 | Public vs confidential confusion | Grant types are fixed per client: a **public** client may use authorization_code and refresh_token only (never token exchange); a confidential client presents its secret on every grant, refresh included. Refresh tokens are bound to their client. `public` is chosen when the client is made and never flipped. |
| S9 | Binding cookie spec and order | One cookie per pending request (`precentis_oauth_<8 hex>`), HttpOnly, SameSite=Lax (the IdP's top-level GET redirect carries it), Secure on https, path `/api`; stored hashed on the request; checked **before** the IdP code is redeemed and before the login row is consumed. The IdP leg uses `response_mode=query` (default). Login CSRF in the existing browser sign-in callback is out of scope here — tracked as F13. |
| S10 | DoS, enumeration, echoes | Authorize throttled per address and per client; at most 50 live pending requests per client; one generic error page for unknown and revoked clients and bad redirects (names nothing); pages never echo `state` or raw parameters; expired rows swept by housekeeping, not on each request. |
| S11 | Code replay | Consumed with one `UPDATE … WHERE used_at IS NULL AND expires_at > now() RETURNING`; a replay revokes the code's family (locked). |
| S2 / D2 | Exact match vs RFC 8252 §7.3 (any loopback port) | **Owner's rule kept: exact match including the port** (scheme, host, port, path equal; no query, no fragment; compared as parsed parts). This departs from RFC 8252 §7.3 by the owner's choice; clients that pick a random port cannot use the door (open question O2). |
| S3 | The door's IdP leg uses Precentis's own sign-in app, so per-app conditional access at the IdP no longer gates agents (token exchange required the client's own IdP app) | Recorded for the owner (open question O3). Meanwhile the door's gates are: client registered by the firm, the lawyer's standing Allow, the per-sign-in confirmation, a live IdP sign-in, and the 12 h cap. |
| S7 / D9 | Two honest concurrent refreshes look like reuse and kill the family | **Strict, as R5 says** ("a reused old one revokes the whole chain"); documented in the admin guide; a lost refresh response yields a clean `invalid_grant` and a new sign-in. A short grace window is an owner question (O4). |
| D1 | Cursor's redirect is `cursor://…` (custom scheme) | Not admitted by R5. Cursor is not a supported client. |
| D3 | Banning `http://localhost` is this design's reading, not R5's | Built strict (addresses only: 127.0.0.1, [::1]) behind one setting `AGENT_OAUTH_ALLOW_LOCALHOST=false`; owner question O1. |
| D4 | Claude Desktop/claude.ai calls back to `https://claude.ai/api/mcp/auth_callback` (and claude.com) from Anthropic's servers, which hold the tokens | Supported as a **confidential** client with a secret; admin guide says Precentis must be reachable from those servers and the tokens are held by that third party. |
| D5 | `resource` at the token endpoint | Canonical resource stored on the request, code and family (default `<base>/api/mcp` when omitted); a `resource` at the token endpoint must equal it (`invalid_target`). |
| D6 | `scope` | Accepted leniently: the granted scope is always `agent` and is returned; `offline_access` is ignored, not an error; `invalid_scope` only when nothing requested is ours. |
| D7 | Revocation for public clients and refresh tokens | Revocation accepts `none` for public clients; revoking a refresh token kills its family and live tokens. |
| D8 | Error codes | `invalid_grant` (400) for any bad/expired/replayed code, wrong verifier, redirect mismatch, another client's code, dead/reused/expired refresh; `invalid_client` (401) for confidential-client authentication; authorize: `invalid_request` for missing/plain PKCE; every token response `token_type`, `expires_in`, `no-store`. |
| D11 | Discovery | As planned; no `registration_endpoint`, no `client_id_metadata_document_supported`. |
| D12 | Client ID Metadata Documents | Not now (nothing fetched; pre-registration only). |

**Owner decisions (29 Oct 2026), now built:** F14 (O1) yes — exact-registered `http://localhost:PORT/…`, setting on by
default; F15 (O2) no — the port must match, RFC 8252 §7.3 a recorded departure; F16 (O3) yes — the IdP leg uses the
client's own IdP app id, the token's `azp` must be that app, no app means the door stops (no fallback to Precentis's
sign-in app), Allow and the per-sign-in confirmation stay mandatory; F17 (O4) yes — a 10-second replay of the same
refresh token by the same client returns the successor already issued (encrypted with the key vault for those seconds,
then cleared); kill switches still end the family inside the window.

**Original open owner questions (answered above):** O1 allow exact-registered `http://localhost:PORT/...`? (admits Claude Code with a fixed port and
mcp-remote) · O2 allow any port for loopback per RFC 8252 §7.3? (admits Claude Code by default, MCP Inspector, SDK
clients) · O3 should the door's IdP leg use each client's own IdP app so IdP conditional access applies? · O4 a short
refresh grace (same successor returned within ~10 s) instead of strict reuse detection?

**Clients under the rules as built:** Claude Desktop / claude.ai (confidential, `https://claude.ai/api/mcp/auth_callback`
and `https://claude.com/api/mcp/auth_callback`), VS Code (`http://127.0.0.1:33418/`), Claude Code only with one fixed
port registered and Claude Code set to it (`http://localhost:PORT/callback`); not: Cursor (custom scheme), Claude Code's
default random port, MCP Inspector (random port).

## As built (29 Oct 2026)

Code: `app/agents/oauth_door.py` (authorize, IdP callback branch, confirmation, code and refresh grants, chains and kill
switches, discovery additions); `app/auth/oidc.py` (`door_request`, `complete_door_login`: lookup only; a door login row
can only be redeemed by the door and a browser one only by the browser path); `app/api/routers/agent_oauth.py`
(`GET /api/oauth/authorize`, `POST /api/oauth/authorize/confirm`, grant dispatch at `/api/oauth/token`, revocation for
public clients); `app/api/routers/auth_router.py` (callback branch, before any session); kill switches wired into
`registry.update` (suspend), `oauth.withdraw_grant` / `revoke_client`, `people.deactivate_person`, `keys.revoke_all_for`,
`sessions.revoke_all` / `revoke_others`. Migration `20261029a`. Settings `FEATURE_AGENT_OAUTH_DESKTOP` (off),
`AGENT_OAUTH_ALLOW_LOCALHOST` (off, O1), `AGENT_REFRESH_HOURS` (12). Admin → AI agents → Sign-in clients → "Add a
client…" (desktop app or with a secret, exact return addresses) and "Return addresses…".

Found by the checks and fixed: (1) the confirmation form's redirect to the app was blocked by the page's own
`form-action 'self'` (browsers apply form-action to the redirect after a form) — the page now allows exactly the
registered return origin; (2) the security-headers middleware added its default policy beside a page's own, so both
applied and the door's and the supervision record's inline styles were blocked — a response that sets its own policy now
keeps it alone.

Tests: `tests/test_agent_desktop_door.py` (46, including F14/F16/F17 and the app-list kill); live: `scripts/agents/desktop_door_check.py`
(14/14: real browser, local test IdP signing in with the client's own app, loopback listener, PKCE, rotation, the
10-second replay, reuse after it kills the chain).

## Admin guide: registering a desktop client

1. Switch on `FEATURE_AGENT_OAUTH` and `FEATURE_AGENT_OAUTH_DESKTOP`; the firm must sign in through its IdP.
   At the IdP, register an app for each sign-in client (the place to attach conditional access) as a **public** app
   (PKCE, no secret) whose redirect URI is Precentis's callback `<server>/api/auth/callback`; then enter its app id under
   the client's Apps… (needs 'Manage sign-in'). A client without an app id cannot use the door.
2. Admin → AI agents → the agent → Sign-in clients → Add a client…
   - **Claude (claude.ai / Claude Desktop custom connector):** "Has a secret"; return addresses
     `https://claude.ai/api/mcp/auth_callback` and `https://claude.com/api/mcp/auth_callback`. Enter the client id and
     secret in the connector's advanced settings; the MCP URL is `<server>/api/mcp`. Claude's servers do the sign-in
     exchange and hold the tokens; Precentis must be reachable from them.
   - **VS Code:** "Desktop app"; return address `http://127.0.0.1:33418/`; VS Code asks for the client id.
   - **Claude Code:** "Desktop app"; return address `http://localhost:<fixed port>/callback`; start Claude Code with that
     callback port (a random port will be refused).
   - **Not supported under R5:** Cursor (`cursor://` custom scheme); MCP Inspector and other random-port clients.
3. Each lawyer allows the client once: Settings → AI agents acting for you → Allow.
4. Each sign-in shows "Allow this sign-in?"; access lasts at most 12 hours. Two windows refreshing within 10 seconds of
   each other get the same new tokens; a refresh token presented again later ends the sign-in.

## References

RFC 6749 §4.1, §10.6, §10.12; RFC 7636 (PKCE); RFC 8252 (native apps: loopback redirects, §7.3, §8.3); RFC 9207
(authorization server issuer identification); RFC 9700 (OAuth 2.0 Security BCP: refresh token rotation and reuse
detection §4.14, mix-up §4.4, open redirectors §4.11); MCP 2025-11-25 authorization; OAuth 2.1 draft.
