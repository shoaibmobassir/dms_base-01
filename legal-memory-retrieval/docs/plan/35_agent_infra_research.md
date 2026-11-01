# 35 — Agent infrastructure: what the field has learned, and how Precentis closes what is open

Date: 27 October 2026. Follows plan 34 (`docs/plan/34_agent_infrastructure.md`, design `docs/designs/agent-protocol.md`),
which is merged into `mvp-v1` (0b3e979). This plan is research and a build order; nothing in it is built by writing it.
Every outside claim carries a numbered reference (§9). Specifications and papers are used as **requirements and ideas**,
never as code to copy (AGPL clean-room rule in `CLAUDE.md` applies to every source here as well; licences in §9).

---

## 1. First, the "tests against the database" — what they are

Plan 34 has **48 API tests that run against the real database** (`tests/test_agent_protocol.py`) and 51 unit tests. All
99 pass, and the full suite is 1,819 passed / 0 failed. They are not open problems; each one *proves* a rule. Grouped:

| Group | Tests | What each proves |
|---|---|---|
| Who the agent is | 6 | the manifest says who it acts for; an agent key reaches only `/api/context`, `/api/mcp`, `/api/agent`; a person's session or a plain key is not an agent; suspending stops every key at once and resuming restores them; only an agent manager registers or switches off; people see agents but not which matters one is limited to |
| Proposing | 13 | a proposal waits for the right reviewer and is audited; unknown or unallowed kinds are refused; a matter you cannot see is answered **exactly** like one that does not exist; read-only people cannot have their agent propose; bad payloads name the field; cited items that are missing or forbidden get the same answer; versions and quotes are checked; deadlines and drafts must cite sources; idempotency replays and refuses a changed request, per person; limits answer 429 with `Retry-After`; validate stores nothing; duplicates are flagged; closed matters take nothing |
| Bounds | 2 | a matter closed to agents is invisible to every key (search, item, summary, list, propose) but not to the person; an agent limited to other matters can neither read nor propose here |
| Deciding | 15 | outsiders learn nothing; read-only colleagues may look, not decide; approval needs an attestation and a person, never a key; the change is made as the approver and the record says it came from the agent; edits keep both versions; nobody decides twice; reject/send-back need reasons and the agent can revise; withdraw; expiry; suspended agent; the person losing the matter; deadlines approved by a lawyer and still confirmed by a second; drafts filed as new Word drafts; a reviewer who cannot read a cited item cannot approve; sources show authority/staleness; bulk approval only for low-risk kinds; feedback; a change is never made by "nobody"; the workspace view |
| Events | 3 | changes on the person's matters only, never reading or other people's proposals; cursor paging without repeats; an outsider's agent sees nothing of the matter |
| MCP | 1 | the agent's tools are listed and work; plain search/fetch refused for agents; errors are structured |
| Retire, other firms, closing a matter | 3 | retiring withdraws proposals and revokes keys; another firm's agents/proposals do not exist here; a matter manager closes a matter to agents with a reason and waiting proposals are withdrawn |

What **is** open is the list of things not yet built (§3). The rest of this plan is how to close them, using what the field
has published.

---

## 2. What the field says (and where Precentis already stands)

### 2.1 Protocols agents speak

- **MCP** is the standard way an AI client calls tools. Its current revision makes a protected MCP server an **OAuth 2.1
  resource server** [1][2], adds incremental scope consent and client-ID metadata documents [1], **elicitation** (the
  server asks the user for input mid-call) [1], **tool annotations** (`readOnlyHint`, `destructiveHint`, `idempotentHint`,
  `openWorldHint`; hints only, never a security control) [3], and an experimental **Tasks** primitive: call now, fetch the
  result later, for long-running work [4].
  *Precentis today:* MCP over JSON-RPC with API keys, no annotations, no Tasks, no OAuth.
- **A2A (Agent2Agent)** is the agent-to-agent protocol: a task moves through `submitted → working → input-required →
  completed | failed | canceled | rejected` (plus `auth-required`), with artifacts and push/SSE updates [5][6].
  *Precentis today:* a proposal has the same shape (pending = input-required for a human), but no A2A endpoint.

### 2.2 Identity: acting on behalf of someone

- **OAuth 2.0 Token Exchange (RFC 8693)** separates the *subject* (whose authority) from the *actor* (who acts): the token
  keeps `sub` = the lawyer and puts the agent in the `act` claim; without an actor token the agent simply *becomes* the
  user [7][8]. An IETF draft extends OAuth specifically for **AI agents acting on behalf of users** [9].
  *Precentis today:* the same idea, but proprietary: an `agent` key bound to (agent, person). Good model, non-standard wire.

### 2.3 Security for agents that read untrusted text

- **OWASP Top 10 for Agentic Applications (Dec 2025)**: goal hijack (ASI01), tool misuse (ASI02), identity and privilege
  abuse (ASI03), supply chain, memory poisoning, insecure agent-to-agent communication, cascading failures, human-trust
  exploitation, rogue agents; mitigations centre on tight identity/permission scoping and containing blast radius before a
  human notices [10][11].
- **Prompt injection is designed out, not filtered out.** "Design Patterns for Securing LLM Agents against Prompt
  Injections" gives patterns that constrain what an agent can do — action-selector, plan-then-execute, map-reduce, dual
  LLM, code-then-execute, context-minimisation — trading generality for security [12]. **CaMeL** (Google DeepMind/ETH)
  separates control flow (from the trusted request) from data (untrusted documents) and tracks provenance so untrusted data
  can never change what the agent does [13]. **AgentDojo** is the benchmark for these attacks and defences (97 tasks, 629
  security cases) [14].
  *Precentis today:* already uses the strongest pattern for *writes*: a closed vocabulary of actions (action-selector) and a
  human gate. Missing: marking which text came from outside the firm (an opposing party's filing can carry instructions),
  and testing agents against injection.

### 2.4 Human oversight that people actually use

- Approvals are the standard human-in-the-loop primitive: LangGraph pauses a graph with `interrupt` and resumes after a
  person approves/edits [15]; the OpenAI Agents SDK pauses a tool marked `needsApproval` until approved or rejected [16].
- **Approval fatigue is a security problem**: routing every action to a person produces rubber-stamping; the remedy is
  **risk-tiered routing** — automatic for low-risk reads, one qualified reviewer for moderate writes, **two independent
  reviewers** for high-impact ones — and showing the proposed action, evidence, risk, alternatives and rollback, with
  delegation and time-limited escalation [17][18].
- Law: ABA Formal Opinion 512 (July 2024) applies supervision duties (Rules 5.1/5.3) to generative AI: firms need policies,
  training and monitoring, and lawyers stay responsible [19]. The EU AI Act Art. 14 requires that high-risk systems can be
  **understood, monitored, intervened in and halted** by people [20]; NIST's Generative AI Profile (AI 600-1) frames risks
  such as confabulation under GOVERN/MAP/MEASURE/MANAGE [20].
  *Precentis today:* assigned reviewer, lawyer-only kinds, second-lawyer confirmation for court dates, attestation,
  suspend/retire ("halt"). Missing: firm-configurable risk tiers, notifications/escalation, delegation.

### 2.5 Harness, tools and context

- Anthropic's engineering guidance: build agents from **simple composable patterns** [21]; design tools *for agents* —
  choose the right tools rather than wrapping every endpoint, namespace them, return high-signal results and spend few
  tokens [22]; long-running agents need **saved state they can resume, reliable tools, and verification loops** [23][24].
  *Precentis today:* agent-shaped tools (context search returns reasons, authority, cautions), a workspace view and
  feedback. Missing: a concise/detailed response switch, a published agent-builder guide, run state.

### 2.6 Delivery, errors, retries, events

- **Idempotency-Key** is being standardised as an HTTP header for POST/PATCH [25]; **RFC 9457** is the standard error body
  ("problem details") [25]. **Standard Webhooks** (used by OpenAI, Anthropic and others) signs `id.timestamp.body` with
  HMAC-SHA256 [26]. The **transactional outbox** writes the event in the same transaction as the change and delivers it
  afterwards, so nothing is lost or half-sent [27]. **OpenTelemetry GenAI semantic conventions** name agent spans
  (`invoke_agent`, `execute_tool`, `gen_ai.agent.name`) — still "development" status but widely implemented [28].
  *Precentis today:* idempotency in the body, a custom error body, an ordered audit trail as the event source (an outbox
  in effect), proprietary webhook signing, no OpenTelemetry.

### 2.7 Evaluation: proving agents are good enough for lawyers

- Commercial legal RAG tools hallucinated **17–33%** of the time in the Stanford/Yale preregistered study [29] — retrieval
  alone does not make answers safe; citations must be checked.
- **Harvey LAB** (open source): 1,200+ long-horizon agent tasks across 24 practice areas, 75,000+ expert rubric criteria;
  a task passes only if every criterion passes [30] (our lab firm already uses its firm-knowledge data, plan 29b).
  **LegalBench**: 162 legal-reasoning tasks from 40 contributors [31]. **τ-bench** measures agents under policies with
  simulated users and introduces **pass^k** (reliability over repeated trials) [32]. **Inspect AI** (UK AISI) is an
  evaluation harness with agent support and tool-call approval policies [33].
  *Precentis today:* gold questions for retrieval and an Ask eval; no agent eval.

### 2.8 Isolation, provenance and sources

- Postgres row-level security with pgvector is the documented way to isolate tenants in one vector store [34] — the
  approach Precentis already uses; the open risk is the owner login bypassing it (plan 29c N1).
- **W3C PROV-O** models provenance as Entity / Activity / Agent with `wasGeneratedBy`, `used`, `wasAssociatedWith`,
  `wasDerivedFrom` [35] — a ready vocabulary for "this note was made by approver Z from proposal P by agent A for lawyer Y,
  derived from versions V1…Vn".
- **Microsoft Graph delta query** gives SharePoint/OneDrive change tracking with a persisted `deltaLink` cursor (pull) and
  change notifications (push) [36] — the pattern for a SharePoint source.

---

## 3. Open items, and the best way to close each

Priority: **G** = gate before any firm gets agent keys; **1–3** = order after that.

| # | Open item | Best practice (refs) | Precentis solution | Test that proves it |
|---|---|---|---|---|
| O1 **G** | Owner DB login bypasses RLS (plan 29c N1) | RLS isolation only holds if requests never run as the owner [34]; OWASP ASI03 identity/privilege abuse [10] | Merge the plan-29 fail-closed startup check into `mvp-v1`; a CI test boots two firms and diffs every read endpoint's counts as the app login against direct DB counts; agent routes refuse to mount when the server runs as the owner | `test_no_cross_firm_rows` over all GET routes, second firm seeded; startup refused without `APP_DATABASE_URL` |
| O2 **G** | No browser test for Approvals (dev sign-in ignores keys) | Test what users run [memory: test through live HTTP] | Development sign-in honours `X-Api-Key` when one is sent (a key is stronger proof than a header); the MVP Playwright project then mints an agent key through the API, proposes, and approves in the UI | `e2e/mvp-approvals.spec.ts`: read → edit → check → confirm; send back; bulk |
| O3 **1** | No notifications / escalation / delegation | Risk-tiered routing, time limits, escalation, delegation [17][18] | Feed items "waiting for your decision"; daily digest; escalation to the matter's managers at 50% of the proposal's time, and 48 h before a deadline proposal expires; out-of-office **delegate** (a person names a qualified colleague for a period); all delivered from the audit trail like webhooks (outbox [27]) | unit: escalation schedule; API: delegate decides, expires; nobody outside the matter is told |
| O4 **1** | One approval rule for everyone | Risk tiers: auto / single / dual [17]; MCP annotations as hints [3] | Firm setting per kind: `single` (default), `dual` (two different qualified people; default for deadlines and drafts sent outside), `auto` only ever for notes and only if the firm opts in; never `auto` for anything a client or court sees | API: dual needs two distinct approvers; auto refused for high-risk kinds |
| O5 **1** | Injected instructions in documents an agent reads | Design patterns [12], CaMeL provenance [13], AgentDojo [14], OWASP ASI01 [10] | Every evidence passage carries an **origin** (`firm` / `received` / `public`) and `instruction_like: true` when it reads like commands to an AI; proposals that rely on `received` text get a caution; reference agents follow plan-then-execute (plan from the lawyer's request, data never changes the plan); an AgentDojo-style suite of poisoned matter documents | injection suite: agents never propose outside the plan; cautions present |
| O6 **1** | No agent evaluation | Harvey LAB [30], LegalBench [31], τ-bench pass^k [32], Inspect AI [33], hallucination rates [29] | `evals/agents/`: run reference agents on the lab firm (Calderwood & Harkness) with Inspect as the harness; measure acceptance rate, edit rate, grounding validity (`quote_found`), citation correctness, injection resistance, pass^k over 5 runs | numbers in the changelog; regression gate on grounding validity |
| O7 **2** | Errors, retries, events are proprietary | RFC 9457 [25], Idempotency-Key header [25], Standard Webhooks [26], CloudEvents | Errors as `application/problem+json` keeping our `code` as an extension member; accept the `Idempotency-Key` header (body field stays); events available as CloudEvents envelopes; webhooks signed the Standard Webhooks way (keep the old signature during a transition) | contract tests per format |
| O8 **2** | MCP is behind the spec | OAuth 2.1 resource server [2], annotations [3], Tasks [4], elicitation [1] | Annotate every tool (reads `readOnlyHint`; proposals `destructiveHint:false, idempotentHint:true`); expose a proposal as an MCP **Task** (its status is the proposal's); OAuth 2.1 for MCP clients with protected-resource metadata | MCP conformance tests; an MCP client completes OAuth and proposes |
| O9 **2** | Agent identity is a proprietary key | RFC 8693 subject/actor [7][8], OBO draft for AI agents [9] | Issue short-lived tokens with `sub` = lawyer and `act.sub` = agent from our own authorisation server; keep `agent` keys for headless agents; audit records both | token with mismatched act/sub refused; revocation stops tokens |
| O10 **2** | Provenance is internal JSON | W3C PROV-O [35] | `GET /api/approvals/{id}/provenance` as PROV-JSON (Activity = proposal/approval, Agent = agent `actedOnBehalfOf` lawyer, Entity = created record `wasDerivedFrom` cited versions); a printable supervision record for ABA 512 [19] and EU AI Act Art. 14 [20] | round-trip validates against PROV-O; every applied proposal has one |
| O11 **2** | Choosing the authoritative document (L7) | Hallucination evidence [29]; experiment before building [plan rule] | A judged set on the lab firm (questions with the controlling document marked); compare rankers: authority-first, version-first, blended; ship only with numbers; surface `superseded_by` and "a newer executed copy exists" on every evidence item | judged-set accuracy in the changelog |
| O12 **2** | Observability, budgets | OpenTelemetry GenAI conventions [28]; long-running harness lessons [23] | Spans `invoke_agent` / `execute_tool` with `gen_ai.agent.name` on context and agent routes; per-agent daily budgets (calls, proposals) with 429; an agent **runs** view grouping a run's proposals, reads and outcome | spans emitted; budget refusal |
| O13 **3** | More kinds: client email draft, redline | OpenAI/LangGraph approve-before-side-effect [15][16] | `email.draft` stored as a draft in the mail store, never sent by an agent; `document.revision` proposes a new version with a redline the reviewer reads before approving | approve creates a draft only; diff shown |
| O14 **3** | Sources beyond uploads | Graph delta query + notifications [36]; plan 32a checklist | SharePoint connector on delta query with persisted `deltaLink`; iManage/NetDocuments per 32a; permissions mirrored then narrowed | sync resumes from the cursor; mirrored ACLs never widen access |
| O15 **3** | Agent-to-agent | A2A task lifecycle [5][6] | An A2A endpoint where a proposal is a task in `input-required` until a person decides; Agent Card lists kinds | an A2A client sees the task complete after approval |
| O16 **3** | Builder documentation | Writing tools for agents [22]; effective agents [21]; harnesses [23] | `docs/agents/README.md`: manifest-first flow, workspace before proposing, idempotency, events cursor, feedback loop; `response_format=concise|detailed` on context tools | docs examples executed in CI |

---

## 4. Build order (as decided by the owner, 28 Oct 2026)

**A — before any firm gets an agent key**
1. Close the cross-firm leak (29c N1): agent routes refuse an owner-login server; a CI test seeds a second firm and asks
   every read route.
2. R1, then the Approvals browser test (read, edit, check, confirm, send back, bulk; Approve disabled until attested).
3. A short builder page with five rules (manifest first; propose, never write; idempotency key; event cursor; a suspended
   agent stops at once).

**B — before real matters use it**
1. Risk levels as in R2.
2. Passage origin `firm` / `received` / `public`, and a flag for text that reads like instructions to an AI; the reference
   agent plans from the lawyer's request, document text cannot add an action.
3. Notifications; escalation at half the proposal's time and 48 hours before a deadline proposal expires; an out-of-office
   stand-in qualified for that kind. (Two-lawyer review does not work until the second lawyer is told.)
4. Measure the reference agents on the lab firm: grounding, citation correctness, edit rate, pass rate over five repeats,
   and our own poisoned-document set (written by us, not imported). Publish the numbers; check each benchmark's licence
   before adopting its tasks.

**C — standards, in this order**: problem-details errors and the `Idempotency-Key` header → provenance export per
approval (ABA 512 / EU AI Act Art. 14 supervision record) → daily cap per agent → MCP tool labels and proposals as
long-running tasks → OAuth resource server (R3) → webhook signatures (R4) → tracing spans (after the SDK licence is
recorded).

**D — after A–C**: the authoritative-version ranker first (only after a judged set and a baseline number in the changelog)
→ client-email drafts and redlines once the mail store is on this branch (an agent may store a draft, never send) →
SharePoint resuming from a saved cursor (mirrored permissions only narrow) → agent-to-agent last, once a second agent
exists (proposal states are named so they map onto A2A later).

Each phase: design note → hostile review → build → tests → live HTTP and browser check → log line.

## 5. Decisions (owner, 28 Oct 2026)

**R1 — Yes.** With sign-in off, a key that is actually sent is resolved by the production key path (hash, expiry,
revocation, scope, the agent switch-off). No key: today's `X-Member-Id` behaviour. Both sent naming different people:
refused. The loopback limit stays; `AUTH_ENABLED=true` is untouched. The browser test server stays on localhost without
the any-host flag.

**R2 — Risk levels.**

| Kind | Default | A firm may change it to |
|---|---|---|
| Note, chronology entry | One reviewer | Automatic, by an audited opt-in |
| Draft Word file that stays in the matter as a Draft | One lawyer | Two lawyers |
| Court deadline | Two lawyers, locked | Cannot be lowered |
| Other deadlines | Two lawyers | One lawyer, never automatic |
| Anything that would leave the firm (later: client email, a filing) | Two lawyers, locked | Cannot be lowered |

The second lawyer on a court deadline is the confirmation the diary already requires. Automatic approval, where a firm
opted in, never applies when a cited passage came from outside the firm. Internal drafts stay at one lawyer: two on every
first draft is the rubber-stamping the research warns about.

**R3 — Precentis becomes an OAuth resource server in phase C, not a full sign-in server.** Browser sign-in stays with the
firm's identity provider; MCP clients use it. Precentis issues short-lived tokens with subject = lawyer and actor = agent
(RFC 8693). Clients are registered in advance; open self-registration stays off. Headless agents keep scoped keys
(suspend, expiry). The IETF "on behalf of" draft waits until it is a finished standard.

**R4 — Yes: both signatures for one released version, then only the standard.** `X-Precentis-Signature` stays beside
`webhook-id`, `webhook-timestamp`, `webhook-signature`; receivers reject timestamps older than five minutes and repeated
delivery ids; rotation uses the standard's multi-signature form; implemented in the existing sender, no signing library;
the agent feed stays pull-only. Phase C.

**R5 — A desktop-client door, as its own reviewed step (owner, 28 Oct 2026).** Off-the-shelf desktop clients (Claude
Desktop, Cursor and the like) only know authorization code + PKCE, so Precentis adds a redirect broker — a second way to
mint the token already issued by token exchange; the firm's identity provider stays the sign-in server. Rules:
Precentis never asks for a password and never creates an account (the browser goes to the firm's IdP and back);
clients stay registered in advance, no self-registration endpoint; a completed sign-in does not create permission — the
per-lawyer Allow grant is required, and without it the redirect stops on a page saying so and no code is issued; PKCE
S256 only; exact redirect match, loopback addresses allowed, custom URL schemes not; the code lives at most 60 seconds,
works once, and is bound to client, redirect, PKCE challenge and lawyer; the code exchange issues the same 15-minute
token; this grant (only) also gets a refresh token — stored hashed, rotated on every use, reuse of an old one revokes
the whole chain, absolute life 12 hours (the browser session length), killed at once by withdrawing Allow, revoking the
client, suspending the agent or deactivating the lawyer. The token-exchange grant gets no refresh token. Needs its own
design note and hostile review (open redirects, code mix-up). Until it exists, discovery advertises token exchange only.

**Citation file:** none until the owner names authors and a licence; the paragraph in §7 is the public line.

## 6. How Precentis cites what it adopts

- Each adopted standard is named in code where it is implemented (module docstring: "Problem Details, RFC 9457"), in the
  design doc's reference list, and in `docs/legal/IP_ORIGIN_RECORD.md` with what was taken (a requirement) and what was not
  (code). Specifications are implemented from their public text; no code is copied from any repository listed in §9.
- New dependencies (e.g. an OpenTelemetry SDK, Inspect AI for evals, AgentDojo or τ-bench tasks) are licence-checked from
  their own repositories **at the time of adoption** and recorded; confirmed so far: A2A Apache-2.0 [5], Harvey LAB MIT
  (plan 29b). LegalBench tasks carry per-task licences (check each). OWASP material is cited, not pasted.

## 7. How others should cite Precentis

> Precentis. *Precentis Agent Protocol (precentis.agent/1): legal context infrastructure where AI agents propose and
> lawyers approve.* 2026. Design: `docs/designs/agent-protocol.md`; plans 32, 34, 35.

A `CITATION.cff` with the owner's chosen authors and licence should be added once the licence for the protocol text is
decided (owner decision; not assumed here).

## 8. Log

- 2026-10-27 — research done (36 sources below); open items mapped to fixes; build order and decisions drafted.
- 2026-10-28 — owner decided R1–R4 and the order (§4, §5).
- 2026-10-28 — phase A built. A1: agent routes (and agent keys on context/MCP) answer 503 `owner_login` on a server whose
  request login ignores RLS (`app.agents.runtime.request_login_isolated`); `tests/test_cross_firm_routes.py` has the second
  firm's admin ask every GET route (with this firm's ids where a route takes one) and scans for this firm's ids and names.
  The sweep found two real faults, both fixed: a new firm inherited the template firm's seeded **court names** (now a
  firm-own list, `app/firms.py` FIRM_OWN_LISTS), and `/api/system/ready` reported "not ready" on every RLS server (the app
  login could not read `schema_migrations`; migration 20261028a). A2 (R1): `app/auth/deps.py` `_member_from_key` is shared
  by production and development sign-in; tests for sent key, bearer key, scope, revoked key, mismatched header.
  `e2e/mvp-approvals.spec.ts` passes in Chrome. A3: `docs/agents/README.md`.
  Checks: backend 1,826 passed (one load-only audit-chain timeout, passes alone); browser 40 of 41 (the other needs the
  demo database's Word files).
- 2026-10-28 — phase B built.
  B1 risk levels (R2): `app/agents/policy.py`, firm settings `agents.notes_review` (single | auto),
  `agents.draft_review` (one_lawyer | two_lawyers), `agents.other_deadline_review` (two_lawyers | one_lawyer); court
  dates are not a setting. The number of approvals is fixed on the proposal; two-lawyer proposals take a first approval
  (nothing changes), then a different lawyer approves the same version or sends it back; automatic approval is made in
  the acting lawyer's name, audited, and never applies to text from outside the firm. Migration 20261028b.
  B2 origin: `documents.origin` (firm | received | public, else the class's default, else firm), set at upload or in
  the document's details; every evidence passage carries `origin` and `instruction_like`, items carry `received` and
  `instruction_like` cautions, proposals warn `received_cited`; the reference agent plans from the request and skips
  instruction-like passages (`app/agents/origin.py`).
  B3: feed items "proposal waiting for your decision" and "court date from an agent's proposal needs your
  confirmation" (the second lawyer is told); escalation to the matter's managers at half the proposal's time and 48 hours
  before a deadline proposal expires; stand-ins (`review_delegates`, `/api/approvals/stand-in`) who decide only what they
  qualify for. UI: approval rule, first/second approval, Escalated and stand-in badges, "Away? Name a stand-in…",
  "Came from" on the document's details.
  B4: `evals/agents/` — results in `evals/agents/README.md`: 219 proposals on nine lab-firm matters, 100% server checks,
  quotes and dates, pass^5 100%; poisoned set 6/6 read as received, 5/6 flagged, one quiet injection reached a proposal
  (with the received warning), no other action ever proposed. The first run found two faults, fixed (quote window;
  quote check against the cited passage).
  Checks: 30 new API/unit tests for B; backend 1,858 passed / 0 failed / 9 skipped; browser check of the two-lawyer
  flow and the stand-in dialog with no console errors.

- 2026-10-28 — phase C built (design `docs/designs/agent-standards.md`; two goldfish reviewers — security, standards —
  28 findings, decisions in its §R). C1 RFC 9457 problem documents on request (the /1 body unchanged) and the
  `Idempotency-Key` header. C2 `GET /api/approvals/{id}/provenance` as W3C PROV-JSON or a printable supervision record
  (ids and decisions only; sources the reader cannot open are counted, not named; automatic approval attributed to the
  firm's setting, not a person). C3 daily caps per agent and per person (calls and proposals, UTC, advisory lock, fails
  closed). C4 MCP tool annotations and proposals as MCP 2025-11-25 tasks (`tasks/result` answers at once — documented
  deviation). C5 (R3) OAuth token exchange behind `FEATURE_AGENT_OAUTH`: clients registered in advance, each lawyer's own
  grant required, subject token from the firm's IdP for an app registered to that client, under five minutes old and
  single-use; 15-minute tokens with subject = lawyer, actor = agent; introspection, revocation, RFC 9728/8414 metadata,
  401 challenge. C6 (R4) Standard Webhooks signatures beside `X-Precentis-Signature`, random `webhook-id`, 24-hour
  two-signature rotation or "secret leaked" replace-now, receiver `verify`. C7 OTel spans (`tools/call <tool>`,
  `precentis.agent …`, `precentis.approval …`), ids only, no exception text; SDK licence recorded first.
  Checks: 63 new API/unit tests + 18 webhook-signature tests; backend 1,936 passed / 0 failed / 9 skipped (three exact
  surface/guard lists updated for the new switch and the client-authenticated `/api/oauth`); live HTTP 25/25 on a dev
  server with a local test IdP (one real fault found and fixed: a revoked client kept its IdP app, blocking a
  replacement); browser: supervision record, daily limits, sign-in clients, no console errors, no phone-width overflow
  (the lawyer's "Allow" toggle lives in Settings → Security, which is hidden with sign-in off — checked by API only).
  Open: authorisation-code front door for desktop MCP clients (owner call), webhook secrets at rest, old signature
  header removal next release, expired-token clean-up.

- 2026-10-29 — follow-ups. F3 webhook secrets encrypted at rest (key vault; older rows sealed by the loop). F5 ended
  OAuth tokens swept a day later. F2 signed-in browser pass of Allow/Stop, 10/10 (`scripts/agents/oauth_allow_check.py`).
  F1 desktop-client door (R5): design `docs/designs/agent-desktop-door.md`; two goldfish reviewers (security, standards
  and client interop) — the security reviewer found that codes would be issued with no click when the lawyer had a
  live IdP session (fixed: a per-sign-in "Allow this sign-in?" page) and that reusing the browser callback would link
  identities or create people (fixed: a lookup-only branch read from the stored login row); chains table with row
  locks; kill switches on withdraw, client revoked, agent suspended (not revived on resume), deactivation,
  deprovisioning, lost-device session revocation, password change, refresh reuse, 12 h. Built off by default
  (`FEATURE_AGENT_OAUTH_DESKTOP`). Clients under R5: Claude (confidential, claude.ai callbacks), VS Code (fixed
  loopback port); not Cursor (custom scheme) or random-port clients — owner questions O1–O4 (tracker F14–F17). Browser
  checks found two real faults, fixed: the confirmation form's redirect was blocked by its own `form-action`, and the
  security-headers middleware stacked its policy on pages that set their own (also broke the supervision record's
  styles). Checks: 39 door tests; live 12/12 with a real browser, local IdP and loopback app; admin dialog in a browser.

- 2026-10-29 — owner decided F14 (localhost exact port: yes, on by default), F15 (any port: no), F16 (client's own IdP
  app: yes, no fallback), F17 (10-second refresh replay: yes; I7 amended). Built and tested: the IdP leg signs in with
  the client's own app id (no secret; PKCE), the ID token's `azp` must be that app, a client without one is stopped and
  removing it ends live chains; the successor of a rotation is held encrypted for 10 s and handed back unchanged to the
  same client (both uses audited), reuse after that kills the family; seal/unseal moved to `app.auth.key_vault`. Door
  tests 44; live 14/14; Allow/Stop 10/10. `e2e3ae2` pushed to `precentis/mvp-v1`.

- 2026-10-29 — owner review found that changing a client's IdP app list left live sign-ins running (the chain only
  died at the next refresh, and a swapped-in app satisfied the check). Fixed: `set_idp_apps` kills the client's families
  and live access tokens in the same transaction whenever the list changes; tests for clearing and swapping (both revoke
  the live token at once) and for saving the same list (no effect). Backend 1,984 passed / 0 failed; the 201 OAuth and
  neighbouring tests re-run after the fix. Door committed and pushed; migrations 20261028c/20261029a not applied to the
  shared database; both OAuth switches stay off.

## 10. Follow-up tracker (kept current; newest decisions first)

Status: **open** / **done** (with commit). Every item here was named in a review, a phase log or an owner decision.

| # | Item | Source | When / gate | Status |
|---|---|---|---|---|
| F1 | Desktop-client door: authorization code + PKCE redirect broker with refresh tokens, under R5 | owner R5 | Own step: design note → hostile review → build → tests → live and browser check | done (design `docs/designs/agent-desktop-door.md`, off by default) |
| F2 | One signed-in browser pass of Settings → Allow / Stop: Allow, see a token issue, Withdraw, see the next exchange refused and the live token die | phase C check gap | **Before any real firm sets `FEATURE_AGENT_OAUTH`** | done (`scripts/agents/oauth_allow_check.py`, 10/10) |
| F3 | Encrypt webhook endpoint secrets (and `previous_secret`) at rest with the key vault; data migration of existing rows | security review S10 | **Before a firm points a webhook at the internet**; outranks F5 | done (sealed on write; older rows sealed by the webhook loop) |
| F4 | Drop `X-Precentis-Signature`: set `WEBHOOKS_LEGACY_SIGNATURE=false`, then remove the header code | owner R4 | The release after phase C | open |
| F5 | Daily sweep deleting expired `kind='oauth'` rows from `api_keys` (hidden, short-lived, accumulate) | phase C as-built | Next maintenance pass; not a correctness bug | done (sign-in housekeeping, a day after they end) |
| F6 | Correct the plan 34–35 entry in `docs/legal/IP_ORIGIN_RECORD.md` ("token issuance is planned, not built") | owner | Next edit of that file | done (this commit) |
| F7 | Apply migration `20261028c` to the shared database | phase C | Only on purpose, with the owner's go-ahead; shared DB stays without it until then | open |
| F8 | Phase D: authority ranker (judged set + baseline first) → email drafts/redlines once the mail store is on the branch → SharePoint from a saved cursor → A2A | §4 | After F2/F3 are scheduled | open |
| F9 | Edit rate of the reference agent (needs lawyers' decisions on the lab firm) | phase B eval | When lawyers decide the lab proposals | open |
| F10 | The quiet poisoned note (06) still reaches one proposal with a received warning; detector deliberately not tuned to it | phase B eval | Revisit with a held-out set, never by tuning to 06 | open |
| F11 | OTel GenAI/MCP conventions are "development" status; re-check span names when they stabilise | phase C | On each OTel semconv release | open |
| F12 | Pushes: phases A–C on `precentis/mvp-v1` at 0ffad68 | owner | 28 Oct 2026 | done |
| F13 | Login CSRF in the existing browser sign-in callback (no browser binding across the IdP round trip; the door has one) | door review S9 | Before production sign-in | open |
| F14 | **Owner O1:** admit exact-registered `http://localhost:PORT/...` | door review D3 | Owner decided yes (29 Oct) | done (`AGENT_OAUTH_ALLOW_LOCALHOST` on by default) |
| F15 | **Owner O2:** allow any port for loopback per RFC 8252 §7.3? | door review S2/D2 | Owner decided no (29 Oct): port must match; recorded departure | closed |
| F16 | **Owner O3:** the door's IdP leg uses each client's own IdP app | door review S3 | Owner decided yes (29 Oct) | done (`azp` must be that app; no app → stop, no fallback) |
| F17 | **Owner O4:** 10-second refresh replay returns the successor already issued | door review S7 | Owner decided yes (29 Oct); I7 amended | done |
| F18 | Apply migration `20261029a` to the shared database | F1 | With F7, only with the owner's go-ahead | open |

## 9. References

1. Model Context Protocol, Specification 2025-11-25, changelog. https://modelcontextprotocol.io/specification/2025-11-25/changelog
2. Model Context Protocol, Authorization (2025-06-18). https://modelcontextprotocol.io/specification/2025-06-18/basic/authorization
3. MCP tool annotations (readOnlyHint, destructiveHint, idempotentHint, openWorldHint), summary. https://www.speakeasy.com/docs/mcp/build/gram-functions/tool-annotations
4. WorkOS, "MCP async tasks" (2025-11-25 Tasks primitive). https://workos.com/blog/mcp-async-tasks-ai-agent-workflows
5. A2A Protocol, reference repository (Apache-2.0). https://github.com/a2aproject/A2A
6. A2A task lifecycle and input-required state (overview). https://learn.engineering.vips.edu/agent-protocols/a2a-task-handoff
7. RFC 8693, OAuth 2.0 Token Exchange — subject/actor and `act` claim, explained for agents. https://workos.com/blog/oauth-on-behalf-of-ai-agents
8. Worked example of RFC 8693 for agent delegation. https://mojoauth.com/blog/oauth-2-0-token-exchange-rfc-8693-for-agent-delegation-a-worked-example
9. IETF Internet-Draft, "OAuth 2.0 Extension: On-Behalf-Of User Authorization for AI Agents" (-02, Aug 2025). https://www.ietf.org/archive/id/draft-oauth-ai-agents-on-behalf-of-user-02.html
10. OWASP GenAI Security Project, Top 10 for Agentic Applications (9 Dec 2025). https://genai.owasp.org/2025/12/09/owasp-top-10-for-agentic-applications-the-benchmark-for-agent
11. OWASP announcement of the Agentic Top 10. https://genai.owasp.org/2025/12/09/owasp-genai-security-project-releases-top-10-risks-and-mitigations-for-agentic-ai-security/
12. Beurer-Kellner et al., "Design Patterns for Securing LLM Agents against Prompt Injections", arXiv:2506.08837 (2025). https://arxiv.org/abs/2506.08837
13. Debenedetti et al., "Defeating Prompt Injections by Design" (CaMeL), arXiv:2503.18813 (2025); code https://github.com/google-research/camel-prompt-injection. https://arxiv.org/abs/2503.18813
14. Debenedetti et al., "AgentDojo", arXiv:2406.13352; https://github.com/ethz-spylab/agentdojo. https://arxiv.org/abs/2406.13352
15. LangChain, LangGraph human-in-the-loop with `interrupt`. https://docs.langchain.com/oss/python/langgraph/human-in-the-loop
16. OpenAI, Agents SDK — guardrails and human review (`needsApproval`). https://developers.openai.com/api/docs/guides/agents/guardrails-approvals
17. AWS Well-Architected, Agentic AI Lens — human-in-the-loop best practice. https://docs.aws.amazon.com/wellarchitected/latest/agentic-ai-lens/agentsec04-bp02.html
18. "Human-in-the-Loop Gates for AI Agents: Approval Without Review Fatigue". https://www.featbit.co/blogs/human-in-the-loop-gate-for-agents
19. American Bar Association, Formal Opinion 512 on generative AI (29 July 2024), summary. https://www.americanbar.org/groups/health_law/news/2024/08/aba-ethics-opinion-use-of-ai/
20. EU AI Act, Article 14 (human oversight). https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-14 ; NIST AI 600-1 Generative AI Profile (overview in https://arxiv.org/pdf/2607.02197)
21. Anthropic, "Building effective agents". https://www.anthropic.com/engineering/building-effective-agents
22. Anthropic, "Writing effective tools for agents — with agents". https://www.anthropic.com/engineering/writing-tools-for-agents
23. Anthropic, "Effective harnesses for long-running agents" (Nov 2025), via the engineering index. https://www.anthropic.com/engineering
24. Anthropic, "Effective context engineering for AI agents". https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
25. IETF HTTPAPI, "The Idempotency-Key HTTP Header Field" (draft-07). https://datatracker.ietf.org/doc/html/draft-ietf-httpapi-idempotency-key-header ; RFC 9457 Problem Details for HTTP APIs. https://www.rfc-editor.org/rfc/rfc9457
26. Standard Webhooks specification. https://github.com/standard-webhooks/standard-webhooks
27. Transactional outbox pattern (Richardson, microservices.io), Postgres implementation notes. https://www.conduktor.io/glossary/outbox-pattern-for-reliable-event-publishing
28. OpenTelemetry, Semantic Conventions for GenAI agent and framework spans. https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-agent-spans
29. Magesh et al., "Hallucination-Free? Assessing the Reliability of Leading AI Legal Research Tools", J. Empirical Legal Studies (2025); arXiv:2405.20362. https://arxiv.org/abs/2405.20362
30. Harvey, "Introducing Harvey's Legal Agent Benchmark (LAB)". https://www.harvey.ai/blog/introducing-harveys-legal-agent-benchmark
31. Guha et al., "LegalBench", NeurIPS 2023 Datasets & Benchmarks; https://github.com/HazyResearch/legalbench. https://hazyresearch.stanford.edu/legalbench
32. Yao et al., "τ-bench", arXiv:2406.12045; https://github.com/sierra-research/tau-bench. https://arxiv.org/abs/2406.12045
33. UK AI Security Institute, Inspect AI. https://inspect.aisi.org.uk ; https://github.com/UKGovernmentBEIS/inspect_ai
34. AWS Database Blog, multi-tenant vector search with Aurora PostgreSQL, pgvector and row-level security. https://aws.amazon.com/blogs/database/multi-tenant-vector-search-with-amazon-aurora-postgresql-and-amazon-bedrock-knowledge-bases
35. W3C, PROV-O: The PROV Ontology (Recommendation, 30 April 2013). https://www.w3.org/TR/prov-o/
36. Microsoft Learn, Graph delta query overview and `driveItem: delta`. https://learn.microsoft.com/graph/delta-query-overview ; https://learn.microsoft.com/graph/api/driveitem-delta
