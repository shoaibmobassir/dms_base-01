# Design — Precentis Agent Protocol v1 (`precentis.agent/1`)

Status: **v1.1 — revised after goldfish review** (security, agent developer, lawyer/PM; record in §12). Sections 12–13 override anything above them. Plan: `docs/plan/34_agent_infrastructure.md`.
Date: 27 October 2026. Branch: `agent-infra` (from `mvp-v1` f312fe6).

## 1. Problem

Precentis already lets an AI agent **read** a firm's work under one person's access (plan 32: `/api/context/*`, MCP
`search_context` …). An agent that automates a lawyer's work also has to **act**: put a note on the matter, put a deadline
in the diary, add a timeline entry, file a draft. Today an agent with a `full` key would do that *as the lawyer*, with no
review, no trace of which agent did it, no record of what it relied on, and no way to stop one agent without
stopping the lawyer's keys.

The product promise is: **agents do the work, lawyers review and approve.** This design is the contract that makes the
promise enforceable by the server, not by agent good manners.

## 2. Who uses it

| Who | What they need |
|---|---|
| An agent developer (ours or a third party) | One manifest that says what the agent may read and propose, with JSON schemas; stable errors; idempotency; a way to learn what changed. |
| A lawyer | A list of what agents propose on their matters; to read each proposal with what it relied on; approve (as is, or after editing), or reject with a reason. Nothing changes until they approve. |
| The firm administrator | A register of agents; switch one off at once; see everything an agent did in the audit trail. |
| Risk / compliance | Proof that an agent never saw more than its person, never changed the record without a human, and that each change names the agent, the person it acted for, the approver and the sources. |

## 3. Principles (the invariants tests enforce)

1. **An agent is never more than its person.** An agent key is bound to one agent *and* one person; every read and
   every proposal is checked as that person (matter teams, walls, view-only, document privacy, firm isolation).
2. **Agents propose, people dispose.** An agent cannot change a matter, document, deadline or note. It can only create a
   *proposal*. The change is made when a signed-in person with edit rights on the matter approves it, and it is made
   *by that person*, through the same code a person's own click uses.
3. **No key approves.** Approval needs a signed-in browser session. Any API key (agent, `full`, `read`) is refused.
4. **Unknown and forbidden look the same.** A matter or item the person cannot open answers exactly like one that does
   not exist (plan 32 rule). Nothing returns a count of what was hidden.
5. **Everything is attributable.** Each proposal and each resulting change records agent, person acted for, key,
   approver, and the sources (grounding) the agent cited, with their versions.
6. **Small, closed vocabulary.** v1 has four action kinds. Unknown kinds are refused. Never-list: deleting anything,
   changing access or walls, sending anything outside the firm, changing a matter's status or team, changing a document
   that exists.
7. **Stop at once.** Suspending an agent stops every key bound to it on the next request and blocks approval of its
   pending proposals.

## 4. Concepts

- **Agent** (`AGT-…`): a registered program in one firm. Name, description, owner (the person accountable), status
  (`active`, `suspended`, `retired`), the action kinds it may propose, optionally a list of matters it is limited to.
  Registered by someone with `agents.manage`.
- **Agent key**: an API key with scope `agent`, bound to one agent (`api_keys.agent_id`) and held by one person (the
  person the agent acts for). Any active member may connect an active agent to act for them. Scope `agent` reaches
  `/api/context/`, `/api/mcp` and `/api/agent/` and nothing else.
- **Proposal** (`PROP-…`): one action an agent asks a person to approve, on one matter.
- **Grounding**: the items (documents, with version) the agent says it relied on.
- **Event**: an entry of the audit trail that the acting person may know about, read by cursor.

## 5. Proposal lifecycle

```
            agent: POST /api/agent/proposals
                          │
                          ▼
   ┌──────────────────  pending  ──────────────────┐
   │ agent withdraws      │ person approves         │ person rejects (reason)    time passes (expires_at)
   ▼                      ▼                         ▼                            ▼
withdrawn           applying ──ok──► applied     rejected                     expired
                          │
                          └─error──► failed  (plain reason; the agent may propose again)
```

- `pending` is the only state from which anything moves. Moves are made with a compare-and-set on
  `(status = 'pending', row_version = given)`; a second approval, or approve-after-reject, gets 409.
- Expiry: default 14 days, at most 30. A pending proposal past its `expires_at` is shown and treated as `expired`.
- Retiring an agent withdraws its pending proposals. Suspending it keeps them pending but refuses approval (409) until
  it is resumed; rejection is still allowed.

## 6. Action kinds (v1)

| Kind | Payload | Applied by | Notes |
|---|---|---|---|
| `matter.note` | `text` (1–5,000), `pinned` (bool, default false) | `firm.matters.add_note` | |
| `matter.deadline` | `title` (1–300), `due_date` (ISO date), `kind` (firm's deadline kinds), `court`?, `notes`? | `firm.calendar.create_deadline` | kinds that need confirmation stay unconfirmed until a person confirms, as today |
| `matter.timeline_event` | `title`, `occurred_on` (ISO date), `description`? | `firm.matters.add_event` | |
| `document.draft` | `title` (1–200), `text` (1–200,000), `folder`? (existing folder path), `document_type`? | the upload path (`create_upload_batch` + `process_upload_batch`) | filed as a `.docx` with status **Draft**; never replaces an existing document |

The approver may change the payload before approving (`changes`, same schema, merged over the proposal's payload). The
original payload is kept; what was applied is stored as `applied_payload`. Validation runs again on what is applied.

## 7. HTTP

Agent-facing (scope `agent`; a person's session or another key gets 403 *"Use an agent key"*):

```
GET  /api/agent/manifest                  who I act as, the agent, allowed kinds with JSON schemas, limits, never-list
POST /api/agent/proposals                 {kind, matter, payload, summary, rationale?, grounding?, idempotency_key?, run_id?, expires_in_days?}
GET  /api/agent/proposals                 ?status=&matter=&limit=   this agent's own proposals for this person
GET  /api/agent/proposals/{id}
POST /api/agent/proposals/{id}/withdraw
GET  /api/agent/events                    ?after=<seq>&limit=&matter=   what changed that the person may know about
```

People-facing (signed-in session; keys refused for decisions):

```
GET   /api/agents                          the register (everyone may read names and status)
POST  /api/agents                          register              (agents.manage)
PATCH /api/agents/{id}                     suspend / resume / retire / allowed kinds / matters (agents.manage)
POST  /api/agents/{id}/connect             a key for this agent to act for me (secret shown once)
GET   /api/agents/proposals                ?status=pending&matter=   proposals on matters I can edit
GET   /api/agents/proposals/{id}
POST  /api/agents/proposals/{id}/approve   {row_version, changes?}
POST  /api/agents/proposals/{id}/reject    {row_version, reason}
```

### Creating a proposal — checks, in order

1. Key is an agent key, its agent is `active` (else 403 *"This agent is suspended"* / *"retired"*).
2. `kind` is known (422) and in the agent's allowed kinds (403).
3. Matter resolves (number or id) and the person can see it — else **404, identical to missing**.
4. Agent limited to matters and this one is not on the list → 403.
5. The person has **edit** on the matter (403 *"You can read this matter but not change it"*), matter not closed/archived (409).
6. Payload validates against the kind's schema (422 naming the field).
7. Every grounding item resolves and the person may read it — else 422 *"A cited item cannot be found"* (same words for
   missing and forbidden). At most 50 items. The version cited (or the current one if none) is recorded.
8. Idempotency: same agent + key + same request → the existing proposal (200, `replayed: true`); same key, different
   request → 409.
9. Limits: at most 50 pending per agent per matter, 500 per agent → 429.

### Approving — checks, in order

1. Caller is a signed-in person, not a key (403).
2. Proposal exists in the caller's firm and the caller can see its matter (else 404).
3. Caller has edit on the matter (403).
4. Status is `pending`, not expired (409 saying which), agent not suspended (409), `row_version` matches (409).
5. Claim with compare-and-set (`pending → applying`), apply as the caller, record result (`applied` + created ids) or
   `failed` + plain reason. Errors from the domain function (e.g. matter closed meanwhile) become `failed`.

### Events

`GET /api/agent/events?after=0` returns audit entries of the person's firm with `seq > after`, oldest first, only:
- about a matter the person can see (and, for a document entry, a document they may read), or
- about this agent's own proposals.
Never: reading actions (views, searches, sign-ins, asks, context and MCP calls) — the same private list as webhooks.
The response is thin (`seq, at, action, object_type, object_id, matter_id, actor_kind`); the agent reads the record
itself through the context API. `next_after` advances past entries it skipped, so the agent never re-reads them;
gaps in `seq` are normal (other firms share the sequence), so a gap tells nothing.

## 8. Data

Migration `20261027a_agent_protocol.sql` (additive; firm-scoped with RLS `firm_isolation` like every table):

- `agents (agent_id PK, firm_id, name, description, owner_member_id, status, allowed_actions text[], matter_ids text[] NULL,
  created_by, created_at, updated_at, status_reason, row_version)`, unique `(firm_id, lower(name))`.
- `agent_proposals (proposal_id PK, firm_id, agent_id, on_behalf_of, key_id, matter_id, kind, payload jsonb, summary,
  rationale, grounding jsonb, idempotency_key, request_hash, run_id, status, expires_at, reviewer_member_id, reviewed_at,
  review_note, applied_payload jsonb, result jsonb, error, created_at, updated_at, row_version)`;
  unique `(firm_id, agent_id, idempotency_key)`; index `(firm_id, matter_id, status)`.
- `api_keys.agent_id` (nullable FK), scope `agent` added to the scopes check.
- permission `agents.manage` for `firm_admin`.

## 9. Audit

`agent.register`, `agent.update`, `agent.connect`, `agent.proposal.create`, `.withdraw`, `.approve`, `.reject`,
`.apply_failed`. The change itself keeps its own audit action (`matter.note.add`, `deadline.create` …) **by the approver**,
and the proposal's apply is recorded with `{proposal_id, agent_id, on_behalf_of}` so the trail links them.

## 10. MCP

New tools on `/api/mcp` for agent keys: `get_manifest`, `propose_action`, `list_proposals`, `get_proposal`,
`withdraw_proposal`, `list_events`. Same checks and JSON as HTTP (one implementation in `app/agents/`).

## 11. Out of scope for v1 (named so nobody assumes them)

Email drafts and sending; editing existing documents (redlines); choosing among conflicting authorities; agent runs and
traces beyond `run_id`; per-agent token budgets; push delivery of events to agents (webhooks exist for administrators);
multi-step plans approved as one.

## 12. Goldfish review record (27 Oct 2026) — what changed

| # | Finding (reviewer) | Decision |
|---|---|---|
| G1 | Idempotency key shared across people leaks another person's proposal (security) | Unique on `(firm, agent, on_behalf_of, idempotency_key)`; a replay is re-checked for matter visibility. Request hash = kind + matter + payload + grounding + summary + rationale. Keys never expire; reusing one after a terminal state replays that proposal (use a new key). |
| G2 | Events deny-list exposes walls/grants/keys (security) | **Allow-list** of actions (notes, deadlines, timeline, document create/version/profile/move, matter open/close, own proposals). Proposal events only where `on_behalf_of = me`. Entries with no matter dropped. Firm filtered explicitly. Cursor is commit-safe: audit `seq` is assigned under an advisory lock held to commit. |
| G3 | Walled content reaches a reviewer via payload; D3 = approving blind (security, lawyer) | **D3 reversed.** A reviewer must be able to read every cited item; otherwise approval is refused with `grounding_unreadable` ("cites at least one item you cannot open"; nothing more). Each source shows its authority and `other_matter` / `other_client` flags. |
| G4 | `actor is None` bypass on apply (security) | `actions.apply` refuses a None approver; tested. |
| G5 | "No key approves" unenforceable (security) | Approve/reject/bulk refuse any request with a key; with sign-in on, need a browser session. Never on MCP. |
| G6 | Agent more than its person at approval time (security) | At approval: `on_behalf_of` active and still has edit on the matter, key not revoked, agent active — else 409 `proposer_lost_access` / `key_revoked` / `agent_suspended`. |
| G7 | Matter limits don't bound reads (security) | Agent requests are bounded on reads too: context search/fetch/why/matters/summary and events exclude matters outside the agent's `matter_ids` and matters where agents are not allowed (G18). |
| G8 | Apply race/crash (security) | Claim CAS `pending→applying` includes not-expired; finish CAS `applying→applied|failed`. A proposal stuck in `applying` > 10 min becomes `failed` with code `apply_interrupted` ("check the matter before asking again") — never re-applied automatically. |
| G9 | Agent identity is a label (security) | Connect respects the firm's personal-keys setting and refuses service accounts. Stated plainly: attribution names the agent the key was made for; who runs the key is the key holder's responsibility. |
| G10 | Scope mixing (security) | DB check: a key with `agent_id` has scopes exactly `{agent}`; composite FK `(firm_id, agent_id)`. People-facing routes renamed `/api/approvals/*` and `/api/agents/*`; test that an agent key gets 403 there. |
| G11 | Suspension cached (security) | Agent status read uncached on every agent request and inside the approval claim. |
| G12 | Limits per agent leak and DoS (security) | Limits per `(agent, on_behalf_of)`: 50 pending per matter, 300 overall → 429 `rate_limited` with `retry_after`. |
| G13 | Reject/agent reads under-specified (security) | Reject runs approval checks 1–3. Agent reads of a proposal 404 once its person can no longer see the matter. |
| G14 | Edits blur attribution (security, lawyer) | `edited_fields` stored, audited and shown; created records carry `via_proposal` so the record itself says "drafted by agent X for Y, approved by Z". |
| G15 | Folder checked as proposer only (security) | Re-checked at apply as the approver (domain function); failure → `failed`. |
| G16 | No machine error contract (developer) | Agent and approval routes answer `{"detail": {"code", "message", "field"?, "retry_after"?}}`. Codes listed in §13. |
| G17 | Grounding too coarse; optional (developer, lawyer) | Grounding item = `{item, version?, chunk_id?, page?, quote?, supports?}`; `chunk_id` must belong to the item; `quote` (≤1,000 chars) is checked against the item's text (`quote_found`). **Required** for `matter.deadline` and `document.draft`. |
| G18 | Client guidelines ban AI on some matters (lawyer) | `matters.agents_allowed` (default true). False: agents cannot read or propose on the matter; changing it is a matter-manage action. |
| G19 | Deadlines are the top malpractice risk (lawyer) | Deadline payload requires `basis {trigger_event, trigger_date, rule, calculation}`; approvers must be lawyers with edit; court dates still need a **second** lawyer's confirmation after approval (existing rule: not the approver, not the owner). Proposal expires before the due date. |
| G20 | "Anyone with edit approves" (lawyer) | **Assigned reviewer**: the agent may name one; else the person it acted for if they qualify; else the matter lead. Who qualifies, by kind: note/timeline = edit; draft/deadline = edit **and** a lawyer. Assigned reviewer or anyone who manages the matter may decide. |
| G21 | Review is mostly "send back" (lawyer, developer) | New end state `changes_requested`; reject and send-back take a `reason_code` (`wrong_facts`, `wrong_source`, `out_of_scope`, `duplicate`, `style`, `not_needed`, `other`) + text. An agent revises with a new proposal `revises: PROP-…`. |
| G22 | Agent can't learn outcome (developer) | `GET` proposal returns decision, reason code/text, reviewer, `applied_payload`, `edited_fields`; every transition is an audit event the agent sees; `GET /api/agent/feedback` gives counts by status/reason/edited field. |
| G23 | No vocabulary / no dry run / no duplicate reads (developer) | Manifest carries deadline kinds, document types, limits, JSON schemas, MCP tool names. `GET /api/agent/matters/{m}/workspace` gives folders, open deadlines, recent notes and timeline, whether the person may propose. `POST /api/agent/proposals/validate` = all checks, nothing stored. `possible_duplicates` warning on proposals. |
| G24 | Bulk review (lawyer) | `POST /api/approvals/bulk` for low-risk kinds only (note, timeline). |
| G25 | Supervision evidence (lawyer) | Approve requires `attest: true`; the UI sends the sources the reviewer opened (`sources_opened`), stored with the decision. |
| G26 | Draft text format (developer) | Markdown subset → `.docx`: `#`/`##`/`###` headings, `-`/`*` bullets, `1.` numbered, blank-line paragraphs, `**bold**`. Filed as a new document, status Draft. |
| G27 | Owner-login leak (lawyer) | Release gate: agent routes are served only when the server runs on the row-level-security logins (or a single firm). |
| — | Deleted: agent-chosen expiry (server sets it); register readable by all (now: managers see all, others see agents they connected). Kept `run_id` — it groups bulk review. |

## 13. Error codes

`not_an_agent_key`, `agent_suspended`, `agent_retired`, `kind_unknown`, `kind_not_allowed`, `matter_not_found` (also for a
matter outside the agent's bounds or closed to agents: the same 404 as a missing one), `agent_not_allowed_on_matter` (at
approval, when the bounds changed after the proposal), `matter_read_only`, `matter_closed`, `payload_invalid`
(with `field`), `grounding_required`, `grounding_unresolvable`, `grounding_unreadable`, `idempotency_conflict`,
`rate_limited` (with `retry_after`), `proposal_not_found`, `not_pending`, `expired`, `stale_version`,
`key_not_allowed`, `not_a_reviewer`, `attest_required`, `reason_required`, `proposer_lost_access`, `key_revoked`,
`apply_failed`, `apply_interrupted`, `bulk_kind_not_allowed`. Phase C (plan 35, `docs/designs/agent-standards.md`) adds
`idempotency_mismatch`, `idempotency_key_reused`, `daily_cap`, `usage_unavailable`; the full list with statuses is
`GET /api/agent/problems`.

## 14. As built (27 Oct 2026)

Code: `app/agents/` (`runtime`, `registry`, `kinds`, `proposals`, `events`, `manifest`, `mcp_tools`, `docx_draft`),
routers `app/api/routers/agent_runtime.py` (`/api/agent`) and `agent_review.py` (`/api/agents`, `/api/approvals`), bounds
applied in `app/context/search.py` and `app/context/tools.py`, migration `20261027a_agent_protocol.sql`, flag
`FEATURE_AGENT_PROTOCOL` (on). UI: Approvals page (`/approvals`, sidebar count), Admin → AI agents, Settings → AI agents
acting for you. Reference agent: `scripts/agents/chronology_agent.py`. Tests: `tests/test_agent_protocol_unit.py` (51),
`tests/test_agent_protocol.py` (47).

Deviations from the sections above, all toward stricter:
- A matter outside an agent's bounds answers 404 (`matter_not_found`) rather than 403: the agent cannot read it either.
- With sign-in off (development) a decision is accepted from the named member, as every route is; with sign-in on it needs a
  browser session and is refused with any key.
- An approval that fails *after* the domain function committed (only tagging `via_proposal` can) is logged, never reported
  as a failed change.
