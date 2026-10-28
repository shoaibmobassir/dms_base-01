# Agent protocol — standards (plan 35, phase C)

Status: **v1.1 — revised after goldfish review** (security; standards and agent developer — record in §R, which
overrides anything above it) (28 Oct 2026). Extends `docs/designs/agent-protocol.md` (precentis.agent/1).
Order fixed by the owner: C1 errors + `Idempotency-Key` → C2 provenance → C3 daily caps → C4 MCP labels + tasks →
C5 OAuth resource server (R3) → C6 webhook signatures (R4) → C7 tracing spans.

Nothing here weakens a plan 34/35 invariant: agents propose, people approve; bounds are read per request; an agent is
never more than its person; a matter closed to agents is invisible; decisions are made by a signed-in person.

## C1. Errors (RFC 9457) and the `Idempotency-Key` header

**Problem.** Agent errors are `{"detail": {code, message, field?, retry_after?}}` — ours alone. Idempotency is a body
field only.

**Design.**
- *Content negotiation, no break.* A request with `Accept: application/problem+json` on `/api/agent/*` gets
  `Content-Type: application/problem+json` and `{type, title, status, detail, instance, code, field?, retry_after?}`:
  `type` = `/api/agent/problems#<code>` (a URI reference resolved against the server), `title` = a fixed short phrase
  per code, `detail` = the human message, `instance` = the request path, `code` = our stable code (extension member).
  Without that Accept header the /1 body is unchanged (the reviewer screen, the reference agent and builders rely on
  it). `GET /api/agent/problems` lists every code, its status and title. The manifest says both formats exist.
  `Retry-After` header stays on 429/503.
- *`Idempotency-Key` header* on `POST /api/agent/proposals` (draft-ietf-httpapi-idempotency-key-header). The value is
  a structured-field string; quotes are stripped; 1–200 visible ASCII characters. Body field and header both present
  and different → 422 `idempotency_mismatch`. Header only → used as the key. The stored key, replay and conflict logic
  are the ones plan 34 already has (scoped to agent + person). Reuse of the header with a different request → **422**
  `idempotency_conflict` (the draft's status); the body field keeps /1's **409** (documented).
- The approve/reject routes keep `row_version` compare-and-set: they are not retried blindly.

**Edge cases.** Accept with q-values / several types; `*/*` → /1 body; a 500 from FastAPI itself is not rewritten;
header with control characters → 422 `payload_invalid` field `Idempotency-Key`; empty header → treated as absent.

## C2. Provenance export per approval (W3C PROV-O, PROV-JSON serialisation)

**Problem.** "Who did what, for whom, from which sources" lives in proposal columns and audit JSON. ABA Formal Opinion
512 (supervision) and EU AI Act Art. 14 (human oversight) both ask that a firm can show the human decision.

**Design.** `GET /api/approvals/{id}/provenance` (same visibility as reading the proposal: someone who cannot see the
matter gets the same 404 as a missing proposal).
- `?format=prov` (default): PROV-JSON with prefixes `prov`, `xsd`, `precentis` (`urn:precentis:`).
  - Agents: `precentis:agent/<AGT>` (`prov:type` = `prov:SoftwareAgent`), the person it acted for, each approver,
    each as `prov:Person`; `actedOnBehalfOf` agent → person (with the proposal activity).
  - Activities: `precentis:proposal/<PROP>` (the agent proposing), `precentis:approval/<PROP>/<n>` for each approval
    (first and second), `precentis:apply/<PROP>` when the change was made. Times from the proposal record.
  - Entities: each cited source *version* (`precentis:version/<VER>` or `precentis:document/<DOC>` when no version), the
    proposal itself (`precentis:proposal-record/<PROP>`), and the created record (`precentis:note/…`,
    `precentis:deadline/…`, `precentis:event/…`, `precentis:document/…`) when applied.
  - Relations: `used` (proposal activity used each source), `wasGeneratedBy` (proposal record by the proposal activity;
    created record by the apply activity), `wasAssociatedWith` (proposal ↔ agent with `prov:hadPlan`-free role
    `precentis:proposer`; approval ↔ approver role `precentis:approver`), `wasDerivedFrom` (created record ← proposal
    record; created record ← each source), `wasAttributedTo` (created record → the approver who applied it),
    `wasInformedBy` (apply ← last approval).
  - Supervision attributes on approval activities: `precentis:attested`, `precentis:sourcesOpened`,
    `precentis:editedFields`, `precentis:note`.
- `?format=html`: a printable "supervision record" page (server-rendered, every value escaped, no scripts) with the
  same facts in words. The Approvals screen links to it for a decided proposal.
- Only ids, kinds, times and the decision are in the export — not the payload text or quotes (the record is often sent
  to a client or regulator; the content is read in the product under access rules). Titles of sources the requester
  can read are included; a source the requester cannot read is listed by id only as "a source you cannot open".
- An unapplied proposal (pending, rejected, sent back) also exports: it shows the proposal and decisions so far.

**Edge cases.** Applied with a document since trashed; deleted approver (member row persists); two approvals;
automatic approval (approval activity by the acting person, `precentis:automatic` true); cited item without version.

## C3. Daily cap per agent

**Problem.** One runaway agent can flood reviewers and the database; plan 34 only caps pending proposals.

**Design.**
- `agents.daily_proposals` (default 200, 1–5000) and `agents.daily_calls` (default 5000, 100–100000), set by a manager
  in the register (PATCH, row_version as today). The cap is per agent across every person it acts for.
- Calls: `agent_usage (firm_id, agent_id, day, calls)` incremented atomically (`INSERT … ON CONFLICT DO UPDATE …
  RETURNING calls`) in `runtime.bind` for every request made with that agent's key (context, MCP, agent routes).
  Over the cap → 429 `daily_cap` with `retry_after` = seconds until the next UTC midnight and `Retry-After`.
- Proposals: counted from `agent_proposals` created since UTC midnight for the agent (no second counter to drift);
  checked in `validate` and `create` (not on an idempotent replay). Over → 429 `daily_cap`.
- The manifest reports `limits.daily_calls`, `limits.daily_proposals`, and today's usage; the register shows usage.
- RLS on `agent_usage`; rows older than 90 days tidied by proposals housekeeping.

**Edge cases.** Cap lowered below today's usage → next call refused; concurrent increments (atomic upsert); replay not
counted as a proposal; the 429 still counts as a call (it was a request); a person's own session never counted.

## C4. MCP tool labels and proposals as long-running tasks

**Design (MCP 2025-11-25).**
- *Annotations* on every tool: `title`; reads `readOnlyHint: true, openWorldHint: false`; `propose_*`
  `readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: false`; `withdraw_proposal`
  `readOnlyHint: false, destructiveHint: true, idempotentHint: true`. Hints, not security (the spec says so too).
- *Tasks* (experimental in 2025-11-25): `initialize` for 2025-11-25 declares
  `capabilities.tasks = {list: {}, cancel: {}, requests: {tools: {call: {}}}}`; `propose_*` tools carry
  `execution.taskSupport = "optional"`; all others `"forbidden"`. A `tools/call` with `params.task` on a propose tool
  creates the proposal and returns `CreateTaskResult {task: {taskId = proposal id, status, statusMessage, createdAt,
  lastUpdatedAt, ttl, pollInterval}}`; on a forbidden tool → JSON-RPC -32601.
  - Status map: pending → `working` ("Waiting for <reviewer>'s decision" / "First approval given; waiting for a
    second lawyer"); applying → `working`; applied → `completed`; rejected, changes_requested, failed, expired →
    `failed` (statusMessage carries the reason code and note); withdrawn → `cancelled`. Not `input_required`: that
    means the *client* must answer, and here a person in the firm decides.
  - `ttl` = time until the proposal expires (ms), capped; `pollInterval` 30 000.
  - `tasks/get`, `tasks/list` (the agent's own proposals for this person, newest first, cursor = opaque offset), `tasks/cancel`
    (= withdraw; terminal → -32602), `tasks/result`: for a terminal task, the CallToolResult (completed:
    `isError: false`; failed/cancelled: `isError: true` with the reason). The spec says a non-terminal `tasks/result`
    blocks until terminal; a decision can take days and this server holds no connections, so it waits up to 20 s
    (re-reading the row) and then answers JSON-RPC `-32603` with `data = {taskId, status, pollInterval}` and the message
    "Not decided yet; poll tasks/get". **Documented deviation** from the experimental spec.
  - Task binding: tasks belong to (agent, person); any other key gets -32602 "not found" (spec: bind to the
    authorization context).
  - Result for completed: the proposal view in `structuredContent`, text line, `_meta["io.modelcontextprotocol/related-task"]`.

## C5. OAuth resource server (R3)

**Decided by the owner:** Precentis is an OAuth resource server, not a full sign-in server. Browser sign-in stays with
the firm's IdP. Precentis issues short-lived tokens with subject = lawyer and actor = agent (RFC 8693). Clients are
registered in advance; no self-registration. Headless agents keep scoped keys.

**Design.**
- *Registered clients.* A manager creates an OAuth client for a registered agent: `POST /api/agents/{id}/oauth-client`
  → `client_id` (`agc_…`) and `client_secret` (shown once; SHA-256 stored), optional `idp_client_ids` (the client's own
  id(s) at the firm's IdP, which may appear as the subject token's `aud`/`azp`). Table `agent_oauth_clients`
  (RLS by firm; the sign-in login may read it to find a client before the firm is known). Revoking a client revokes
  its live tokens. Retiring the agent revokes its clients.
- *Token endpoint* `POST /api/oauth/token` (form-encoded; RFC 6749 §5 errors: `invalid_request`, `invalid_client`
  (401 + `WWW-Authenticate: Basic`), `invalid_grant`, `unsupported_grant_type`, `invalid_target`, `invalid_scope`).
  Only `grant_type=urn:ietf:params:oauth:grant-type:token-exchange` (RFC 8693). Client authentication
  `client_secret_basic` or `client_secret_post`. `subject_token` = an ID token (or JWT access token) from **the
  firm's IdP**, `subject_token_type` = `…:id_token` or `…:jwt`. Checked: asymmetric signature from the IdP's JWKS,
  `iss` = the firm's issuer, `aud` contains the firm's Precentis client id or one of the client's `idp_client_ids`,
  `exp` in the future, `iat` not more than 10 minutes in the future, and the (issuer, subject) pair already linked to
  an active member of **the client's firm** (a person who has signed in to Precentis once; no linking or creating
  here). `actor_token` is not accepted (the authenticated client *is* the actor). `resource` (RFC 8707), if sent, must
  be this server's MCP or agent resource URL → else `invalid_target`. `scope`, if sent, must be `agent`.
- *Issued token:* an `api_keys` row with `kind = 'oauth'`, `scopes = {agent}`, `agent_id`, `member_id` = the lawyer,
  `oauth_client_id`, `expires_at` = now + 15 min (configurable 5–60), so every existing check applies unchanged
  (bounds, suspension, deactivation, firm suspension, path scope, audit `key_id`). Response: `access_token`,
  `issued_token_type = urn:ietf:params:oauth:token-type:access_token`, `token_type = Bearer`, `expires_in`,
  `scope = agent`. Audit `agent.token.issue` with `sub`, `act.sub`, client, expiry. No refresh tokens.
- *Introspection* `POST /api/oauth/introspect` (RFC 7662), client-authenticated: `{active, sub, act: {sub}, client_id,
  scope, exp, iat, aud, token_type}` for tokens issued to that client; otherwise `{active: false}`.
  *Revocation* `POST /api/oauth/revoke` (RFC 7009): 200 always; revokes only that client's token.
- *Metadata.* `GET /.well-known/oauth-protected-resource` and `/.well-known/oauth-protected-resource/api/mcp` (RFC 9728):
  `resource`, `authorization_servers: [<base>]`, `scopes_supported: ["agent"]`, `bearer_methods_supported: ["header"]`,
  `resource_name`. `GET /.well-known/oauth-authorization-server` (RFC 8414): `issuer`, `token_endpoint`,
  `introspection_endpoint`, `revocation_endpoint`, `grant_types_supported: [token-exchange]`,
  `token_endpoint_auth_methods_supported`, `scopes_supported`; **no** `registration_endpoint`, no
  `authorization_endpoint`.
- *401 challenge* on `/api/mcp` and `/api/agent/*`: `WWW-Authenticate: Bearer resource_metadata="<base>/.well-known/
  oauth-protected-resource/api/mcp", scope="agent"`.
- *Off by default:* `FEATURE_AGENT_OAUTH=false` → the token endpoints and metadata answer 404.
- *Not in this step (named):* an authorization-code front door for off-the-shelf desktop MCP clients that only speak
  authorization code + PKCE. It would make Precentis run a login redirect (federated to the IdP); that is a call for the
  owner because R3 said "not a full sign-in server".

**Edge cases.** Unknown/revoked client; wrong secret (constant-time compare; audit throttled like keys); HS256 or
`none` subject token; token from another firm's IdP; linked member deactivated; agent suspended between exchange and
use (bind refuses); token used after expiry (401); token revoked → 401; token on a non-agent path (403 scope);
client of firm A presenting a subject from firm B (invalid_grant).

## C6. Webhook signatures (R4, Standard Webhooks)

**Design.**
- Every delivery also carries `webhook-id` (= `msg_<delivery_id>`, the same on every retry and redelivery),
  `webhook-timestamp` (Unix seconds), `webhook-signature` = space-separated `v1,<base64 HMAC-SHA256(key, id + "." +
  timestamp + "." + body)>`. `key` = base64-decode of the secret after `whsec_` (standard alphabet); secrets made
  before this release used the URL-safe alphabet and are decoded with it — the endpoint view says
  `secret_format: "legacy"` and suggests replacing the secret so stock verifiers work. New secrets: `whsec_` +
  standard base64 of 32 random bytes.
- *Rotation:* replacing a secret keeps the old one for 24 hours (`previous_secret`, `previous_secret_until`); during
  that window `webhook-signature` carries two `v1,` signatures (new first).
- `X-Precentis-Signature` stays beside them for this released version (`WEBHOOKS_LEGACY_SIGNATURE=true` default); the
  release after drops it (logged in the design doc and changelog).
- A receiver helper `app.integrations.webhooks.verify(secrets, headers, body, now, seen)` (used by our tests and shown
  in the docs): rejects a timestamp more than 5 minutes from now either way, a repeated `webhook-id`, and a body that
  matches no signature; constant-time comparison. No signing library.
- The agent feed stays pull-only.

## C7. Tracing spans (OpenTelemetry GenAI conventions)

- The OpenTelemetry Python SDK is already a dependency (`opentelemetry-sdk`, Apache-2.0, used by
  `app/observability/tracing.py`); this step records its licence in `docs/legal/IP_ORIGIN_RECORD.md` first.
- Spans: MCP `tools/call` → `execute_tool <tool>` with `gen_ai.operation.name=execute_tool`, `gen_ai.tool.name`,
  `gen_ai.tool.type=function`, `gen_ai.agent.id`, `gen_ai.agent.name` (when an agent key), `mcp.method.name`;
  agent HTTP routes → `precentis.agent <operation>` with the same agent attributes and `precentis.proposal.id`; the
  decision routes → `precentis.approval <decision>`. Attributes carry ids only — never titles, quotes or payloads.
  Errors set span status and `error.type` = our code.

## Tests (per step)

Unit + API for each step, plus: problem+json contract; header/body idempotency matrix; provenance structure check
(every relation's ids are declared; required keys per relation; one export per applied proposal, both formats;
outsider 404); caps (calls and proposals, replay not counted, reset next day via a frozen clock); MCP annotations on
every tool; task lifecycle (create → working → approve → completed; withdraw → cancelled; reject → failed; other
key → not found; forbidden tool with task → -32601); OAuth with a test IdP key pair (happy path, each refusal above,
introspect, revoke, metadata, 401 challenge); webhook signatures against a fixed vector, rotation, verify helper
(old timestamp, replay, tamper); spans captured with an in-memory exporter.

## R. Goldfish review record (28 Oct 2026) — what changed

Two reviewers with no context read this note and the code: **S** = security, **D** = standards conformance and agent
developer. Every finding was taken unless the decision says otherwise.

| # | Finding | Decision |
|---|---|---|
| S1 | C5 lets a manager's client act for **any** linked lawyer: no consent from the lawyer, no per-agent off switch; skips `connect`'s checks | **Lawyer's grant required.** `agent_oauth_grants (client, member)` is created only by that lawyer (signed-in person, as with Connect), revocable by them (revoking also revokes their live tokens), and checked on every exchange. Same checks as `registry.connect`: active person, not a service account, the firm allows personal keys. |
| S2 / D10 | Audience rule lets tokens minted for someone else be redeemed (Precentis's own sign-in id; two clients claiming the same IdP app) | The subject token's `azp` (or `appid`; else a single-valued `aud`) must be one of **this** client's IdP app ids. A multi-valued `aud` without `azp` is refused. Precentis's own sign-in client id is never accepted. An IdP app id belongs to at most one client per issuer across all firms (`agent_oauth_idp_apps` primary key); setting them needs `auth.manage` and is audited. |
| S3 | Subject tokens replayable, no age limit | `iat` (or `auth_time`) no older than 5 minutes; a SHA-256 of each redeemed subject token kept until its `exp`; reuse refused (`invalid_grant`). |
| S4 | Anonymous JWKS-refetch lever; algorithm from the attacker's header; order of checks | Client authenticated **before** the subject token is parsed; forced JWKS refresh at most once a minute per issuer; the algorithm must be on an asymmetric allow-list and match the JWK's `kty` (and the JWK's `alg` when present); throttled per address and per client (`app.auth.throttle`). |
| S5 | `api_keys` reuse claims: kind check, rotate, firm context, fail-open load | Migration adds `kind = 'oauth'` and `oauth_client_id`; `keys.rotate` refuses `oauth` tokens; insert under the client's firm; `runtime.load` **refuses** a key whose `agent_id` is set but whose agent row is missing (no longer `Bounds(via_key=True)` with no agent); suspended agent or firm → `invalid_grant`. |
| S6 | Sign-in login reads all of `agent_oauth_clients` | Column grant to the sign-in login: `client_id, firm_id, secret_hash, revoked_at` only; constant-time compare. |
| S7 | Provenance leaks walled sources; free text in "ids only" export; HTML headers | Sources the requester cannot open: **a count only**, no ids. `note` dropped from PROV (a `precentis:hasNote` flag instead); edited field *names* stay (from a fixed schema). HTML served with `Content-Security-Policy: default-src 'none'`, `nosniff`. |
| S8 / D2 | `tasks/result` holding a thread 20 s; -32603 means internal error | **Answer at once.** Non-terminal → JSON-RPC `-32001` ("Not decided yet; poll tasks/get") with `data = {taskId, status, pollInterval}`. Documented deviation from "MUST block". |
| S9 | Cap shared across lawyers; count-then-insert race; failure mode | Also a per-(agent, person) proposal cap (`daily_proposals_per_person`, default 100). Count and insert under `pg_advisory_xact_lock` on the agent. A failed usage write refuses (503), never lets the call through. |
| S10 | Webhook rotation can't answer a leak; format guessed from characters; `msg_<delivery_id>` exposes a shared sequence | "Replace now, no overlap" option beside the 24-hour overlap; `secret_format` column (not guessed); `webhook-id` = a random id stored on the delivery (same on every retry). Encrypting endpoint secrets at rest with the key vault is **not** in this step (existing debt, needs a data migration) — logged as an open item. |
| S11 | Exceptions and query strings in spans | `record_exception=False`; status + `error.type` (our code) only; no URL attributes. |
| D1 | Task `ttl` = time to expiry lets the outcome vanish when it ends | `ttl` = (expiry − creation) + 30 days, from `createdAt`. |
| D3 | related-task `_meta` on every `tasks/result` | Added to completed, failed and cancelled results. |
| D4 | Version list order | `2025-11-25` appended (fallback stays `2025-06-18`); `tasks` capability and `execution` only when 2025-11-25 is negotiated. |
| D5 | Rejected vs sent back both `failed` | Failed result's `structuredContent` carries `{status, reason_code, revisable}`. |
| D6 | `idempotentHint: true` only with a key | `idempotentHint: false` on propose tools (the description says to send a key); `openWorldHint: false` on withdraw. Making the key required would break existing MCP agents. |
| D7 | RFC 8414 required members | `response_types_supported: []`; `introspection_/revocation_endpoint_auth_methods_supported`. |
| D8 | RFC 9728 resource must match | `/api/agent/*` challenges name the root metadata (`resource = <base>`); `/api/mcp` names the suffixed one; no `resource_metadata` while the token service is off. |
| D9 | RFC 7009/7662 client auth; `no-store`; `audience` | Unauthenticated introspect/revoke → 401 `invalid_client`; token responses `Cache-Control: no-store`; `audience` refused (`invalid_target`) unless it equals this server's resource; one token works for both resources (documented). |
| D11 | Idempotency-Key syntax/status | sf-string parsed per RFC 8941 §3.3.3 (bare token accepted as leniency); header reuse has its own code `idempotency_key_reused` (422) so one problem type has one status. "In progress" (409) cannot occur: the key is claimed by a unique index in the insert itself. |
| D12 | Relative `type`; `instance` | `type` absolute (`<PUBLIC_BASE_URL>/api/agent/problems#code`); `instance` = `urn:precentis:request:<request id>`. |
| D13 | PROV-JSON member names | Exact members used: `used {prov:activity, prov:entity, prov:time}`, `wasGeneratedBy {prov:entity, prov:activity, prov:time}`, `wasAssociatedWith {prov:activity, prov:agent, prov:role}`, `actedOnBehalfOf {prov:delegate, prov:responsible, prov:activity}`, `wasDerivedFrom {prov:generatedEntity, prov:usedEntity, prov:activity}`, `wasAttributedTo {prov:entity, prov:agent}`, `wasInformedBy {prov:informed, prov:informant}`; relation ids `_:rN`; typed `prov:type` values; `prov:startTime`. |
| D14 | Automatic approval shown as a human decision | Associated with `precentis:policy/<firm setting>` (a `prov:SoftwareAgent`, role `precentis:auto_approval`); the person appears only through `actedOnBehalfOf`. |
| D15 | Legacy secret re-encoding | Not adopted as "show it again" (secrets are shown once); legacy endpoints replace the secret using the overlap. |
| D16 | Server-side MCP span names | `tools/call <tool>`, kind SERVER, `mcp.method.name`, `mcp.protocol.version`, `jsonrpc.request.id`, plus `gen_ai.operation.name = execute_tool`, `gen_ai.tool.name`; conventions noted as in development. |

## As built (28 Oct 2026)

| Step | Code | Tests |
|---|---|---|
| C1 | `app/agents/problems.py`; handler in `app/api/main.py`; header in `agent_runtime.post_proposal`; `GET /api/agent/problems` | `tests/test_agent_standards.py` (C1 section) |
| C2 | `app/agents/provenance.py`; `GET /api/approvals/{id}/provenance[?format=html]`; Approvals → "Supervision record" | C2 section (structure checker `check_prov`) |
| C3 | migration `20261028c`; `runtime.count_call`, `runtime.usage_today`, `proposals._daily` (advisory lock); register PATCH; Admin → "Daily limits…" | C3 section |
| C4 | `app/agents/mcp_tools.py` (annotations, `execution`), `app/agents/mcp_tasks.py`, `app/api/routers/mcp.py` (`2025-11-25`, `tasks/*`) | C4 section |
| C5 | `app/agents/oauth.py`, `app/api/routers/agent_oauth.py`, client and grant routes under `/api/agents`; Admin → "Sign-in clients", Settings → allow/stop; `FEATURE_AGENT_OAUTH` | C5 section (test IdP key pair) |
| C6 | `app/integrations/webhooks.py` (`standard_signature`, `signing_keys`, `verify`, rotation); Admin → Integrations "Secret leaked…" | `tests/test_webhook_signatures.py` |
| C7 | `app/agents/telemetry.py`; spans in MCP, agent and decision routes | C7 section (in-memory exporter) |

New error codes: `idempotency_mismatch`, `idempotency_key_reused`, `daily_cap`, `usage_unavailable` (and `agent_not_found`
from an agent key whose agent row is missing).

Open, named:
- An authorisation-code front door (login redirect federated to the firm's IdP) for desktop MCP clients that speak only
  authorization code + PKCE — an owner decision, since R3 said "not a full sign-in server".
- Webhook endpoint secrets are stored as they were before (not encrypted at rest with the key vault) — existing debt.
- `X-Precentis-Signature` is dropped in the release after this one (`WEBHOOKS_LEGACY_SIGNATURE=false` then the code).
- Expired OAuth token rows stay in `api_keys` (hidden from key lists); a clean-up job is a follow-up.
- The OTel GenAI and MCP conventions are "development" status; span names follow them as of this date.

## References

RFC 9457; draft-ietf-httpapi-idempotency-key-header; W3C PROV-O and PROV-JSON; ABA Formal Opinion 512; EU AI Act
Art. 14; MCP specification 2025-11-25 (tools annotations, tasks, authorization); RFC 6749, 6750, 7009, 7662, 8414,
8693, 8707, 9728; Standard Webhooks specification; OpenTelemetry GenAI semantic conventions.
