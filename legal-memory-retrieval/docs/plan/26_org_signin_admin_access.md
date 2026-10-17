# 26 — Organization sign-in, admin pages, employee access, test accounts

Status date: 17 October 2026. Branch `auth-orgs`, published to `mvp-v1`. Builds on plan 25.

## Context

Plan 25 is done and merged on `auth-orgs` (4628054). It covers firms with row-level security, password and TOTP,
SCIM, keys, per-firm SSO, the add-ins, and the merge with `mvp-v1-impl` up to 8695fb9.

The user wants four things:
- it published to `mvp-v1`;
- a proper sign-in page that resolves the organization;
- admin pages for running an organization;
- employee-level access visible and correct, plus a "manager" test account to exercise every feature.

Decisions (user, this session):
- **Push:** fast-forward `precentis/mvp-v1` to `auth-orgs` as merged. The 4 unpushed `mvp-v1-impl` commits (Nango
  connected systems, 1675c20) stay with the other session.
- **Database:** migrate the shared `legal_memory` DB, after a full `pg_dump` backup.
- **Org login:** email first. The firm comes from the email's domain; `?firm=slug` still works for shared links.
- **Test accounts:** one manager holding every firm role, plus one ordinary employee and one read-only person, so
  access can be compared.

## 0. Publish and migrate

- `git push precentis auth-orgs:mvp-v1`, checked as a fast-forward of e8f7fce. Do not touch the main checkout's
  working tree: it is on `mvp-v1` with local edits. Tell the user to `git pull` there.
- Backup: `pg_dump legal_memory` into the scratchpad. Then, as the owner, run `scripts/migrate.py`,
  `scripts/provision_roles.py --dev` and `ANALYZE`, and reindex the HNSW index.
- Known effect: code still on `mvp-v1-impl` writes `firm_settings ... ON CONFLICT (key)`, which now fails until that
  branch merges `mvp-v1`. Say so in the reply, and update memory `auth-orgs-plan25.md`.

## 1. Organization sign-in (email first)

The backend already has `public_firm.firm_for_sign_in` and `/api/auth/config?email=`.
- **Unknown domain with several firms.** When the email's domain belongs to no firm and more than one active firm
  exists, resolve to **no firm** instead of the default. Return `firm: null, known: false`. Keep the default-firm
  fallback only for single-firm installs.
  - `password_sign_in` and `forgot` treat "no firm" as the usual generic failure.
  - `login` answers 404 with a clear message.
- **Per-person methods.** `/api/auth/config` also says which methods apply to *that person*, without revealing
  whether they exist. It reports the firm's methods only.

Frontend `components/shell/SignIn.tsx` becomes a two-step page:
1. **Work email → Continue.** The page calls `/api/auth/config?email=`. It shows the firm name and logo initial,
   "Not you? Use another email", then the firm's methods: an SSO button (`/api/auth/login?email=&next=`) and/or the
   password form. The existing code, recovery and forgot steps follow.
2. **Unknown domain:** "We don't recognise that organization; check the address or use the sign-in link your firm
   gave you."
3. **`?firm=slug`:** the page opens on that firm's name.
4. **Development key box:** unchanged (dev only).

`/ui/login` is an explicit route to the same page; sign-out lands there. The page keeps the existing design
tokens: wine accent, `font-display`, `Centered`.

## 2. Admin pages

Existing sections in `pages/AdminPage.tsx`: Users & roles, Roles, Teams, Sign-in, Keys, plus the security and
configuration sections. Add or extend:

- **Organization** (new; permission `settings.manage` or `auth.manage`):
  - edit the firm profile (name, descriptor, office);
  - read-only: firm id and short name, sign-in domains (managed by the operator), sign-in methods in use, the
    directory provisioning address (`PUBLIC_BASE_URL/scim/v2`) and whether a directory account exists;
  - counts: people, active, sessions in the last 24 hours.

  Backend: `GET/PUT /api/admin/organization`. It reuses the `firm_profile` row and `firms` (read) under row-level
  security. Audited.
- **Users & roles → person panel.** A row expands, or links to `PersonDetailPage`, showing sign-in status:
  - password set, authenticator set up, SSO linked (`member_identities`), last sign-in;
  - live sessions, live keys, roles, teams.

  Actions:
  - send password link, reset authenticator, sign out everywhere (these exist in `api/auth.ts`);
  - deactivate and reactivate (these exist in `PersonDetailPage`).

  Backend: `GET /api/admin/users/{id}/sign-in`, which needs `users.manage`.
- **Add a person** (`OnboardPerson`): when passwords are on, add a "Send a set-password link" checkbox. It calls the
  existing invite after `createPerson`.
- **Teams:** show "From directory" for teams with `external_group_id`. Add a role picker per team, wired to the
  existing `PUT /api/admin/teams/{id}/roles` (`setTeamRoles` in `api/auth.ts`).

## 3. Employee-level access

- **"My access"** in Settings (new `components/settings/MyAccess.tsx`) shows:
  - my roles and what each allows, in plain words from the permission catalogue (`GET /api/admin/permissions`, or
    expose the catalogue at `/api/access/catalog` to every signed-in person);
  - my teams;
  - the matters I am on, with my level (read, edit or manage) and why: staffed, grant or team;
  - matters I am screened from, counted only and never named.

  Backend: `GET /api/access/me/matters`, using `access.matter_level` over the person's staffing and grants.
- **Permission-gating pass over the UI.** Using the read-only and employee test accounts, find every action the UI
  offers that the API would refuse, and hide or disable it with a reason. The common ones are new matter
  (`matters.create`), new client (`clients.create`), upload or edit (`content.edit`), share and walls. Reuse
  `can()` from `api/access.ts`. Admin already hides by permission (`Sidebar.tsx` `ADMIN_PERMISSIONS`).

## 4. Test accounts

New `scripts/create_test_accounts.py`. It refuses to run with `ENV=production` and is idempotent: it updates the
accounts if they exist. It works in the default firm:

- **Test Manager** (`manager@<firm's first domain, else harbourchambers.int>`):
  - holds every person role (`firm_admin`, `risk_compliance`, `records_manager`, `knowledge_manager`, `partner`,
    `fee_earner`);
  - is lead on two open matters and in one team;
  - has a password and an authenticator already set up, with a known secret.
- **Test Employee** (`fee_earner`): staffed on one of those matters.
- **Test Read-only** (`read_only`): given read access to one matter.

The script also switches `auth.password_enabled` on for the firm and keeps `auth.require_mfa` on. It prints the
emails, the password, the TOTP secret with its `otpauth://` URI, 10 recovery codes and a personal read key. It also
writes them to `var/test-accounts.txt` (gitignored).

A helper `scripts/totp_code.py <secret>` prints the current code for testers with no phone. Both scripts reuse
`app/auth/{passwords,totp,keys}.py`, as `scripts/e2e_signin_setup.py` does.

## 5. Tests

- **Backend:**
  - `tests/test_org_signin.py`: domain → firm; unknown domain with two firms → no firm and a generic failure;
    single firm → default.
  - `tests/test_admin_org.py`: organization get/put permissions, the person sign-in panel, team roles.
  - `tests/test_my_access.py`: matters with levels; screened matters counted, not named.
- **Playwright:**
  - `e2e/org-signin.spec.ts` (`signin` project): the email-first flow, the unknown domain, `?firm=`.
  - `e2e/manager-tour.spec.ts`: the manager signs in and opens every sidebar page and every Admin section,
    asserting no error boundary or 5xx.
  - The employee and read-only accounts see no Admin, get disabled create and upload actions, and see "My access"
    matching their roles.

## Verification

1. Backend suite with `APP_DATABASE_URL`/`AUTH_DATABASE_URL` on the migrated shared DB, plus owner mode on a
   single-firm copy.
2. `npx playwright test --project=signin --project=auth`, plus the new specs. Never run them at the same time as
   pytest: the connection limit.
3. A live server on the shared DB with the request logins. Run `scripts/smoke_multifirm.py`, then sign in by hand
   as the manager (password and code from `totp_code.py`) and the employee, through the browser.
4. Commit on `auth-orgs`, then push `auth-orgs:mvp-v1` again (fast-forward).

## Critical files

- **Backend:**
  - `app/auth/public_firm.py`, `app/auth/local.py`, `app/api/routers/auth_router.py`
  - `app/api/routers/admin.py`, `app/api/routers/access.py`, `app/access/__init__.py`
- **Frontend:**
  - `frontend/src/components/shell/SignIn.tsx`, `frontend/src/App.tsx` (`/login`), `frontend/src/pages/AdminPage.tsx`
  - `frontend/src/components/admin/SignInAdmin.tsx`, new `components/admin/OrganizationAdmin.tsx`
  - new `components/settings/MyAccess.tsx`, `frontend/src/api/{auth,access}.ts`
- **Scripts:** `scripts/create_test_accounts.py`, `scripts/totp_code.py`
- **Docs:** plan `docs/plan/26_*.md`, tracker 25b log, runbook §7 (test accounts)
