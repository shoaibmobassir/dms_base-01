# 25 — Auth, permissions and organizations

Status date: 16 October 2026. Branch: `auth-orgs` (worktree `.claude/worktrees/auth-orgs`, off `mvp-v1`). Tracker: `25b_auth_tracker.md`.

## Context

Precentis (`legal-memory-retrieval/`, FastAPI + raw-SQL Postgres + React SPA) already has most of an auth stack on `mvp-v1`: OIDC+PKCE sign-in, cookie sessions with CSRF, hashed API keys, 18 permissions across 10 system roles, matter levels (none/read/edit/manage), matter screens, client walls, opposing-team walls, and compiled ACLs. This plan closes the gaps and adds the organization layer.

Decisions from the user (this session):
- **Tenancy:** shared DB, `firm_id` on every tenant row, Postgres RLS as the enforcement layer.
- **Sign-in at launch:** OIDC SSO, email+password with TOTP MFA, SCIM/group sync, managed API keys and service accounts.
- **Branch:** new branch off `mvp-v1`, in its own worktree (repo already has parallel sessions; check for in-flight work first).

Gaps this plan fixes (from exploration):
1. No firm/tenant model; only `firm_profile` has `tenant_id`; no RLS.
2. Dev mode: missing `X-Member-Id` means anonymous admin; CI runs with `AUTH_ENABLED=false`, so auth is untested there.
3. Two admin concepts: `members.is_admin` vs role permissions (audit export and session revoke ignore `audit.read` / `users.manage`).
4. Loose endpoints: `word_router` (`/analyze-selection` trusts raw header; handoff tickets in process memory; `SES-…` token never validated), `caselaw_router` has no member check.
5. API keys: no expiry, revocation, label, last-used, admin UI, or "on behalf of" audit; `issue_keys.py` hardcodes the demo firm.
6. No password/MFA, no SCIM, `teams.external_group_id` unused.
7. Default secrets (`KeyVault`) not caught by `production_problems()`; rate limits in-process only.
8. ~~Doc conflict on D3~~ Not a conflict: `app/firm/matters.py:148` applies the firm setting `matters.default_access` (default `team`); the trigger's `open` is only a fallback. Nothing to change.

## Design

### A. Organizations (firms)
- New `firms` (firm_id, name, slug, status, created_at) and `firm_domains` (verified email domains for SSO matching). Migration `YYYYMMDDx_firms.sql`, additive only (plan 21c §5): add nullable `firm_id`, backfill to a default firm, then `NOT NULL` in a follow-up migration.
- `firm_id` on: members, clients, matters, documents (+versions, links, chunks), teams, firm_roles/member_roles, firm_settings, audit_events, api_keys, auth_sessions, opposing_walls, client_screens, emails, share_links, webhooks, lookup lists.
- Request scoping: `resolve_member` (`app/auth/deps.py`) returns member + firm; `app/db/connection.py` `connect()` sets `SET LOCAL app.firm_id` per request/transaction. RLS policies `USING (firm_id = current_setting('app.firm_id')::text)` on each table; app DB role is not the table owner and has no `BYPASSRLS`. A separate admin role is used only by migrations and platform tooling.
- Roles: `platform_admin` (operates firms, no content access) is distinct from per-firm `firm_admin`.
- Retrieval: add `firm_id` to the cache key alongside `acl_epoch()` (`app/api/acl.py`); chunks/embeddings queries filter by firm.
- Also make `firm_roles` per-firm so each firm can have custom roles; system roles seeded per firm.

### B. Authentication
- **Unify identity:** make role-based permissions the only admin concept. Drop `members.is_admin` use in `audit_router.py:90` and `auth_router.py:92`; use `audit.read` and `users.manage`. Backfill migration keeps `is_admin` column read-only until removal.
- **Dev mode:** `AUTH_ENABLED=false` requires an explicit `X-Member-Id`; absent header returns 401, not admin. Update `member_permissions(None)`, `_matter_level(None)`, `ACL_CLAUSE` null pass-through to be used by trusted internal jobs only (explicit `system` actor). Add a CI job that runs the suite with `AUTH_ENABLED=true` and the fake IdP.
- **SSO:** extend `app/auth/oidc.py` to per-firm IdP config (`firm_idp`: issuer, client_id, secret ref, allowed domains); resolve firm from login hint/domain. Keep PKCE, nonce, asymmetric-only.
- **Password + TOTP (new):** `app/auth/passwords.py` (argon2id via `argon2-cffi`; **audit its license before adding**, per CLAUDE.md), `member_credentials` (password_hash, updated_at, failed_count, locked_until), `member_totp` (encrypted secret, confirmed_at), `member_recovery_codes` (hashed). Endpoints under `auth_router.py`: login, password set/reset via emailed one-time token, MFA enroll/verify, recovery. Per-firm policy in `firm_settings`: `auth.password_enabled`, `auth.require_mfa`, `auth.session_idle_minutes`. Lockout + rate limit. Reuse `app/auth/sessions.py` for the resulting session; add an `amr` (auth method) column to `auth_sessions`.
- **Sessions:** keep opaque tokens and CSRF double-submit; add per-member session list and revoke in the UI.
- **API keys / service accounts:** extend `api_keys` with label, scopes, expires_at, revoked_at, last_used_at, created_by, kind (`user`|`service`). Admin endpoints and UI (Admin → Integrations): issue (secret shown once), rotate, revoke. Audit events record `acting_key_id` and "on behalf of". Retire `issue_keys.py` hardcoding (read members from DB). Keep service accounts confined (`_confine_service_account`) with explicit scope list.
- **Word add-in handoff:** store tickets in Postgres (single-use, 300 s), issue a real session in `auth_sessions` instead of the unvalidated `SES-…` token; `analyze-selection` uses `Depends(resolve_member)` identity.

### C. Permissions
- Keep the 18-permission catalogue and matter levels. Add: `firms.manage` (platform), `auth.manage` (IdP/password policy), `apikeys.manage`, `scim.manage`.
- Per-firm custom roles UI already exists in `RolesAdmin.tsx`; scope to firm.
- Add `member_permissions` caching per request and a permissions-matrix test that enumerates every route and asserts a guard (fail the build on an unguarded router, except an allowlist: system, public share, calendar feed, inbound mail).
- `caselaw_router`: require `resolve_member` identity plus `research` permission.

### D. SCIM and group sync
- SCIM 2.0 subset in new `app/api/routers/scim.py`, authenticated by a per-firm bearer token (service key with `scim.manage`): `/Users` (create, patch active, delete=deactivate), `/Groups` (map to `teams` via `external_group_id`), `/ServiceProviderConfig`.
- Deactivation revokes sessions and API keys of the member, keeps audit history.
- Group→role mapping table `firm_group_role_map`; sync drives `team_members` and `member_roles`. Matter ACLs recompile through existing triggers.
- Just-in-time provisioning at OIDC login is off by default; SCIM is the provisioning path.

### E. Hardening
- Extend `production_problems()` (`app/config.py`) for KeyVault default secret, password policy, `allow_api_key_browser_login`.
- Redis-backed rate limits (Redis already in compose) for login, MFA, SCIM.
- Audit: login success/fail, MFA events, key issue/revoke, SCIM actions, firm switch, permission changes; hash chain stays.

### F. Frontend (`frontend/src/`)
- `AppContext.tsx` boot: add password+MFA flow alongside OIDC button; firm-aware sign-in (email → domain → method).
- New Admin sections: Sign-in policy, API keys & service accounts, Provisioning (SCIM token, group map), Sessions. Profile page: password, MFA enrollment, own sessions.
- Persona switcher stays dev-only.
- Frontend decisions are delegated to PM/designer judgment (memory); keep audit doc 08 updated.

## Build order (series, each ending in green tests + log entry in a new tracker `25b_auth_tracker.md`)

| Series | Scope |
|---|---|
| S0 | Worktree off `mvp-v1`, record plan 25 + dated decisions in 21c §5b, IP_ORIGIN_RECORD note (requirements only; no Mike code), dependency license audit |
| S1 | Dev-mode anonymous-admin removal, admin-concept unification, loose-endpoint fixes (word, caselaw), route-guard coverage test, CI with auth on |
| S2 | `firms` + `firm_id` migrations, backfill, session `app.firm_id`, then RLS policies table by table with cross-firm leak tests |
| S3 | Managed API keys/service accounts + audit "on behalf of", admin UI, `issue_keys.py` rewrite |
| S4 | Per-firm OIDC config; password + TOTP + recovery; sign-in policy; frontend flows |
| S5 | SCIM server, group→team/role mapping, deactivation cascade |
| S6 | Hardening (secrets guard, Redis rate limits), Word handoff on real sessions, docs update |

## Critical files
- `legal-memory-retrieval/app/auth/{deps,sessions,oidc,handoff,key_vault}.py`
- `legal-memory-retrieval/app/access/{__init__,catalog,walls,opposing}.py`, `app/api/acl.py`
- `legal-memory-retrieval/app/api/routers/{auth_router,admin,access,word_router,caselaw_router}.py`, `app/api/surface.py`
- `legal-memory-retrieval/app/db/{connection.py,migrations/}`, `app/config.py`, `scripts/{issue_keys,migrate,seed_demo,fake_idp}.py`
- `legal-memory-retrieval/frontend/src/{context/AppContext.tsx,api/client.ts,components/shell/AppShell.tsx,pages/AdminPage.tsx}`
- Docs: `docs/plan/21c_product_decisions.md`, new `25_auth_orgs_permissions.md`, `25b_auth_tracker.md`, `docs/legal/IP_ORIGIN_RECORD.md`

## Reuse
`resolve_member`, `require_permission`, `require_matter_level`, `ACL_CLAUSE`, `set_member_roles`, the session/CSRF module, `fake_idp.py` for tests, `audit` hash chain, the `matter_screens` trigger machinery (unchanged; firm-scoped).

## Verification
- `make migrate` on a cloned DB (never the shared one); `make test-api` (baseline ~1,213 pass, 2 known failures) plus new: `test_firms_rls.py` (two firms, direct SQL as app role cannot read the other), `test_route_guards.py`, `test_password_mfa.py`, `test_api_keys.py`, `test_scim.py`, extended `test_oidc_sessions.py`.
- Run the full suite twice: `AUTH_ENABLED=false` and `true`.
- Playwright `auth` project: SSO, password+MFA, key revoke, SCIM deactivation ending a live session.
- Live HTTP check against running API without `--reload` (per memory): sign in as two firms, confirm no cross-firm search/Ask results; retrieval cache keyed by firm.
- Wall regression: existing `test_walls.py`, `test_opposing_walls.py` still pass per firm.

## Open points to confirm during S0
- Default firm id for backfill and whether existing demo data becomes "Harbour International Chambers".
- Email delivery path for password reset (existing `app/mail`).
