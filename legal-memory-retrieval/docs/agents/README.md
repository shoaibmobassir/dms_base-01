# Building an agent on Precentis

Precentis gives an AI agent a law firm's work to read, under one lawyer's access, and a way to propose changes that a
lawyer approves. This page is the short version; the full reference is `docs/designs/agent-protocol.md` (protocol
`precentis.agent/1`) and `docs/plan/32a_context_api.md` (reading).

## Getting a key

The firm's administrator registers your agent (Admin → AI agents) and chooses what it may propose. A lawyer then connects
it for themselves (Settings → AI agents acting for you → Connect) and gives you the key, which is shown once. The key acts
as that lawyer and never as more. Send it as `X-Api-Key: prc_…` or `Authorization: Bearer prc_…`.

**Or sign people in (OAuth, where the firm switched it on).** For an AI client that signs a lawyer in through the firm's
identity provider: the firm registers a client for your agent (client id and secret) and the app id you use at its
identity provider; each lawyer allows your client once (Settings). Then exchange the lawyer's fresh ID token (under five
minutes old, each token once) for a 15-minute Precentis token — RFC 8693 token exchange:

```
POST /api/oauth/token            (HTTP Basic: client_id:client_secret)
grant_type=urn:ietf:params:oauth:grant-type:token-exchange
subject_token=<the ID token>&subject_token_type=urn:ietf:params:oauth:token-type:id_token
resource=https://<server>/api/mcp
```

**Or a desktop app (where the firm switched the desktop-client door on).** Authorization code + PKCE (S256) at
`/api/oauth/authorize`, with a client id the firm registered and an exact return address (https, or http on 127.0.0.1 /
[::1]). The lawyer signs in at the firm's identity provider and confirms; the code (60 s, once) goes to your return
address with `state` and `iss`. Redeem it with `grant_type=authorization_code` and your `code_verifier`; you get the
15-minute token and a refresh token that rotates on every use — never use one twice (a reused refresh token ends the
whole sign-in). The sign-in lasts at most 12 hours. Details: `docs/designs/agent-desktop-door.md`.

Discovery: `/.well-known/oauth-protected-resource` (and `/api/mcp` appended) and
`/.well-known/oauth-authorization-server`. A 401 from `/api/mcp` or `/api/agent/*` names the metadata in
`WWW-Authenticate`. Introspect and revoke at `/api/oauth/introspect` and `/api/oauth/revoke`. Token exchange issues no
refresh token (exchange again with a fresh ID token); only the desktop-client door above does. There is no self-registration.

## Five rules

**1. Read the manifest first.** `GET /api/agent/manifest` says who you act for, which kinds you may propose (each with a
JSON schema, who approves it, and whether it must cite sources), the firm's vocabularies (document types, deadline kinds,
reason codes) and your limits. Do not hard-code any of these; they differ per firm and per agent. Before proposing on a
matter, `GET /api/agent/matters/{matter}/workspace` says whether you may, and what is already there.

**2. Propose; never write.** Your key cannot change the record. `POST /api/agent/proposals` with a `kind`, a `matter`, a
`payload`, a one-line `summary`, your `rationale` and the `grounding` you relied on (document, version, passage, quote). A
lawyer approves it as is, edits it, sends it back with a reason, or rejects it. Check a payload first with
`POST /api/agent/proposals/validate`; it runs every check and stores nothing.

**3. Send an idempotency key.** Give each intended change an `idempotency_key` that stays the same when you retry. The same
key with the same request returns the first proposal (`replayed: true`), never a second one; the same key with a different
request is refused (`idempotency_conflict`). Keys never expire; use a new one for a new intention. The standard
`Idempotency-Key: "…"` header works too (reusing it for a different request is 422 `idempotency_key_reused`).

**4. Follow the event cursor.** `GET /api/agent/events?after=<n>` returns what changed on matters your lawyer can see,
oldest first, including how your own proposals were decided. Store `next_after` and pass it next time; start with
`after=now` to skip history. Gaps in the numbers are normal. Read the records themselves through `/api/context/*`.
`GET /api/agent/feedback` sums up how your proposals were decided and which fields lawyers changed.

**5. A suspended agent stops at once.** If the firm switches your agent off, every request answers 403 `agent_suspended`
(or 401 if your key was revoked). Stop, do not retry, and tell the person running you. A matter the firm has closed to AI
agents, or one outside your limits, does not exist for you (404, the same as a missing one).

## Errors and limits

Every refusal is `{"detail": {"code", "message", "field"?, "retry_after"?}}`. Act on `code`; show `message` to a person.
Send `Accept: application/problem+json` to get RFC 9457 problem documents instead (`type`, `title`, `status`, `detail`,
`instance`, plus `code`). `GET /api/agent/problems` lists every code.

Each agent has daily limits (UTC): requests, proposals, and proposals for any one person. The manifest shows the limits
and today's use. Past a limit you get 429 `daily_cap` with `Retry-After` until midnight UTC; 429 `rate_limited` means
too many proposals are already waiting.

## MCP

With MCP switched on, `POST /api/mcp` lists the context tools and one `propose_<kind>` tool per kind you may propose, plus
`get_manifest`, `get_matter_workspace`, `get_proposal`, `list_proposals`, `withdraw_proposal` and `list_events`.
Approving is never a tool. Every tool carries annotations (`readOnlyHint` and so on).

With protocol version `2025-11-25` (send `MCP-Protocol-Version`), a `propose_*` call may carry `"task": {}`: the answer is
a task whose id is the proposal's. Poll `tasks/get` (every 30 s) until a person decides: `completed` when approved and
made; `failed` when rejected, sent back, failed or expired (`tasks/result` says which, with `revisable: true` when you may
revise and propose again); `cancelled` when withdrawn (`tasks/cancel` withdraws it). `tasks/result` answers at once —
before a decision it is error `-32001`; keep polling.

## Provenance

Once a proposal is decided, the firm can export who supervised it: `GET /api/approvals/{id}/provenance` (W3C PROV-JSON,
or `format=html` for a printable record). It names your agent, the lawyer you acted for, the sources, each approval and
what was made — never the text itself.

## A worked example

`scripts/agents/chronology_agent.py` reads a matter through the API, finds dated events in its documents, and proposes
chronology entries citing the sentence each date came from, with one run id and an idempotency key per event.
