# Plan 34 — firm authentication and provider consent

Date: 25 October 2026. Target: `legal-memory-retrieval` on `mvp-v1`. Planning document only; no auth or connector behavior is changed by this file. This builds on [plan 25](docs/plan/25_auth_orgs_permissions.md), the [auth operations runbook](docs/production-plan/09_auth_operations.md), and [plan 33](docs/plan/33_lawyer_mvp_acceptance.md).

## Outcome and boundary

A lawyer signs in to **one firm** with its Google Workspace or Microsoft Entra identity, receives a firm-bound session, and sees only the matters their DMS permissions allow. A firm administrator separately grants and scopes access to a document source. Signing in must never silently authorize Drive, SharePoint, OneDrive, Outlook or Gmail. Connector access belongs to a firm and an approved resource, not to the last employee who happened to log in.

Recommended release scope: production-grade Entra/Google **sign-in** and SharePoint/OneDrive **selected-resource document ingestion** first. Google Drive file-picker ingestion follows once its scope model is chosen. Outlook/Gmail mailbox ingestion is a separate opt-in release, not a side effect of either sign-in or document consent. Do not turn on `SOURCES_SYNC_ENABLED` for customers while only the fake connector and process-local queue fallback exist.

## What is already here

| Capability | Current evidence | Remaining work |
|---|---|---|
| Firm identity | `app/auth/oidc.py` has per-firm `firm_idp`, authorization code + PKCE, state, nonce, ID-token verification, and `(issuer, subject)` identity binding. `app/auth/public_firm.py` resolves domain/slug; `app/api/routers/auth_router.py` exposes login and callback. | Real Entra and Google test tenants; pin each firm's provider tenant/domain; harden provider configuration and lifecycle. |
| Local fallback | `app/auth/local.py` has per-firm password + TOTP, lockout, recovery, reset; `app/auth/sessions.py` has opaque, revocable sessions and CSRF. Twelve demo personas were reported verified in plan 33. | Govern fallback as break-glass, no shared human passwords in production; test complete recovery and administrator lockout handling. |
| Tenant boundary | `app/db/connection.py` has app/auth/system logins and sets `app.firm_id`; RLS and cross-firm tests exist. Production config requires both request and auth DB URLs. | Test with the actual production DB roles, not the owner; assert neither request role owns tables or bypasses RLS. |
| Provisioning | Firm/operator creation, roles, invitation, and the earlier SCIM design exist. | Decide whether directory sync is in this release; do not rely on plan 25's SCIM claims without checking the current mounted API after the plan-32 document-first cut. |
| Source access | `app/sources/` has a connector protocol, connection/token tables, fake connector, sync seam, and source file inventory. All source connection operations now require `integrations.manage`. | Real provider OAuth/consent, selected-resource grants, durable jobs, ACL reconciliation, operational UI. `app/sources/factory.py` raises for Google/Microsoft. |

Remaining hazards before connecting a real tenant: `app/sources/queue.py` falls back to process-local memory on Redis failure, which can lose a job when a worker exits. The source encryption key is a deployment setting; plan for a managed secret and rotation before storing customer refresh tokens.

## Decisions to lock before implementation

1. **Identity registration:** use a tenant-specific Entra issuer per firm and a Google OIDC configuration for each participating Workspace. Keep the existing per-firm IdP model for the MVP. A single multitenant SaaS registration can be considered later, but then issuer and `tid` validation must be designed explicitly; a token from `/common` is not sufficient proof of the intended firm.
2. **Provisioning:** operator-created first administrator, then invitation or directory provisioning; JIT sign-in remains read-only and off by default. Verified firm domains must be proved through a controlled DNS/admin process, not merely entered by a firm administrator.
3. **Password fallback:** recommend SSO as the normal production path; allow a small number of named, audited break-glass administrators with individual passwords, TOTP and recovery codes. Do not carry the demo seed's shared password into production.
4. **Microsoft source scope:** first choose approved SharePoint sites/libraries (and explicitly chosen OneDrive resources); no tenant-wide Files.Read.All shortcut. `Sites.Selected` or the narrower SelectedOperations scope requires an explicit resource grant after admin consent. Scope and grant are two distinct steps.
5. **Google Drive access model:** `drive.file` plus Picker supports user-selected files; it does **not** establish an unattended full-drive crawl. If firms require full Shared Drive ingestion, evaluate `drive.readonly`/metadata scopes, restricted-scope verification and the associated security assessment before promising it. Mail is separately scoped.
6. **Mail:** decide whether Outlook/Gmail ingestion is truly in MVP. Recommendation: no. If yes, create a separate connector grant and mailbox allowlist, with a separate threat model and acceptance gate.

## GCP project strategy

Use a dedicated Precentis Google Cloud project for Google identity and later Drive API configuration; do not attach the product's OAuth setup to either existing account project (`responsive-display-6mn89` or `gen-lang-client-0606717979`, the Gemini project). Keep development, staging and production OAuth clients separate, and use separate GCP projects per environment when those environments are provisioned. The repository's development callback is `http://localhost:8000/api/auth/callback`; production client setup must wait for the deployed HTTPS hostname so its redirect URI and consent-screen domains are correct. Keep billing unlinked and avoid enabling paid services as part of auth setup.

## Build sequence and exit criteria

### A. Prove and harden firm sign-in (no data connector yet)

- Extend `firm_idp` with provider kind and expected tenant/Workspace identity. For Entra, require a tenant-specific issuer and check `tid` against the firm configuration, not only the deployment-wide `OIDC_TENANT_ID`. For Google, require `email_verified` and validate the `hd` hosted-domain claim against the firm's verified Workspace domain; a matching email suffix alone is insufficient for Workspace affiliation. Keep immutable `(issuer, sub)` binding and refuse automatic relinking across firms.
- Make explicit firm slug and email-domain disagreement a hard error; define an invitation path for legitimate guest/alternate-domain users. Add verified-domain state and an operator-controlled proof process. A provider switch must be staged and tested before the old provider is removed, with an emergency admin recovery path.
- Restrict `firm_idp` discovery fetches to expected HTTPS issuers and safe destinations (no private-network/metadata-service SSRF); validate discovery issuer and authorization/token/JWKS endpoints. Pin an approved asymmetric signing algorithm set and key type. Store and rotate client secrets via the deployment's managed secret mechanism.
- Exercise callback state reuse/expiry, PKCE, nonce, issuer, audience, signature/JWKS rotation, tenant/domain mismatch, linked-account change, inactive/suspended firm, CSRF, session idle/absolute expiry and sign-out. Run these against real Entra and Google test tenants and in Chrome/WebKit, not only the fake IdP.
- Exit: one invited lawyer per firm signs in with Entra/Google; a wrong-tenant or wrong-domain account cannot, and a valid account from firm A cannot retrieve firm B's data via API, search, preview, share or background job.

### B. Lock down authorization and operations

- Source connection list/create/sync/files/disconnect routes now enforce `integrations.manage`. Extend the same check to new consent, scope-change and pause/revoke workflows; allow read-only status only to explicitly authorized operators. Authorize the target matter/resource, not just the connection ID. Keep `auth.manage` for login settings and `integrations.manage` for source grants; do not conflate them.
- In staging, provision `precentis_app` and `precentis_auth`, then run direct-SQL RLS and HTTP cross-firm tests. Verify the request role has no table ownership or `BYPASSRLS`; inspect connection-pool reset and worker firm context. Gate production startup on the correct roles, a shared throttle backend, and working audit/secret services rather than silently falling back to process-local controls.
- Record who approved an IdP change or source consent, old/new scopes, resource IDs, tenant, time, result, token rotation and revocation. Add a second approver or fresh administrator re-authentication for high-impact source grants and IdP replacement.
- Exit: another firm's administrator cannot create, see, operate or revoke this firm's connector, and revoking a member/session or suspending a firm takes effect across API and workers.

### C. Implement source authorization as a separate workflow

- Extend the existing `source_connections` model with provider tenant/Workspace ID, grant type (`application` or `delegated`), consent principal, requested/granted scopes, status, expiry, encrypted token reference, last validation and revoked timestamp. Store selected sites/drives/mailboxes and matter mappings in normalized rows, not an opaque `config` blob. One-time consent state + PKCE must be bound to firm, initiating admin, intended provider, redirect URI and requested resources.
- UI: Admin → Connections → choose provider → see exact permissions → provider admin consent → enumerate only granted resources → select sites/drives/folders → map to matter/client → review ambiguous files → start initial crawl → monitor sync/re-auth/revoke. Show a connection as `needs_reauth` or `needs_grant` rather than treating a successful login as access.
- Encrypt refresh tokens with a managed KMS/Key Vault envelope key; never return them to the browser or log them. Refresh under a per-connection lock, rotate on provider response, test revocation, and wipe or disable on disconnect. Deny a connection whose stored firm/provider tenant does not match the job.
- Exit: consent grants access only to the selected resource, a revoked grant blocks new sync/search publication, and browser closure does not stop the server-owned job.

### D. Microsoft document connector first

- Register a separate Microsoft connector application from the sign-in application. Use tenant-specific admin consent, Selected permissions plus explicit site/library grants; persist the provider tenant ID and grant IDs. Implement the Graph connector in `app/sources/connectors/` and wire it through `factory.py` only behind a feature flag.
- Initial inventory, then per-drive Graph delta cursors. Use provider item ID + revision/eTag as the idempotency key. Reconcile permission changes and removals before a changed item can appear in search; retain the original and audit a source deletion rather than silently destroying a DMS record. Handle throttling/`Retry-After`, expired delta cursors, grant loss and tenant disconnect.
- Exit: a staged firm can ingest one approved site into one matter; an unapproved site is invisible; change, rename, delete, permission revoke and retry produce one correct document/version history and no access leak.

### E. Google Drive, then optional mail

- For selected-file ingestion, use Google OAuth consent and `drive.file` with Picker. For full firm/Shared Drive crawl, use only after the scope/verification decision in §Decisions; capture separate change tokens for the user and each Shared Drive and account for inherited-permission changes. Google OAuth tokens and the sign-in ID token serve different purposes.
- Outlook (if approved): separate mailbox grant and explicit allowlist; use Exchange Online application RBAC for resource-scoped application access, avoiding additive tenant-wide mail grants. Gmail (if approved): separately assess restricted `gmail.readonly` and verification/security-assessment obligations. Neither mail connector should be enabled by a document-source grant.
- Exit: two live test tenants per provider, with positive and negative consent/resource cases, token expiry/revoke, provider outage, permission changes, and complete audit records.

### F. Durable ingestion and release gate

- Replace the source Redis-list/process-local fallback with persisted per-file jobs or an acknowledged queue; leases, heartbeat, retry/backoff, dead letter, replay and per-firm/provider concurrency. Store original, scan, render, extract/OCR, classify/map, version, index and apply ACL before publication. The existing upload worker is a starting point, not proof that source sync is durable.
- Run the full backend suite and all browser projects on an isolated two-firm database; add live-provider contract tests in dedicated Entra/Google staging tenants. Test roles (admin, lawyer, read-only, Risk), lost access, cross-firm leakage, closed browser, worker kill/restart, consent revoke and re-link. Block rollout on any leak, missing audit event, unscanned indexed file or lost job.
- Roll out to one pilot firm and one selected resource, then broaden by feature flag. Measure sign-in success/failure, consent completion, token refresh, queue age, time to searchable, permission lag and re-auth needs; document rollback and disconnect procedures.

## Inputs the owner/platform team must provide

- HTTPS production/staging domain and redirect addresses; verified firm domains; Entra and Google test tenants with a cooperating administrator and test users.
- Decide selected files versus full Shared Drive crawl, and whether mail is in this release. Name approved SharePoint sites/libraries and any mailbox allowlist. Obtain the firm's consent authority and retention/legal review.
- Managed Postgres with separate owner/app/auth credentials, secrets/KMS, shared rate limiter, object store, durable worker deployment, converter/OCR/malware services, outgoing mail and monitoring.

## Provider references checked for this plan

- [Microsoft Entra multitenant issuer validation](https://learn.microsoft.com/en-us/entra/identity-platform/howto-convert-app-to-be-multi-tenant); [Microsoft Graph Selected permissions](https://learn.microsoft.com/en-us/graph/permissions-selected-overview); [driveItem delta](https://learn.microsoft.com/en-us/graph/api/driveitem-delta?view=graph-rest-1.0); [Exchange application RBAC](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac).
- [Google OIDC and hosted-domain validation](https://developers.google.com/identity/openid-connect/openid-connect); [Drive scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth); [Shared Drive changes](https://developers.google.com/workspace/drive/api/guides/about-changes); [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes).
