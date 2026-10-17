# 09 — Running sign-in, firms and keys in production

Status date: 17 October 2026. Plan: `docs/plan/25_auth_orgs_permissions.md`; decisions: plan 21c §5c–§5d.

This is the operator's runbook. It assumes the API and the ingest worker run from this repository with
`ENV=production`.

## 1. Database logins (once per database)

Precentis uses three logins to the same database:

| Login | Used by | Can |
|---|---|---|
| owner (`DATABASE_URL`) | migrations, scripts, background jobs that span firms | everything |
| `precentis_app` (`APP_DATABASE_URL`) | every request | the rows of the one firm the request belongs to (row-level security), never more |
| `precentis_auth` (`AUTH_DATABASE_URL`) | finding who is calling, before the firm is known | the sign-in tables only, and only the columns that map a share link, calendar feed or filing address to its firm |

Neither request login can bypass row-level security, and none of them needs superuser. That works on managed
Postgres (RDS, Azure Flexible Server, Cloud SQL).

```
python scripts/migrate.py                    # as the owner; creates the two roles without a login
APP_DB_PASSWORD=… AUTH_DB_PASSWORD=… python scripts/provision_roles.py
# put the two printed URLs in the API's environment as APP_DATABASE_URL and AUTH_DATABASE_URL
```

The API refuses to start in production without both URLs. It also refuses without `USER_API_KEYS_ENCRYPTION_SECRET`,
which encrypts SSO client secrets and authenticator secrets, and without an https `PUBLIC_BASE_URL`.

Without `APP_DATABASE_URL` (development) the API runs as the owner, which only works for a single firm. It logs an
error at start if a database like that holds more than one firm.

### Connections

Each API worker process holds three pools:
- the request login, up to `DB_POOL_MAX_SIZE` (default 20), plus a small pool per background event loop;
- the sign-in login and the owner login, 4 each.

Plan Postgres `max_connections` for workers × (`DB_POOL_MAX_SIZE` + about 30), plus the ingest workers, plus
headroom. Or put PgBouncer in transaction mode in front. If it is too low you will see `remaining connection slots
are reserved` and requests that wait.

## 2. Firms

Firms are made by the operator, never through the API:

```
python scripts/create_firm.py --name "Northgate Legal LLP" --slug northgate \
    --admin-name "Priya Rao" --admin-email priya@northgate.example --domain northgate.example
python scripts/create_firm.py --list
python scripts/create_firm.py --firm FIRM-00002 --add-domain northgate.co.uk
python scripts/create_firm.py --suspend FIRM-00002        # nobody in it can sign in (takes effect within 15 s)
python scripts/create_firm.py --reactivate FIRM-00002
```

A new firm gets the system roles, the product's own pick-lists, fields, templates and default retention schedule,
and its first administrator. Nothing another firm added is ever copied into it.

- **Domains.** Domains decide which firm an email signs in to. Add only domains the firm has shown it owns. Public mail services
(gmail.com and similar) are refused.
- **Storage.** Each firm's files are stored under its short name.
- **Numbering.** Client and document numbers count from 1 within each firm.

## 3. How people sign in (per firm, Admin → Sign-in)

**Single sign-on.** Register Precentis with the firm's identity provider as a web application, with the
redirect address the screen shows (`PUBLIC_BASE_URL/api/auth/callback`). Then enter the issuer, client id and
secret. The provider's settings are fetched when you save, so a mistyped address is caught then. Sign-in matches
people by verified email within the firm, and only on the firm's domains.

**Email and password.** These are off by default (`auth.password_enabled`). An authenticator code is required by default
(`auth.require_mfa`). Each person sets one up at their first password sign-in and gets ten recovery codes,
shown once.

An administrator can:
- send a set-password link, but only to someone who has no password yet;
- clear a lost authenticator, which ends the person's sessions;
- sign someone out everywhere.

Outgoing mail needs `SMTP_HOST` (and `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`). Without it, in production, no
sign-in email is sent. In development, messages go to `var/outbox/`.

**Sessions.**
- Cookies are HttpOnly, Secure and SameSite=Lax, with a CSRF token on writes.
- Sessions end after the firm's idle time (`session.idle_minutes`, default `SESSION_IDLE_MINUTES`) and at the
absolute limit (`SESSION_TTL_HOURS`).
- A password change ends the person's other sessions.

**Limits.**
- Sign-in attempts are limited per address and per email; counts are kept in Redis, so all servers share them.
- After five wrong passwords an account waits fifteen minutes.
- Every failure gives the same answer, so nobody learns who has an account.

## 4. The firm's directory (SCIM)

In Admin → Keys, make a service account for **Directory provisioning**. Copy its key once. In the identity
provider (Entra ID: Enterprise app → Provisioning; Okta: Provisioning → API integration), set:

- Tenant URL / base URL: `PUBLIC_BASE_URL/scim/v2`
- Secret token: the key

The directory works like this:
- It creates and updates people.
- Deactivating someone there ends their sessions and keys at once and keeps their history. A deleted person is
  deactivated, never removed.
- Groups arrive as teams. In Admin → Teams you choose which roles membership of a team gives. The administrator
  role is never given through a team.

## 5. Keys for programs

- **Personal keys.** People make them in Settings → Keys for their own tools. Scopes are *everything you may do*, *read only* or
*AI client only*. Expiry is up to a year.
- **Service-account keys.** Administrators (`apikeys.manage`) make them in Admin → Keys for the practice-system sync or the
directory. Each reaches only its own routes and opens no document.

Rules for every key:
- A key is shown once.
- It can be replaced (the old one stops at once) or stopped.
- It can never be used to make another key.
- What a key does is recorded on the audit trail with the key's id.
- A key may be sent as `X-Api-Key` or `Authorization: Bearer`.

## 6. The Word and Outlook add-ins

```
python scripts/word_manifest.py --base-url https://dms.northgate.example --out word-addin/manifest.xml
```

Upload the manifest in the Microsoft 365 admin centre (Integrated apps), and switch the assistant feature
(`FEATURE_ASSISTANT`) on.

The pane signs in through a window on this server (`/ui/word-signin.html`; Outlook uses `/ui/addin/connect.html`).
The window holds the browser session and gets a one-time ticket. The pane trades the ticket for a session of its
own and sends it as a bearer token. The pane never sees the browser's cookie.

That session lasts 12 hours. It reaches only the add-in routes (`/api/addin/`, `/api/word/`), cannot ask for
further tickets, and ends with the person's other sessions.

## 7. Test accounts (development and staging only)

```
python scripts/create_test_accounts.py            # prints the accounts once; also var/test-accounts.txt (owner-only)
python scripts/totp_code.py <authenticator secret>   # the current code, if you have no phone to hand
```

This makes three people in the default firm: **Test Manager** (every person role), **Test Employee** (fee earner)
and **Test Read-only**. They share one password, each has an authenticator already set up, and each gets 10
recovery codes. The manager also gets a read-only key.

The script switches passwords on for the firm and keeps codes required. Running it again resets the password and
recovery codes, and keeps the authenticators unless you pass `--new-authenticator`. It refuses `ENV=production`.

Signing in goes like this:
1. Open `/ui/login` and type the work email.
2. The page finds the firm from the email's domain (`harbourchambers.int` is registered for the demo firm).
3. Enter the password, then the code.

## 8. Checks

- Before go-live, and after any change to sign-in, run on staging:
  `python scripts/smoke_multifirm.py --base-url https://staging…`. It makes a throwaway firm and drives sign-in, isolation,
  keys, SCIM and the Word hand-off over HTTP, then suspends the firm.
- Run the backend tests with the request logins set as well as without them. CI does both (the `isolation` job).
- Browser tests: `npm run build && npx playwright test --project=signin --project=auth`.

## 9. Incidents

| Situation | Do |
|---|---|
| A key leaked | Admin → Keys → Stop. It is refused from the next request. Check the audit trail for its id (`via_key`). |
| A laptop was lost | Admin → Sign-in → the person → Sign out everywhere. If they use a password, also Reset authenticator. |
| Someone left | Deactivate them (People, or in the directory). Sessions and keys end at once. |
| A firm stops paying | `create_firm.py --suspend`. Nothing is deleted. |
| A firm's SSO is broken | Switch passwords on for the firm (Admin → Sign-in) and send set-password links, or fix the provider. |

## 10. Housekeeping

- Expired sign-in records are cleared every ten minutes by the API's background loop. These are ended sessions
after 30 days, plus spent tickets, challenges, links and login requests.
- Keys are never deleted; stopped keys stay on record.
- The audit trail is never cleared.
