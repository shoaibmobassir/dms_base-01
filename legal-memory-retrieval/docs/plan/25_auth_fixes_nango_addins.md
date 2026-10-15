# 25 — Auth review fixes, mailboxes through Nango, the Outlook add-in

Status date: 16 October 2026. Branch `mvp-v1-impl`. Follows the 16 October review of sign-in, sessions, keys and the
outside entry points (the review itself is in the conversation log; its findings are A1–A8 below).

The owner asked for three things: fix what the review found; use Nango instead of hand-writing OAuth for Microsoft 365
and Google; and, for the two things no vendor removes, "how to fix, and if possible fix".

---

## Part A — the review's findings, fixed

| # | Finding | Fix | Where | Test |
|---|---|---|---|---|
| A1 | Every refused anonymous request wrote a row into the hash-chained audit trail, whose writers queue on one lock; the table cannot be pruned. Anyone on the internet could slow every audited action and grow the table. | A refusal with no identity is logged, and written to the trail at most once per client address and reason every 5 minutes, with the count of the ones in between. Refusals tied to a person are always written. | `app/auth/deps.py` `_audit_denied` | `test_anonymous_refusals_are_written_to_the_trail_once_per_window` |
| A2 | Revoking a person's sessions and reading the raw audit stream checked `members.is_admin`, a flag nothing has updated since roles were introduced. | Both use the firm's roles: `users.manage` and `audit.read`. The unused `audit.is_admin` helper is gone. The column stays (migrations are additive). | `auth_router.py`, `audit_router.py` | `test_revoking_sessions_and_reading_the_raw_audit_stream_follow_roles` |
| A3 | The key vault and the export signer fell back to secrets written in the code; the production check did not know them. The signed export signed whatever files any signed-in person sent. | `USER_API_KEYS_ENCRYPTION_SECRET` and `DOWNLOAD_SIGNING_SECRET` are settings (also readable from secret files); production refuses their defaults, and `DEV_AUTH_ANY_HOST`. The signed export needs `audit.read` and its manifest says who supplied the contents. | `config.py`, `key_vault.py`, `manifest_signer.py`, `audit_router.py` | two tests |
| A4 | Sign-in matched people by email, fell back to the username, and assumed Microsoft addresses verified. Both can be changed by an account administrator. | The first sign-in links the provider's `(issuer, subject)` to the person (`member_identities`); afterwards that pair finds them. An address alone cannot move a link: another account presenting a linked person's address is refused. `OIDC_TENANT_ID` refuses other Microsoft tenants. | `oidc.py`, migration `20261016a` | two tests + the existing 30 OIDC tests |
| A5 | API keys never expired and carried their owner's full access; the MCP endpoint handed such a key to an outside AI client. | Keys have a scope (`full`, `read`, `mcp`, `addin`), an end date, revocation and a last-used time. An `mcp` key reaches only `/api/mcp`; a `read` key only reads. People make their own `read`/`mcp` keys (≤ 90 days) in Settings; `scripts/issue_keys.py --member --scope --days --label` for the rest. | `app/auth/keys.py`, `deps.py`, `/api/me/keys`, Settings → Keys for your AI client | three tests |
| A6 | The startup check only ran with `ENV=production`. | Still refuses only in production (other environments are legitimately loose), but a server with sign-in on now logs every unsafe setting at start. | `main.py` | — |
| A7 | The Word hand-off kept tickets in one process's memory and returned a "session" stored nowhere; a Word route trusted the `X-Member-Id` header. | Tickets are in the database (5 minutes, one use, hash only); spending one makes a real `auth_sessions` row of kind `addin`, sent as a bearer token, that reaches `/api/addin/…` only, cannot be used as a cookie, ends at sign-out and with the person's deactivation. Word routes use the checked identity. | `app/auth/handoff.py`, `sessions.py`, `deps.py`, `auth_router.py` | four tests |
| A8 | "Is this person active?" answered yes when the database could not be reached. | It answers 503. Same for the service-account check. | `deps.py` | `test_an_unknown_active_state_is_a_503_not_a_yes` |

## Part B — mailboxes through Nango

**Decision:** self-hosted Nango, used for OAuth only (connect, token storage and refresh, calling Graph/Gmail with the
token). Filing stays in Precentis. Reasons: Nango's free self-hosted tier is exactly auth + proxy + Connect UI; firm
mail never sits with an extra company; and the filing rules (once per matter, walls at the moment of filing, attachments
beside the message, audit) are the product and must not be a vendor's "sync". Merge has no email category and stores
synced data; Composio is for agents. Licence: Nango is **Elastic License 2.0** — source-available, not copyleft; we may
run it and embed it, not resell it as a service. It runs as a separate container; no code is linked.

| Piece | What it does |
|---|---|
| `docker compose --profile integrations up -d` | `nango-db` and `nango-server` (`nangohq/nango-server:hosted`), dashboard/API on 127.0.0.1:3003, Connect UI on 127.0.0.1:3009, secrets in `.env.nango` (git-ignored). |
| `app/connectors/nango.py` | The only code that calls Nango: connect session, proxy, delete connection, webhook signature (HMAC-SHA256 of the raw body, `X-Nango-Hmac-Sha256`). Nango's own "no such connection" becomes "connect again". |
| `app/connectors/mailboxes.py` | Connect a mailbox; Nango's signed webhook completes it (must name the same person). List Outlook folders (two levels) or Gmail labels; link one to a matter (needs edit on an open matter); sync: Graph delta per folder / Gmail label pages, each message's MIME source filed through `app.mail.inbound._file_into` as the person who linked it, then marked "Filed in Precentis" (Outlook category / Gmail label). Messages are fetched once per link; a lost access or a closed matter holds the link with a reason and is retried. Disconnect forgets the tokens and ends the links; nothing filed is removed. A background round every `MAIL_SYNC_INTERVAL_SECONDS`, and "Sync now". |
| Migration `20261016b` | `mail_connections`, `mail_folder_links`, `mail_synced_messages`, `integration_consents`. |
| `/api/connectors/*` | Only with `FEATURE_MAIL_SYNC=true`. Webhook and consent return are public (signature / one-time state). |
| Screens | Settings → Your mailboxes; Matter → Email → Mail folders filing here (link, sync now, unlink); Admin → Integrations → Microsoft 365 and Google Workspace. |

Checked against a real Nango on 16 October, in the browser: Settings → *Connect Outlook* → Nango's Connect UI
("Link Microsoft 365 Account") → *Connect* → Microsoft's own sign-in page. Stops there only because the app id is a
placeholder. **Not checked:** a real Microsoft or Google mailbox — that needs the firm's app registration and a test
mailbox (owner items I1, I2).

Found while checking, and fixed:

- **The self-hosted Connect UI called Nango's cloud.** Nango's connect link does not say where the server is, so the UI
  sent the session token to `api.nango.dev` (sign-in failed with "session expired", and the token left the firm's
  servers). Precentis now adds `apiURL=<NANGO_PUBLIC_URL>` to every link; with it, every call goes to the firm's own
  Nango and none to Nango's cloud (watched in the browser). A test fails if the link ever lacks it.
- **Nango refuses an empty or malformed `end_user_email` tag**, so a person with no address on file could not connect.
  The tag is sent only when it is a real address.
- **A Nango "no such connection" answer looked like a mailbox error.** It now says the mailbox must be connected again
  and marks the connection so.
- In production the browser must reach Nango's sign-in paths (`/connect/*`, `/oauth/*`, `/providers/*`,
  `/integrations`, the Connect UI); the dashboard stays closed behind the firm's proxy.

### Runbook: switching mailbox sync on

1. `openssl rand -base64 32` → `NANGO_ENCRYPTION_KEY` in `.env.nango`; set `NANGO_DASHBOARD_PASSWORD`. Start the profile.
2. Register the firm's app: Entra (Azure portal → App registrations; redirect URI = Nango's callback shown in its
   dashboard; delegated Graph permissions `offline_access User.Read Mail.ReadWrite`) and/or Google Cloud (Gmail API,
   scope `gmail.modify`).
3. In the Nango dashboard: add integrations `microsoft` and `google-mail` with those credentials; copy the environment's
   secret key and webhook signing key; set the webhook URL to `https://<host>/api/connectors/nango/webhook`.
4. Precentis `.env`: `FEATURE_MAIL_SYNC=true`, `NANGO_URL`, `NANGO_SECRET_KEY`, `NANGO_WEBHOOK_SECRET`, `MICROSOFT_CLIENT_ID`,
   `MICROSOFT_CONSENT_REDIRECT_URI`. Restart.
5. Admin → Integrations: make the Microsoft approval link and send it to the firm's Microsoft 365 administrator (below).

## Part C — the two things no vendor removes

### Blocker 1: the firm's IT administrator has to approve access

**Cannot be removed** — it is the firm's control, and law firms usually turn off "users may consent to apps". **Made a
one-step task with a record:**

- Microsoft: Admin → Integrations → *Make the approval link*. It is Microsoft's own admin-consent URL for the firm's
  app (`/v2.0/adminconsent`, scope `https://graph.microsoft.com/.default`, the firm's tenant when `OIDC_TENANT_ID` is
  set). The administrator opens it once, accepts, and Microsoft sends them back to
  `/api/connectors/microsoft/consent/callback`; the card then says *Approved*, with the tenant and the date. The state
  in the link is single-use; a replayed return changes nothing. Tested end to end against the callback.
- Google: there is no consent link to come back from. The card lists the three steps in the Google Admin console
  (API controls → App access control → trust the app) and records that it was done, by whom and when.
- People still connect their own mailbox afterwards (Settings → Your mailboxes); with the approval in place there is
  no consent screen for them beyond signing in.

### Blocker 2: the Outlook and Word add-ins

**Outlook: built, first slice.** *File to matter* button on a message you are reading (Outlook on the web, new
Outlook, classic desktop with the add-in platform):

- Signs in with the one-time ticket (A7): a Precentis page in an Office dialog, using the person's normal sign-in.
- Shows where the message is already filed (only matters the person can see) and offers matters, each with its
  reason: *same conversation filed here*, *N messages with these people filed here*, *you opened it recently*, *you are
  on the team*. Search by name, number or client. Suggestions are never applied by themselves.
- *File this email* sends the message's own MIME source (`getAsFileAsync`, Mailbox 1.14); the server files it like any
  email (once per matter, attachments beside it, matter access at that moment) and the message gets the *Filed in
  Precentis* category.
- Pages under `/ui/addin/` with their own policy: Office's script allowed, framed only by Office hosts, opener policy
  relaxed for the sign-in dialog. The main app is still never framed.
- Deploy: `python scripts/addin_manifest.py --host https://dms.firm.example > precentis-outlook.xml`; the Microsoft
  365 administrator uploads it (admin.microsoft.com → Settings → Integrated apps → Upload custom apps).
- **Not built yet:** send-and-file (needs event-based activation on send), saving an attachment as a new version of an
  existing document, filing several selected messages at once, the compose-mode pane. **Not tested in a real Outlook**
  — needs a Microsoft 365 tenant (owner item I1); the routes behind it are tested.

**Word: next.** The same sign-in and the same `/api/addin/` boundary are ready for it. Its first slice: open a
document from a matter, *Save as new version* (with the required note), the document number in the footer, and the
check-out shown while it is open. The old `word-addin/manifest.xml` points at a page that does not exist and should be
replaced by a generated one like Outlook's.

## Tests

- New: `tests/test_auth_hardening.py` (12), `tests/test_mail_connectors.py` (5, fake Nango, real filing),
  `tests/test_outlook_addin.py` (3).
- Changed on purpose: `test_oidc_sessions.py` clears identity links around each test; `test_security.py` uses the new
  hand-off and passes the two new secrets in its "safe" settings; `conftest.py` switches `MAIL_SYNC` on with the rest.

## Log

| Date | What happened |
|---|---|
| 2026-10-16 | Live check with a real Nango and a browser: three fixes (Connect UI pointed at the firm's Nango, email tag, "connect again"). Click-through test rows removed from the shared database. |
| 2026-10-16 | Part A built and committed (`f1940d7`). Part B built; Nango started locally and the client checked against it. Part C: consent flow, Outlook add-in (routes, task pane, sign-in dialog, manifest generator, icons). |
