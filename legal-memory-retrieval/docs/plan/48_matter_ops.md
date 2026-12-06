# Plan 48 — Precentis MatterOps (matter → time → bill → paid → memory) + OpenUI

Source: `docs/product/PRECENTIS_MATTER_OPS.md` (co-founder concept, 2 Dec 2026).
Branch `p48/matter-ops` from local `mvp-v1` (8d3bc469), worktree `.claude/worktrees/matter-ops`.
Private DB `legal_memory_p48` on golden-pg :55432 (clone of `legal_memory_golden`: Aster Rowe + Vinvere).
Clean-room: MatterOps is designed from the product doc only. No Mike observation is involved.

## 1. What already exists (reuse, do not rebuild)

| Need in the concept | Already in mvp-v1 | Gap |
| --- | --- | --- |
| Open a matter, team at opening | `app/firm/matters.create_matter` (lead, team, walls, access mode, template folders, idempotent replay) | quick-open UX; draft matters from AI/email |
| Matter codes in the firm's convention | `app/firm/numbering.py` + `numbering.matter_format` setting (`{client}{seq}{year}`), unique indexes, tombstones | tokens `{practice}` `{office}` `{fy}` `{client_code}`; live preview endpoint |
| Real-time | `domain_events` outbox + `/api/events/stream` SSE (1.5 s poll), `emit()` in every write | wire new ops topics; frontend live-query invalidation |
| Conflict check | `app/firm/clients.run_check` (clients, aliases, subsidiaries, adverse parties) + decide + matter Pending until cleared | add directors/affiliates/former clients, opposing-side parties of *new* draft, show on draft |
| Matter templates by practice | `matter_templates` + `profile_fields` with `applies` per matter type | seed arbitration/litigation/regulatory/transaction field sets |
| Deadlines | `firm_deadlines` (20260924b), calendar | limitation helper, ops dashboard feed |
| Client 360 | `ClientDetailPage`, client extras/notes | billing, receivables, payment behaviour, previous work |
| Bridge to memory | Ask the Firm, `/api/context`, matter profiles | "previous work for this client / opposing party" card on open |
| Permissions | roles + `access.require_permission`, RLS `firm_isolation`, walls | new permissions `time.*`, `billing.*`, `invoices.*`, `payments.*` |
| Jobs | `app/workers/jobs` loop | reminder / escalation / unbilled-alert job |

## 2. Optimisation choices

1. **One new package `app/ops/`**, one module per concern (`codes`, `time`, `rates`, `billing`, `invoices`, `payments`, `reminders`, `dashboard`, `intake`, `readiness`, `assistant`), following the existing firm write-layer contract: permission check → validate → one transaction with `emit()` → commit → `audit.record`. `row_version` for conflicting edits.
2. **Money is integer minor units** (`*_minor BIGINT`) + ISO currency per matter; tax as basis points. No floats.
3. **Rate snapshot on the time entry** at entry time, so invoices are reproducible after rate changes.
4. **Real-time = existing outbox.** Every ops write emits `ops.*` topics; the SPA's single `EventSource` invalidates React Query keys by topic. Matter codes are assigned inside the create transaction, so the code is in the response (0 s) and in every teammate's timesheet picker within one poll (≤1.5 s). Add `pg_notify` wake-up later only if the poll proves too slow.
5. **RLS on every new table** via the `firm_isolation` DO-block pattern; `firm_id DEFAULT current_firm_id()`.
6. **Feature flag `FEATURE_MATTER_OPS`** (default on in dev profile, off in prod until released); paid-tier switches `FEATURE_OPS_AI_INTAKE`, `FEATURE_OPS_WHATSAPP`, `FEATURE_OPS_ASSISTANT`.
7. **AI never decides**: conflict hits are surfaced; matter open, invoice approve/send and client emails always need a person's click. OpenUI actions call the same ACL'd REST endpoints as the static UI.
8. **OpenUI only for ops objects** (draft matter, invoice draft, receivables, partner answers). Ask/Assistant keep their citation paths.

## 3. Phases and checklist

### Phase 0 — groundwork
- [x] Worktree + private DB clone
- [x] Dependency audit entry for `@openuidev/react-lang`, `@openuidev/lang-core`, `zod` (MIT) in `docs/legal/DEPENDENCY_AUDIT.md`
- [x] IP origin record entry (MatterOps: from co-founder concept, no Mike input)

### Phase 1 — P0: open fast, record time from minute one
- [x] 1.1 Codes: tokens `{practice}` `{office}` `{fy}` (Indian FY, start month setting) `{client_code}`; `GET /api/ops/codes/preview`
- [x] 1.2 Schema: `time_entries`, `pending_matters`, `rate_cards`, `matter_billing`, `expenses`, `invoices`, `invoice_lines`, `payments`, `reminder_rules`, `ops_notifications`, `client_kyc_items`, `matter_readiness`
- [x] 1.3 Time: create/edit/delete own entries, timer, week view; entries against a matter or a **Pending Matter**; rate snapshot
- [x] 1.4 Pending → matter conversion: on matter open, suggest pending matters by client/title; approve moves entries with audit trail
- [x] 1.5 Quick open: `+ New Matter` drawer (client typeahead, existing-client card with previous matters/billing/previous-work count, minimal fields, team chips, billing model, live code preview)
- [x] 1.6 MatterOps home (partner dashboard): my matters, pending openings, invoices awaiting me, receivables, overdue, unbilled WIP, deadlines
- [x] 1.7 Live updates: SPA event hook invalidates ops queries; new matter appears in pickers without reload

### Phase 2 — P1: bill and get paid
- [x] 2.1 Rate cards (firm default by role/seniority; per-matter override); cost rates for profitability
- [x] 2.2 Matter billing arrangement: hourly, fixed, retainer, capped, milestone, success; currency, tax bps, payment terms, frequency
- [x] 2.3 Draft invoice from unbilled time + expenses (+ milestones/fixed/retainer); cap applied
- [x] 2.4 Approval workflow Draft → Partner review → Finance review → Approved → Sent → (Part-)Paid / Written off, owner per stage, live
- [x] 2.5 Payments: record (partial), receivables checklist with tick-to-mark-paid, aging buckets
- [x] 2.6 Reminders & escalation rules (due-in, overdue N days → finance / partner / client email draft); job loop; in-app notifications
- [x] 2.7 Client payment behaviour (avg days to pay, delay, paid/raised, outstanding)
- [x] 2.8 Unbilled work alerts (WIP value per matter older than N days)
- [x] 2.9 Matter economics: value, billed, internal cost, margin, remaining fee, realisation
- [~] 2.10 Conflict check depth: other side + new client checked and recorded at quick open; hits shown on the draft card (preview). Directors/affiliates graph waits for the conflicts design call (doc §14 Q1)

### Phase 3 — P2: intake and command centre
- [x] 3.1 AI intake: paste/forward text → extraction → draft matter (OpenUI `DraftMatterCard`) → Confirm & Open
- [x] 3.2 Email intake webhook `POST /api/ops/intake/email` (shared-secret; SES/Cloudflare Email Routing forwarder) → draft + notify partner
- [ ] 3.3 Practice field sets (arbitration, litigation, regulatory, transaction) — existing profile_fields mechanism; seed the sets with the firm
- [x] 3.4 Readiness checklist (conflict, KYC, engagement letter, code, team, billing) + KYC vault on the client
- [x] 3.5 Limitation / deadline flags from the order date + days; feed into dashboard
- [x] 3.6 OpenUI integration: MatterOps library, generated system prompt, streamed renderer, actions → REST

### Phase 4 — P3: paid differentiators
- [x] 4.1 Partner assistant over ops data (tools: receivables, unbilled, matters, hearings) rendered with OpenUI
- [x] 4.2 WhatsApp intake adapter (Meta Cloud API webhook, flag `FEATURE_OPS_WHATSAPP`)
- [x] 4.3 Matter health score + matter-at-a-glance summary
- [ ] 4.4 Closure checklist → preserves work product into memory (existing close_check covers open items; add 'precedents tagged')
- [ ] 4.5 Invoice narrative polish (LLM, lawyer approves)
- [ ] 4.6 Client portal — deferred by design (doc §7.2 caution)

## 4. Decisions taken (PM default, change if the owner disagrees)
- Client emails at escalation are **drafted, not auto-sent**; finance/partner approves (doc §16.2 "keep lawyer-approved").
- Default currency INR, default GST 18% (1800 bps), FY starts April; all firm settings.
- WhatsApp and the partner assistant sit behind paid-tier flags.
- No client portal in this plan.

## 5. Log
- 2026-12-02: plan written; worktree + DB clone created.
- 2026-12-02/03: built phases 1–3 and 4.1–4.3 (uncommitted on `p48/matter-ops`). Backend `app/ops/*`, router, migration
  20261202a, settings; SPA Today / Open a matter / Time / Billing / Invoice pages, matter Billing tab, client ops panel;
  OpenUI library + streamed canvas. Tests: `tests/test_matter_ops.py` 11 passed; related suites match the mvp-v1 baseline.
- Measured live (API :8078 on legal_memory_p48): code in the open response 129 ms; a colleague's live stream received
  `matter.created` after 1.1 s; the matter was in their timesheet picker at once.
- Design change after a live test: the partner assistant's model miscounted receivables when it wrote the cards itself.
  Now the server renders the record cards (`precentis_data`) and the model writes only the heading/notes/actions that
  reference them; buttons pointing at ids not in the tool data are turned into plain text. 6/6 captured programs parse
  with 0 errors (`npm run openui:check`).
- Found and fixed (pre-existing): matter/client number uniqueness checks were not firm-scoped, so on an owner login
  (RLS bypassed) another firm's numbers blocked a client's next matter number.
- OpenUI lang-core sends PostHog telemetry from Node (install + prompt generation; never in the browser). Disabled in our
  scripts and the Docker build (`OPENUI_TELEMETRY_DISABLED=1`, `DO_NOT_TRACK=1`). One install event was sent from this
  machine during the first `npm install` before this was found.

## 6. Open items for the owner
1. Conflict-check depth (doc §14 Q1): directors, affiliates, former clients as an entity graph — needs the design call.
2. Free vs paid line: assistant and WhatsApp are behind `FEATURE_OPS_ASSISTANT` / `FEATURE_OPS_WHATSAPP` (off by default).
3. Email/WhatsApp intake need an inbound address / Meta app and `OPS_INTAKE_SECRET`; client reminder emails need `SMTP_*`.
4. Matter code format per firm (Admin → Settings → Numbering): default keeps today's `PRAC/OFF/00000/YEAR` codes.
- 2026-12-03: a Codex session had replaced the frontend (and dropped OpenUI); owner found the UI poor and asked for a
  restart in Precentis colours with a longer design spec. View layer rebuilt: wine-ink rail and grouped navigation,
  role-based workspace, inbox, intake pipeline + conflict drawer, weekly grid + quick line, prebill board, unbilled
  recovery, payments, prebill review, client commercial panel, matter readiness. OpenUI restored (vendor devtools widget
  stubbed in vite.config). Codex version backed up in `var/ui-backup-codex-20261203/`.
- 2026-12-03 (second rebuild, owner: "still confusing; start again; use Meta's latest repo and Impeccable; white background if
  needed; OpenUI in the Assistant for any question"): adopted Meta's Astryx (`@astryxdesign/core` 0.7.17, MIT) with a
  Precentis theme (wine `#7c043c` on white, Inter, compact). New shell (Astryx AppShell/SideNav, 4 groups, ~12 places;
  Inbox = notices + updates + agent proposals; Billing has a Payments tab), new Home ("what to do now": ask box,
  waiting on you, your matters, dates, your week, money for billing roles). Legacy token names bridged to the theme so
  every other screen follows it. Assistant: `practice_*` tools (live record cards rendered by the server) and
  `present_view` (model-chosen Checklist/Timeline/Facts/Columns/Table) shown inline via OpenUI; server cleans programs
  (positional args, multi-line, doc names, unknown-id buttons). Tests: tests/test_practice_tools.py (6),
  backend 164 passed (practice, matter_ops, chat_assistant, agent_rounds, route_guards, mvp_surface, chat_workspace),
  e2e matter-ops 3/3. Simulated-lawyer usability runs (associate, partner, finance) used to find issues.
- 2026-12-03/04: two rounds of simulated-lawyer testing (associate, partner, risk/finance) and fixes: one date source for
  Home, Calendar "My dates" (now includes every date on my matters + MatterOps dates), Firm overview and the Assistant;
  Inbox = Home's waiting list; practice records count as grounding sources; empty/filtered receivables explained;
  clickable record cards; pre-tool narration moved to steps; bill warnings (pending matter, KYC); live read-only conflict
  preview on New matter (incl. shared distinctive word); client payment summary scoped like the invoice list; settled
  notices auto-read; Cmd+K finds clients; quick-time explains unmatched matters; phone Time day picker; documents with no
  original open as text; Assistant never re-lays practice records in a second view. Open: broad topic Ask questions
  find nothing firm-wide; full backend suite has 154 failures/201 errors (sign-in, webhooks, agent routes) not yet
  compared with a baseline; full e2e suite not run; demo data duplicates (Meridian client, test accounts).
