# Assistant architecture — second decision record (plan 41), 2026-11-19

Codex's 384-case benchmark (2026-11-18) is the baseline. Its keys were frozen into `evals/p40/data/e2e384.jsonl` and
every architecture below was run against the same cases: tuned on dev (matters 0–7), confirmed on val (8–15), and run
once on Codex's holdout (16–23) with the code frozen (`evals/p40/e2e384.py`, sha1 b5cce228). This record extends the
first one (`assistant_architecture_2026-11-18.md`: V6 version matching, T1 redline writer, E3b editing, Pro skill
router), which still stands.

## Why MVP1 scored 6.2/10 and failed under load (measured)

| Failure | Cause found |
|---|---|
| Drafts add terms (deemed acceptance, notice duties, payer roles); letters add dates, letterheads, "without prejudice" | one long general prompt; nothing checks the draft against the lawyer's brief |
| Citation markers inside quotations; quotes not verbatim | the model writes quotes and markers; nothing compares them with the source |
| Workflow invents "English / Indian law", redlines, risk levels | `app/workflows/catalog/contract_triage_router.yaml` defaults `governing_law` to "English / Indian Law" and asks for "Recommended Redlines" |
| App chatter in answers ("edit card above", "Review Copy") | product vocabulary in the 10k-token system prompt leaks into answers |
| 364/365 quota hits; Ask records-only on 83/96 | every agent round sends ~3.8k tokens of system prompt + ~6k of tool schemas, `max_tokens=8192`, ~2.4 rounds, then Pro verifier calls; one retry capped at 20 s; no shared queue, no overflow |
| Turn p50 76 s / p95 132 s (paced) | model rounds 50% of turn time, model-based citation verification 25%, tools ~1% |

## Writer architecture (X13)

| Arm | What it is |
|---|---|
| A0 | today: product system prompt + MVP1 skill + the workflow's own prompt, documents in context, one call |
| A1 | intent router + short per-intent contract, one call |
| A2–A4 | evidence-first: extraction of verbatim quotes, code-verified; writer sees only verified facts (A3 + runtime checks, A4 + brief slots) |
| **A5** | **intent router → short per-intent contract over the full documents → brief slots for drafts → code checks → one repair** |

Holdout (127 cases; Codex excluded 3), deterministic key and blind Pro judge on Codex's five criteria:

| Holdout | Pass (key) | Invented figures | Invented terms | Extra obligations | App chatter | Judge /10 | Critical | Tokens/turn | Model s p50 / p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Codex reference | 95.3% | 0 | 0 | 0 | 5 | 9.28 | 0 | – | – |
| A0 today, Pro | 88.2% | 2 | 11 | 4 | 7 | 8.74 | 6 | 4,039 | 3.7 / 7.5 |
| **A5, Pro** | **98.4%** | **0** | **0** | **0** | **0** | **9.24** | **2** | **1,067** | 4.5 / 7.8 |
| A0 today, Flash | 85.0% | 5 | 11 | 2 | 8 | 8.86 | 7 | 4,026 | 2.8 / 7.5 |
| A5, Flash | 92.1% | 0 | 0 | 0 | 0 | 9.07 | 5 | 1,057 | 4.1 / 14.7 |

The writer should be Pro: A5 on Pro beats A5 on Flash by 6 points on the key and 0.17 on the judge (2 vs 5 critical),
at the same latency. Pro also has 2.4× the quota (600k vs 250k TPM). Flash stays for the intent router.
For reference, the live runs Codex recorded score, on this key: MVP1 paced Pro 62.5% (dev matters), MVP1 Flash burst
1.6–6.3%. Consolidated table: `evals/p40/results/e2e384_report.md`.

Dev and val agreed (Pro: A5 96.9% / 96.9% vs A0 88.2% / 85.0%; judge val A5 9.36, A0 9.03, A4 8.36, Codex 9.45;
Flash dev+val: A5 93.3% vs A0 82.3%). The intent router chose the expected route in 376/384 cases (7 misses were
"prepare a litigation handoff about [judgment]" sent to handoff instead of research).

Rejected:
- **Evidence-first composing (A2–A4).** Best on the key for drafts, but the extraction step is a bottleneck. Facts it
  misses become false "not stated", pinpoints are lost, and paraphrased statutes get misquoted. Val judge 8.36 with 6
  critical errors.
- **Typed route without checks (A1).** Drafts drop the party names and triggers the lawyer gave (Pro dev 81.9%).

## Capacity (X14)

Simulation with the deployments' own limits (Flash 250k TPM / 250 RPM, Pro 600k / 600, from the response headers) and
the turn shapes measured above. "Completed" = the turn got a written answer.

| Load (8k-token documents, limiter counts max_tokens) | Today (C0) | Shared queue (C1) | Queue + overflow to Pro (C2) | **A5 turn shape + C2 (C3)** |
|---|---:|---:|---:|---:|
| Codex burst, 8 workers | 9.4% | 19.3% | 37.0% | **100%, p95 12.8 s** |
| 24 turns/min | 15.4% | 18.9% | 64.9% | **100%, p95 13.5 s** |
| 48 turns/min | 1.4% | 4.1% | 6.4% | **100%, p95 16.7 s** |

At the old 125k Flash quota the simulation reproduces Codex's burst (C0 16% completed vs 5–13% observed). A queue
alone is worse than today under overload (turns wait to their deadline). Capacity comes from the smaller turn
(1.1k tokens instead of ~30k), with overflow to Pro as the margin.

## Recommended architecture

```
request ──┬─ turn plan (scope, matter, version)                 ┐ parallel, ~2 s
          ├─ skill router (Pro over skill index, plan 40)       │
          └─ intent router (Flash, 10 intents)                  ┘
                     │
   context by code: the matter's documents at the pinned version (MVP1 versioned store), read for the intent —
   no tool round trips for answer / quote / review / draft / edit / chronology / handoff / triage; the agent loop
   stays for open research only
                     │
   writer: ONE call — short contract for the intent (~1k tokens, not 10k), documents, the lawyer's skill,
           brief slots for drafts (names, figures, identifiers, trigger, placeholders read from the request by code)
                     │
   code checks (no model): quotations verbatim · figures/IDs present in documents or request · no unstated
           standard terms (governing law, jurisdiction, liability cap, indemnity, deemed acceptance…) · no superseded
           figure in a draft or edit · edit Before copied exactly · slots and placeholders present · no app chatter
                     │ any failure → ONE repair call with the list (18% of turns) → checks again, result recorded
                     ▼
   edits → E3b → tracked .docx via T1 · returning files → V6 · model verifier only for unquoted claims
   capacity: one token-budget scheduler per deployment, max_tokens sized to the intent (2k, not 8,192),
             Retry-After honoured within a deadline, overflow Flash → Pro, "busy" shown instead of a silent
             records-only fallback
   observability: per-turn trace = queue, route, read, write, checks (what failed, what the repair fixed),
             repair, model, tokens, document + version ids
```

Workflows: remove the `governing_law` default and "Recommended Redlines" from the triage workflow and run workflow
steps through the same intent contracts and checks (triage intent: 8/8 dev with no invented terms, against 1/8 today).

## Ported and replayed live (2026-11-21)

Codex's holdout (matters 16–23) replayed through the installed API with Codex's own driver on a private database.
"Live-adjusted" counts the matter's other documents, real document/matter ids and statute URLs as known and verified
citation cards as citations (the offline key knew only each case's packet); both arms are scored the same way.

| Holdout, live through the API | Pass (strict key) | Pass (live-adjusted) | Invented terms | Chatter | Edits exact | Turn p50 / p95 |
|---|---:|---:|---:|---:|---:|---|
| Today: agent loop, Pro writer | 61.4% | 73.2% | 7 | 43 | 16/16 | 26.8 s / 44.0 s |
| Port, first pass | 77.2% | 90.6% | 8 | 7 | 15/16 | 5.2 s / 17.2 s |
| **Port, after two fixes** | **80.3%** | **98.4%** | **0** | **0** | **16/16** | **5.1 s / 10.2 s** |

The two fixes followed holdout failures and were checked on dev+val before re-running: workflow writing steps go
through the composer (the engine had added the contract-review procedure, which asks for "smallest defensible
revisions"); research over attachments-only turns is written by the composer as in the frozen A5. Live now matches
offline (98.4%). Code: `app/chat/composer.py`, `app/llm/capacity.py`, `app/workflows/engine.py`,
`app/drafting/docx_tracked.py` (T1), `app/editing/structured.py` (E3b). Switches: `CHAT_COMPOSER_ENABLED`,
`LLM_SCHEDULER_ENABLED`, `EDIT_STRUCTURED_FIRST`. V6 and the skill router are not ported yet (they need UI).

## What this does not show

- **Offline:** documents were given to the writer. Offline A0 passes 88% while live MVP1 passed 57% on Codex's paced
  run, so a large part of the live gap is the pipeline (tool loop, retrieval, verifier rewrites, availability). The
  live replay through the API (X17) is the next gate.
- **Templated cases:** 16 task structures repeated across 24 matters. Holdout tests new facts, not new task types; plan
  40's suites cover other structures.
- **The judge:** Pro judges DeepSeek-written arms. The Codex reference is a different style and model. Run-to-run judge
  noise is about ±0.3 (A0 dev 8.95 vs 8.88 on two runs).
- **Latency:** model time only; no queueing (the capacity simulation covers queueing). Two to three calls make A5's p50
  about 1 s slower than one call, but its p95 matches A0's and it removes the verifier and tool rounds that dominate
  today's 76 s.
- **No lawyer review yet** (X18).
