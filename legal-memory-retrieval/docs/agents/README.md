# Building an agent on Precentis

Precentis gives an AI agent a law firm's work to read, under one lawyer's access, and a way to propose changes that a
lawyer approves. This page is the short version; the full reference is `docs/designs/agent-protocol.md` (protocol
`precentis.agent/1`) and `docs/plan/32a_context_api.md` (reading).

## Getting a key

The firm's administrator registers your agent (Admin → AI agents) and chooses what it may propose. A lawyer then connects
it for themselves (Settings → AI agents acting for you → Connect) and gives you the key, which is shown once. The key acts
as that lawyer and never as more. Send it as `X-Api-Key: prc_…` or `Authorization: Bearer prc_…`.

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
request is refused (`idempotency_conflict`). Keys never expire; use a new one for a new intention.

**4. Follow the event cursor.** `GET /api/agent/events?after=<n>` returns what changed on matters your lawyer can see,
oldest first, including how your own proposals were decided. Store `next_after` and pass it next time; start with
`after=now` to skip history. Gaps in the numbers are normal. Read the records themselves through `/api/context/*`.
`GET /api/agent/feedback` sums up how your proposals were decided and which fields lawyers changed.

**5. A suspended agent stops at once.** If the firm switches your agent off, every request answers 403 `agent_suspended`
(or 401 if your key was revoked). Stop, do not retry, and tell the person running you. A matter the firm has closed to AI
agents, or one outside your limits, does not exist for you (404, the same as a missing one).

## Errors

Every refusal is `{"detail": {"code", "message", "field"?, "retry_after"?}}`. Act on `code`; show `message` to a person.
429 `rate_limited` carries `Retry-After`. The list of codes is in the design, §13.

## MCP

With MCP switched on, `POST /api/mcp` lists the context tools and one `propose_<kind>` tool per kind you may propose, plus
`get_manifest`, `get_matter_workspace`, `get_proposal`, `list_proposals`, `withdraw_proposal` and `list_events`.
Approving is never a tool.

## A worked example

`scripts/agents/chronology_agent.py` reads a matter through the API, finds dated events in its documents, and proposes
chronology entries citing the sentence each date came from, with one run id and an idempotency key per event.
