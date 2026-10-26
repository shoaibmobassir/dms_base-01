# 34 — Agent infrastructure: how far we are, and the next steps

Date: 27 October 2026. Branch `agent-infra` (worktree `.claude/worktrees/agent-infra`, from `mvp-v1` f312fe6).
Design: `docs/designs/agent-protocol.md`. Method: elephant-goldfish (elephant drafts the spec with full context;
stateless goldfish reviewers stress it; then build against the spec) with gstack's stages as gates
(CEO review → eng review → build → review → QA → ship).

## 1. The vision, as a checklist

> On top it looks like a normal DMS. Inside it is the infrastructure that powers AI agents for law firms: the firm's
> data is shaped for agents to consume, and agents can carry a lawyer's work end to end — drafting, court, summaries,
> client mail, review — while the lawyer only reviews and approves.

Ten layers that vision needs, scored against `mvp-v1` today (evidence = code that exists and is tested):

| # | Layer | What it means | Today | Evidence / gap |
|---|---|---|---|---|
| L0 | Firm record | clients, matters, folders, versions, profiles, audit chain, firm isolation (RLS) | **85%** | plans 17–33; 1,722 backend tests. Gap: owner-login leaks on other branches (plan 29c N1) |
| L1 | Agent-ready index | passages with page/section/version, hybrid search, plain-words filters | **75%** | `app/context/search.py`, `nl_filters.py`. Gap: first-place ranking 54% on plain words |
| L2 | Read protocol | context API + MCP: source, relevance, evidence, permitted-because, authority, cautions | **70%** | `/api/context/*`, 5 MCP tools, `test_context_api.py`. Gap: no structured matter facts (parties, key dates) beyond the summary |
| L3 | Agent identity & delegation | which agent, acting for whom, within what bounds; switch one off | **20%** | keys act as a person (`context` scope). No agent register, no agent↔person binding, no per-agent kill switch, no matter bounds |
| L4 | Write-back with human approval | agent proposes; lawyer approves/edits/rejects; change made as the lawyer | **0%** | nothing. A `full` key writes as the lawyer with no review |
| L5 | Change awareness | an agent learns what changed, under its person's access | **20%** | webhooks (admin, firm-wide, push). No access-filtered pull feed for agents |
| L6 | Provenance ledger | what an agent's output relied on, with versions; stale-source warnings | **10%** | audit `via_key`. No grounding record |
| L7 | Authority resolution | pick the executed/final/current among conflicting documents and say why | **15%** | `authority` + `cautions` fields exist; no ranker (plan 32 "next product") |
| L8 | Sources beyond uploads | email, iManage, NetDocuments, SharePoint into the same record | **15%** | source seam `app/sources/registry.py`; email parked on branches |
| L9 | Agent operations | runs/traces, budgets, evals of agent behaviour, sandbox firm | **5%** | lab firm + gold questions for retrieval only |

**Overall: about a third of the way.** The read half (L0–L2) is real and tested; the half that lets agents *do* work
safely (L3–L6) is mostly missing, and that half is what turns "a DMS with search" into "infrastructure for agents".

## 2. CEO review (gstack `/plan-ceo-review`): what to build next, and what not

- **Build now: L3 + L4 + L5 + L6 as one protocol** (`precentis.agent/1`). It is the smallest thing that makes the
  promise "agents work, lawyers approve" enforceable by the server. Every later agent (drafting, court-prep,
  client-mail) is a caller of it; none needs another schema.
- **Not now:** email drafts/sending (email product parked; would need the mail store), editing existing documents
  (needs redline review UI), the authority ranker (needs a judged set first), agent runs/budgets (until a real agent
  runs), push events to agents.
- **Scope check:** four action kinds (note, deadline, timeline entry, draft document) cover the first agents we'd build
  (matter summariser, deadline extractor, chronology builder, first-draft writer).
- **Risk if we skip it:** the first agent anyone builds will use a `full` key and write as the lawyer; that is the
  thing a law firm's risk partner will refuse.

## 3. Eng review (gstack `/plan-eng-review`): architecture

```
 agent ──X-Api-Key (scope agent, bound to AGT + MEM)──► resolve_member ─► firm + RLS
   │                                                         │
   ├─ /api/context/*, /api/mcp (read, as the person)  ◄──────┤
   ├─ /api/agent/proposals ─► app/agents/proposals.create ───┤── checks as the person; stores grounding+versions
   ├─ /api/agent/events ────► app/agents/events.feed ────────┘── audit trail, filtered by what the person may see
   │
 lawyer (session) ─► /api/agents/proposals/{id}/approve ─► claim (CAS) ─► app/agents/actions.apply(kind, as lawyer)
                                                                         └► firm.matters.add_note / calendar.create_deadline /
                                                                            matters.add_event / upload batch (draft .docx)
```

- One implementation (`app/agents/`), two transports (HTTP router, MCP tools).
- Action kinds are a registry: `kind → (schema validator, applier, describer)`; adding a kind is one entry + tests.
- Approval reuses the domain functions so access, validation, emits and audit stay single-sourced.
- Concurrency: compare-and-set on `status` + `row_version`; the apply runs after the claim commits, so a crash leaves
  `applying` (shown as "being applied"; a sweeper marks >10 min `applying` as `failed`).
- Feature flag `FEATURE_AGENT_PROTOCOL` (default on in dev/MVP like the context API; the review page hides when off).

## 4. Test plan (unit + edge cases)

Unit (no DB): payload validators per kind (empty, too long, wrong types, unknown fields, bad dates, kind not allowed),
request hashing for idempotency, event filtering of private actions, manifest schemas, scope paths of `agent` keys.

API + DB (as `test_context_api.py`, on a migrated clone):

| Area | Cases |
|---|---|
| Identity | agent key reaches context + agent routes; refused on `/api/matters`, `/api/documents`, `/api/agents/*` decisions; person session refused on `/api/agent/*`; suspended agent → 403 at once; retired agent's pending proposals withdrawn; revoked key → 401 |
| Proposal create | happy path per kind; unknown kind 422; kind not allowed 403; matter missing vs walled vs outsider → identical 404; read-only person 403; closed matter 409; agent limited to other matters 403; bad payload 422; grounding missing vs forbidden → identical 422; >50 grounding 422; idempotent replay 200 same id; same key different body 409; pending limits 429; other firm's matter 404 |
| Review | list shows only matters the reviewer can edit; outsider 404 on get; read-only colleague 403 on approve; key (any scope) 403 on approve; approve applies as reviewer (note author = reviewer); approve with changes (applied_payload differs, original kept); reject needs reason; double approve 409; approve after reject 409; stale row_version 409; expired 409; agent suspended 409; matter closed after proposal → failed with plain reason; withdrawn by agent then approve 409 |
| Draft document | approve files a Draft `.docx` in the folder, searchable; folder that does not exist → 422 at proposal; never overwrites |
| Grounding | versions recorded; review marks a cited item stale when a newer version exists; items the reviewer cannot read are left out with no hint |
| Events | sees changes on own matters; not walled/other-firm matters; not private reading actions; cursor advances past hidden entries; own proposal events visible; limit bounds |
| Audit | proposal create/approve/reject rows name agent, person, key; the applied change names the approver and the proposal |
| MCP | tools listed for agent keys; propose/list/get/withdraw/events via JSON-RPC mirror HTTP results and errors |
| Isolation | other firm's agent key cannot see, propose, approve or list across firms (RLS on new tables) |

## 5. Phases

| Phase | Work | Gate |
|---|---|---|
| P1 | migration, `app/agents/` (registry, keys, proposals, actions, events, manifest), routers, MCP tools | tests above pass on a clone; existing context/MCP/keys suites unchanged |
| P2 | UI: Approvals page (list → review → approve/edit/reject in steps), Admin → Agents (register, suspend), connect-an-agent on Keys; feed card "n proposals waiting" | Playwright: approve and reject flows |
| P3 | reference agent `scripts/agents/deadline_agent.py`: reads a matter through the context API, proposes deadlines and a note with grounding — proves the protocol end to end | runs against the demo DB clone |
| P4 (later) | email-draft kind when email returns; document redline kind; authority ranker; runs/budgets | separate plans |

## 6. Decisions taken (owner can overturn)

- D1 Approver applies the change as themselves (accountable human); the agent and the person it acted for are recorded beside it.
- D2 Any active member may connect an active agent to act for them; registering agents needs `agents.manage`.
- D3 Items a reviewer cannot read are omitted from the review with no hint (plan-32 rule beats completeness).
- D4 Agents may not propose on a matter where their person is read-only, even though a reviewer could approve.
- D5 Events are pull-only for agents in v1.

## Log

- 2026-10-27 — gap analysis and design drafted; worktree `agent-infra` cut from `mvp-v1` f312fe6.
- 2026-10-27 — goldfish review (security / agent developer / lawyer-PM, stateless): 27 findings, all taken; record in the
  design §12. Biggest changes: idempotency per person, events allow-list, reviewer must read every cited item (D3 reversed),
  re-checks at approval, agent bounds on reads too, assigned reviewer + lawyer-only kinds, send-back state, deadline basis.
- 2026-10-27 — P1 built: migration 20261027a, `app/agents/*`, `/api/agent`, `/api/agents`, `/api/approvals`, MCP tools,
  bounds in the context API, matter "closed to agents" control. P2 built: Approvals page (read → edit → check → confirm;
  send back / reject with reason; bulk for low-risk), Admin → AI agents (register/change in steps, switch off, retire),
  Settings → connect an agent, Access tab → AI agents. P3 built: `scripts/agents/chronology_agent.py`.
- 2026-10-27 — results on private clone `legal_memory_agent` (from ctx_clean_tpl): agent tests 51 unit + 48 API, all pass;
  full backend suite 1,819 passed / 0 failed / 9 skipped (before: 1,722 / 8 skipped). Live HTTP: agent registered and
  connected over HTTP, reference agent proposed 4 chronology entries through the signed-in server and a re-run replayed
  them (no duplicates). Browser (headless Chromium, `scripts/ui_tour/agents_flow.cjs`): count badge 4, review, edit →
  diff → confirm (approve disabled until attested) → "Approved and made", send back with reason, phone width without
  horizontal scroll, admin register list, Access-tab control; no console errors.
- Still open: no Playwright spec in `e2e/` (the MVP e2e server runs with sign-in off, where agent keys are not read; needs a
  second signed-in server in the config); notifications/escalation beyond the sidebar count; email-draft and redline
  kinds; authority ranker; per-agent budgets and traces; owner-login leak gate (plan 29c N1) still to close before any
  firm gets agent keys.
