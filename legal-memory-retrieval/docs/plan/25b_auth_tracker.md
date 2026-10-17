# 25b — Auth, permissions and organizations: implementation tracker

Companion to `25_auth_orgs_permissions.md`. Branch: `auth-orgs` (off `mvp-v1` at e8f7fce).
Status key: ✅ built, 🟡 partial, ⬜ missing, ➖ not in scope.

## 1. Status (16 October 2026)

| Item | Status | Evidence |
|---|---|---|
| OIDC + PKCE sign-in, cookie session, CSRF | ✅ | `app/auth/{oidc,sessions,deps}.py`; now per firm (`firm_idp`) |
| Roles, 20 permissions, matter levels, walls | ✅ | `app/access/`; added `auth.manage`, `apikeys.manage`, `scim.manage` |
| Firm model, `firm_id` on every table, row-level security | ✅ | migrations `20261016b`–`d`; `app/firms.py`; `tests/test_firms_rls.py` |
| Request login that cannot bypass RLS; sign-in login | ✅ | `precentis_app`, `precentis_auth`; `scripts/provision_roles.py` |
| Dev mode refuses a missing identity | ✅ | `resolve_member` |
| One admin concept (roles, not `is_admin`) | ✅ | `audit.has_permission` |
| Word handoff on real sessions; raw-header endpoints fixed | ✅ | `app/auth/handoff.py`, `word_router` |
| Route guard coverage test | ✅ | `tests/test_route_guards.py` (behavioural, from OpenAPI) |
| Managed keys and service accounts, "via_key" on the audit trail | ✅ | `app/auth/keys.py`, `/api/keys` |
| Password + authenticator (TOTP) + recovery codes, lockout, throttle | ✅ | `app/auth/{local,passwords,totp,throttle}.py` |
| SCIM 2.0 users and groups, team-given roles | ✅ | `app/scim.py`, `/scim/v2` |
| Sign-in, Keys admin screens; profile security | ✅ | `frontend/src/components/{shell/SignIn,admin/SignInAdmin,settings/SecuritySection}.tsx` |
| Browser (Playwright) tests of the new screens | ✅ | `frontend/e2e/signin.spec.ts` (project `signin`, 6 tests); needs `scripts/e2e_signin_setup.py` |
| Per-firm numbering (client and document numbers) | ✅ | `firm_counters`, `next_firm_number()`; client ids and matter ids stay on shared sequences (they are keys) |
| Operator tooling for firms | ✅ | `scripts/create_firm.py`: create, list, suspend, reactivate, add/remove domains (public mail domains refused); operator only, by design (no cross-firm HTTP surface) |
| Word add-in sign-in | ✅ | dialog `static/word-signin.html` → ticket → bearer session; `scripts/word_manifest.py`; e2e |
| Production review fixes | ✅ | login-CSRF origin check, uniform failures, keys only from sessions, safe invites, 80-bit recovery codes, idle time per firm, no BYPASSRLS, firm-less audit events kept, credential masking in logs, housekeeping |
| Merge with `mvp-v1-impl` (add-ins, mail connectors, identity binding) | ✅ | 21c §5e; catch-all firm scope `20261017b`; add-in sessions confined |
| Live smoke test | ✅ | `scripts/smoke_multifirm.py` passes against a server under RLS |
| Ingest queue worker acting per firm | ✅ | `app/workers/ingest.py` claims as owner, processes under the batch's firm; tested |
| Files stored per firm | ✅ | `app/storage/tenant.py`: prefix is the firm's short name (`harbour` unchanged) |

## 2. Build order

S0 setup and records · S1 closing loose ends · S2 firms + RLS · S3 managed keys · S4 per-firm SSO, password, TOTP · S5 SCIM · S6 hardening. Scope of each is in plan 25.

## 3. Log

| Date | Step | What happened |
|---|---|---|
| 2026-10-16 | S1–S6 | Built and tested in worktree `auth-orgs` against a clone database. RLS run: 1513 passed, 2 known failures. |
| 2026-10-17 | Plan 26 | Pushed to `mvp-v1`; shared DB migrated (backup kept); email-first organization sign-in; Admin → Organization, person sign-in card, team roles, invite on add; My access; UI gating for read-only people; test accounts script; browser tour as manager, employee and read-only. |
| 2026-10-17 | Merge | Merged `mvp-v1-impl` into `auth-orgs`; one sign-in design; their tables firm-scoped; tests and smoke rerun. |
| 2026-10-17 | Production review | See §1 rows; runbook `docs/production-plan/09_auth_operations.md`. |
| 2026-10-16 | Next steps | Ingest worker per firm; per-firm storage prefix (identical bytes in two firms are two objects); per-firm client/document numbers; redirect address derived from `PUBLIC_BASE_URL`; Playwright sign-in project. |
| 2026-10-16 | S0 | Worktree `auth-orgs` created off `mvp-v1`. No other session had auth work in flight. D3 checked: not a conflict (app applies `matters.default_access`, default `team`). Plan 25, this tracker, 21c §5c and the IP record written. |

## 4. Things found along the way

- Under RLS, "highest id plus one" collides across firms: member ids now come from `member_id_seq`.
- Pool connections carry `app.firm_id`: set and committed at checkout (a rollback must not bring an earlier firm back); the async pool has no reset-on-return (it hung the loop on shutdown).
- Test database: the full suite runs in both modes (owner login; request login under RLS). Known failures: `test_health::test_architecture_and_info`, `test_ingest_jobs_api::test_ingest_job_create_and_status`; flaky: `test_concurrent_retrieval_does_not_stall`, `test_follow_feed` (timing).

- `issue_keys.py` and the seed scripts depend on `dummy-firm/data/members.json`.
- The `SES-…` token from the Word handoff exchange is never validated anywhere.
