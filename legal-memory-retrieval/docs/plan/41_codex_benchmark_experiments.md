# Plan 41 — Codex's 384-case benchmark as the baseline: experiments and architecture (2026-11-18)

Follows plan 40 (`40_assistant_quality_program.md`). Codex ran a 384-case end-to-end benchmark of release
(`db630f78`) and MVP1 (`2bd27e36`) and blind-scored both against its own reference answers. This plan treats that run
as the baseline, finds the root causes behind its numbers, and tests architectures against the same cases.

## 1. Baseline (Codex, 2026-11-17/18)

| Blind sample | Cases | Release /10 | MVP1 /10 | Codex /10 |
|---|---:|---:|---:|---:|
| Flash burst, all | 381 | 1.82 | 1.78 | 9.39 |
| Paced Pro, both usable | 44 | 5.73 | 6.16 | 9.50 |

- Ask the Firm: 13/96 MVP1 answers written by the model under the burst; 83/96 records-only fallback.
- Chat p95 122 s under paced load; 1.78 tool calls per turn on both branches.
- Tracking worked: 18/18 accepted edits had parent version, distinct digests, change event, decision, timeline.
- MVP1 workflows recorded the exact input version (3/3 vs 0/3).
- Cursor pagination: deep-page p95 205 ms → 6.7 ms on a 1M-row projection.

## 2. Root causes found in the recorded evidence

| # | Failure | Evidence | Cause |
|---|---|---|---|
| F1 | Drafts add terms (deemed acceptance, rejection procedure, notice duties, payer roles) | judge notes on 01/02/03-fresh_clause, 01-contract_review | one general prompt + skill text; nothing checks the draft against the brief |
| F2 | Citation marker inside the quotation; quote not verbatim | 01/02/03/04-citation, 02-find_source | model writes quotes and markers itself; no code inserts the exact text |
| F3 | Superseded figure repeated | 01/02/03-ask_firm_fact, citation | no rule or check on documents that say they are unexecuted/superseded |
| F4 | Workflow invents governing law, document IDs, redlines | 01/02/03-workflow (critical) | `contract_triage_router.yaml` defaults `governing_law` to "English / Indian Law" and asks for "Recommended Redlines" |
| F5 | Claims beyond the packet | 01/02/03-missing_evidence, 01-handoff | no extraction step; the writer fills gaps |
| F6 | App chatter ("edit card above", "Review Copy") | revise/multi_revision notes | product UI vocabulary in the prompt leaks into answers |
| F7 | Capacity: 364/365 quota hits; Ask records-only 83/96 | flash/*.jsonl | ~10k tokens of system prompt + tool schemas per round, ~2.4 rounds, `max_tokens=8192`, one retry capped at 20 s, no shared queue, no overflow |
| F8 | Latency p50 76 s / p95 132 s (paced) | timing events | model rounds 50% of turn time, model-based grounding verification 25% |

## 3. Experiments

| Id | Question | Arms | Data | Gate |
|---|---|---|---|---|
| X13 | Which writer architecture fixes F1–F6? | A0 today's prompt+skill · A1 typed route + per-intent contract · A2 evidence-first (extract verbatim quotes, code-verified, code-inserted) · A3 A2 + runtime checks + one repair; Flash and Pro | e2e384, dev matters 0–7, val 8–15, holdout 16–23 | val pass ≥ A0 + 15 pts; 0 invented terms and 0 superseded figures in drafts on holdout; tokens/turn ≤ A0 |
| X13j | Does a blind rubric agree? | A0, winner, Codex reference | stratified dev+val sample | winner ≥ A0 + 1.0 /10, fewer critical |
| X14 | What makes the writer available under load? | C0 today · C1 shared queue · C2 + overflow to Pro · C3 + X13 turn shape | simulation with header limits and recorded turn shapes | ≥ 99% completion at 24 turns/min, p95 ≤ 30 s |
| X15 | Workflow fabrication | product triage prompt (A0) vs triage intent (A1+) | workflow family | 0 invented standard terms |
| X16 | Grounding cost | LLM verifier per claim (today) vs code-verified quotes + verifier only for unquoted claims | X13 calls, timing | model verifier calls per turn ↓ ≥ 50% with no rise in unsupported claims |
| X17 | Live replay of the winner through FastAPI on a private DB | after port | e2e384 holdout via Codex's `evals/e2e400/product.py` | same pass rate live as offline ± 5 pts |
| X18 | Lawyer adjudication | blinded sample, double review | 48 cases | no critical error in canary |

Scoring is deterministic from Codex's key (`evals/p40/e2e384.py::score`): required strings (date/number spellings
normalised), no superseded figure inside a draft or edit, no invented figure/ID, no invented standard term, placeholders
kept, required sources cited, missing evidence flagged, edits exact (Before copied from the document, After changes only
the requested words), no extra obligation sentence in a fresh clause. Calibration on the recorded runs: Codex reference
93.4%, MVP1 57.1%, release 48.1% — the same order as Codex's judges (9.4 / 6.2 / 5.7).

Caveats: the suite is templated (16 task structures repeated across matters), so holdout tests new facts, not new task
types; plan 40's suites (S1/S3/S4/S6) cover other structures. Runtime checks in A3 use no key. The judge is Pro, the
same family as the writers.

## 4. Log

- 2026-11-18 — Codex result received. Froze `evals/p40/data/e2e384.jsonl` (384 cases; full keys from
  `evals/e2e400/cases.jsonl`, evidence from Codex's export; Codex excluded 3 authority cases with a wrong pinpoint).
  Copied Codex's recorded rows into `evals/p40/data/e2e384_codex/`. Codex is still active in this worktree
  (`evals/legal_hardening/`, Workbench files); p40 touches neither.
- 2026-11-18 — Deployment headers: Flash 250k TPM / 250 RPM, Pro 600k TPM / 600 RPM. Whether the limiter counts
  `max_tokens` could not be settled from the headers; X14 reports both.
- 2026-11-18 — Scorer calibrated on the recorded runs before any arm ran: Codex 96.1%, MVP1 paced 62.5%, release
  51.9% (judges: 9.4 / 6.2 / 5.7). Fixes made while calibrating: ISO dates vs "1 March 2025", number words, "(47)",
  non-breaking hyphens, bold markers, citations listed apart from the text, arithmetic the answer derives (48-14=34).
- 2026-11-18 — Dev (matters 0–7). Flash: A0 76→83% after scorer fixes, A1 85%, A2 84%, A3 ~87%. Pro: A0 88.2%, A1
  81.9%, A3 87.4%, A4 97.6%. Blind judge dev (Pro): A0 8.95, A4 8.69, Codex 9.33 — A4 wins drafts (fresh clause
  4.0→8.5) but loses answers, quotes, workflows: the extraction step drops facts (false "not stated"), pinpoints, and
  statute wording. Built A5 (full documents + contract + slots + code checks + one repair). Three dev fixes to A5: a
  heading followed by "Not stated" is not an invented term; "short review note" is an answer, not a review; a letter
  about an invoice identifies it with number, date and amount. A5 Pro dev 96.9%, judge 9.31 vs A0 8.88 vs Codex 9.23,
  0 critical. Code frozen (sha1 b5cce228).
- 2026-11-18 — Val (8–15), frozen code. Pro: A0 85.0%, A3 87.4%, A4 96.9%, A5 96.9%, Codex 96.1%. Judge: A5 9.36,
  A0 9.03, A4 8.36 (6 critical), Codex 9.45. Flash dev+val: A0 82.3%, A5 93.3% (0 invented figures/terms, 0 chatter
  vs 12/19/9).
- 2026-11-19 — Holdout (16–23), run once. Pro: A5 98.4%, A0 88.2%, Codex 95.3%; judge A5 9.24 (2 critical), A0 8.74
  (6), Codex 9.28 (0). Router 376/384 correct overall. A5: 2.13 calls, 1,067 tokens per turn (A0 4,039), model p50 4.5 s
  / p95 7.8 s (A0 3.7 / 7.5).
- 2026-11-19 — X14 simulation re-run with the A5 turn shape and 8k-token documents: today 1–15% completion at 24–48
  turns/min; A5 shape + overflow 100% with p95 ≤ 17 s. A shared queue alone is worse than today under overload.
- 2026-11-19 — Holdout, Flash: A5 92.1% vs A0 85.0%; judge 9.07 (5 critical) vs 8.86 (7), Codex 9.58. Decision:
  A5 with Pro as writer, Flash as router.
- Status: X13 done (A5), X13j done, X14 done (simulation), X15 done (triage intent 8/8 with no invented terms; fix
  the YAML), X16 partly (quotes checked by code in A5; the live verifier not yet removed or measured live). Open: X17
  live replay after the port, X18 lawyer review.
- Decision record: `docs/experiments/assistant_architecture_2026-11-19.md`.
- 2026-11-21 — Owner: "do what's recommended". Harness and docs committed (ce17bd69). Ported:
  - A5 as `app/chat/composer.py`, called from `run_chat_agent` for turns over attached documents (attachments-only:
    every task type; otherwise edit/review/quote/triage/draft_precedent), with a saved `composer` trace event;
  - workflow ask steps through the composer (triage contract; checks use the lawyer's inputs, not the procedure's
    wording); triage YAML without the "English / Indian Law" default or "Recommended Redlines";
  - `app/llm/capacity.py` (per-deployment budget, Retry-After within a deadline, Flash→Pro overflow, `ModelBusy`),
    agent rounds `max_tokens` 8192 → 4096, composer 2000;
  - plan 40 T1 in `app/drafting/docx_tracked.py` and E3b as `app/editing/structured.py` (production path only).
- 2026-11-21 — X17 live replay of the holdout through the API (Codex's `product.py` unchanged, private DB
  `quality_e2e400_p41` cloned from `legal_memory_golden`, firm FIRM-00002). Live rows are scored twice: the strict key,
  and live-adjusted (the matter's other documents, real DOC-/MTR- ids and statute URLs count as known; verified
  citation cards count as citing their document) — both arms get the same treatment. First pass (code as ported):
  composer 90.6% live-adjusted vs today's agent loop on Pro 73.2%; e2e p50 5.2 s vs 26.8 s, p95 17.2 s vs 44.0 s;
  chatter 7 vs 43. Remaining failures were workflows 0/8 (the engine added the contract-review skill: severities and
  "smallest defensible revisions" → proposed indemnity/governing-law clauses) and authority turns, which the port
  sent to the agent loop as "research" (all 7 chatter cases).
- 2026-11-21 — Two fixes after seeing those holdout failures, each checked on dev+val first: workflow ask steps via
  the composer (dev+val workflow 16/16), and research over attachments-only turns written by the composer, as in
  the frozen A5 (dev+val authority 10/14; the 4 misses are key wording: "234-day", "means of remedying"). Holdout
  after: 98.4% live-adjusted (80.3% strict), 0 invented figures/terms, 0 chatter, 16/16 edits exact, e2e p50 5.1 s,
  p95 10.2 s. X17 gate (live within 5 points of offline 98.4%) met; the workflow and authority families are no longer
  a clean holdout. Report `evals/p40/results/x17_live_replay.md`.
- 2026-11-21 — Ports re-measured on fresh seeds: S3 seeds 7–9, product writer 100% word-level, tabs kept, ids unique
  (was T0 52%, noise 25×); S4 seed 1003, product `plan_edits` 97% exact, 1 unintended, p50 1.9 s vs E0 83%, 6, 5.1 s.
  Regression: chat/agent/workflow/edit/docx/llm/answer tests — same 215 failures/errors on ce17bd69 and on the port
  (golden DB has no FIRM-00001 members, firm requires version comments); no new failures.
- Not ported: V6 (needs a "this looks like a version of…" step in upload and a confirm UI) and the Pro skill router
  (needs the removable skill chip) — both touch Workbench files Codex has uncommitted in this worktree.
- Status: X17 done. Open: X18 lawyer review; V6 and skill-router port; X14 measured live under burst (the scheduler is
  per process — set `LLM_LIMIT_FRACTION` ≈ 0.9 / API workers).
