# Plan 45: Version history that beats every DMS

Owner: Claude (orchestrator: experiment design, decisions, scoring, heavy runs, merges).
Workers: Codex (backend tasks with a fixed spec and a test), Cursor (frontend and interactive edits).
Start state: `docs/experiments/2026-11-28-version-history.md`. Flag `ASK_VERSION_HISTORY` is off.

## End goal

A lawyer asks "what did clause X say on date D, what changed since, and who changed it", and Ask answers from the right version or amendment, quoting its exact words, citing that version, and never giving superseded text as the current text. The proof is a public scorecard where only an earlier version or a later amendment holds each answer.

Gate for turning the flag on by default (all must hold):

| Metric | Gate |
| --- | --- |
| As-of answer correct (value and date) on the contract-chain set | ≥ 90%, and above the Utopia sidecar on the same questions |
| Superseded text given as current | 0 |
| Quote gate: every cited version quote appears verbatim in that version | 100% |
| No regression on the km_live_eval set with the flag on | Within ±1 pt; router false positives ≤ 2% |
| Added latency p95 on history questions | ≤ 400 ms |

## Rust services are handled as a sidecar

Utopia is published as a container (`ghcr.io/deeplethe/utopia:0.1.0-rc9`, Apache-2.0) and supports Azure and OpenAI-compatible models. We run it next to our stack with its own Postgres (`docker compose --profile app up -d`, DB bound to 127.0.0.1:1517) and talk to it over HTTP and MCP. Nobody builds Rust, and none of its code enters our repo. It serves as a baseline to beat, and as an optional service if it wins on something we can't match.

## Experiments, in order

Each one runs on a private DB clone (`createdb -T legal_memory_golden`), never on the shared `legal_memory`. Run `var/guard.sh` or check the DB name before any migrate or test. Each run writes results to `evals/version_history_<date>/` and a row in the Log below.

### E1. A gold set where only history holds the answer (Claude) — blocks E4 and the flag decision
- **E1a, public chain.** Fetch the Blackbaud HQ lease and its 13 amendments from EDGAR with Utopia's `scripts/bench/corpora/contracts/fetch.py` (data only; set a generic SEC user agent, not the user's email). Write our own 18+ as-of questions and gold answers from reading the filings. Do not copy Utopia's question file.
- **E1b, stripped seed set.** On a clone, remove the narrating documents (board minutes, engagement letters, the "supersedes 35%" sentences) for 30 multi-version documents, so only the stored versions hold the history.
- **Scoring.** Value correct, date correct, version or amendment cited, superseded-at-1, quote verbatim. Use a judge from a different model family than the writer.

### E2. Amendment chains as one timeline (Codex builds, Claude decides) — biggest product gap
In a DMS an amendment is usually a separate document ("Amendment No. 3 to Lease"), not a new version. Our timeline only follows `document_versions`.
- Link amendments to their base agreement: detect "Amendment No. N to <title>", "amends clause X of the Agreement dated D", and share the matter.
- Build one timeline per agreement family: base text, then each amendment's edits to named clauses, ordered by effective date.
- Measure link precision and recall on E1a (13 known links) and on seeded matters.

### E3. Effective dates, the second clock (Codex)
- Extract per version or amendment: effective date, signing date, recorded time. Regex first, LLM fallback that must quote the date it reads.
- An as-of question picks by effective date. A "what did we know on D" question picks by recorded time.
- Measure date accuracy against E1a gold, and as-of correctness with and without effective dates.

### E4. Head-to-head with the Utopia sidecar (Claude)
- Stand up Utopia locally with the Azure gateway model. Ingest E1a and E1b into a fresh Utopia base for each run (its own rule: new base per run, at least 2 runs).
- Ask both systems the same questions. Score with the same judge.
- Record cost, ingest time and answer latency. Decide: beat it in our code, or keep it as a sidecar for fact timelines.

### E5. Section alignment repair (Codex)
21 of 90 multi-version documents get no change records.
- Align by clause number, then heading, then sequence similarity (difflib on token runs), so a renumbered clause still chains.
- Measure the share of multi-version documents with records and the share of correct chains on a 30-pair hand check. Target ≥ 95% coverage with ≥ 95% correct chains.

### E6. History for unscoped questions (Claude)
Today history attaches only to documents the normal search already returned. A question that names a superseded term ("the 35% cap") cannot find a document whose current text says 50%.
- Compare (a) reading versions at query time with (b) indexing change records as their own chunks with their own embeddings in a side table on a clone.
- Measure recall on E1b topic-only questions, latency, and index size.

### E7. Regression and router (Codex runs, Claude reads)
- Run km_live_eval with the flag on and off through live HTTP.
- Label 200 real-looking non-history questions and measure router false positives.

### E8. Version diff in the answer (Cursor)
- A "version history" citation chip that opens the document viewer on a side-by-side or inline diff of the cited section (v1 → vN), with the version, date and author.
- Follow the existing citation and highlight patterns from plan 37. No new design system.
- Accept when a lawyer can go from the answer to the exact changed words in one click, at phone width too.

## Work split and branches

| Worker | Branch / worktree | Tasks | Done when |
| --- | --- | --- | --- |
| Claude | `p45/history` | E1, E4, E6, decisions, scorecard, merges | Gate table filled |
| Codex | `p45/codex-chains` | E2, E3, E5, E7 runs | Each task's test passes and its eval number is in the Log |
| Cursor | `p45/cursor-diff` | E8 | Playwright check on the clone passes |

Rules for every worker:
- Own branch and worktree, own DB clone (`legal_memory_p45_<worker>`), own API port (Claude 8021, Codex 8031, Cursor 8041).
- No migrations on shared DBs. New tables only in a migration reviewed by Claude.
- Clean-room: no Mike code (see root CLAUDE.md). Utopia and Semantica are used only as running services or as data fetchers, never as code templates.
- Hand back: branch name, the commands that reproduce your number, and the number.

## Order

1. E1 and E5 in parallel (Claude and Codex). E8 can start on fixtures (Cursor).
2. E2 and E3 (Codex), with E4 running alongside (Claude).
3. E6, then E7.
4. Decision: flag on by default, or not. Release goes through `release/` branches as before, never from an experiment worktree.

## Log

| Date | Experiment | Result | Decision |
| --- | --- | --- | --- |
| 2026-11-28 | Change records vs current index vs Semantica, corpus-wide | 90-94% vs 0% vs 53-59% joint hit@5 | Keep change records; drop Semantica |
| 2026-11-28 | Live Ask, flag on vs off, MTR-2026-10000 | Same answer; flag on cites the actual Version 1 clause | Need E1 before default on |
| 2026-11-28 | E5 · `p45/codex-chains` | Records 69/90 → 90/90. Hand check 30/30. The 21 recovered histories contain date or signature changes. | Coverage and audit targets met on this clone |
| 2026-11-28 | E2 · `p45/codex-chains` | Public exhibits 13/13 link precision and recall. Seeded controls 6/6 link precision and recall, with zero links across 10 existing pleading controls. | Keep same-matter linking and dated disambiguation for further gold testing |
| 2026-11-28 | E3 · `p45/codex-chains` | 14/14 stated effective dates, 14/14 stated signing dates, and one correct unknown. Live as-of 24/24 vs 6/24 with filing time alone. All 24 cited excerpts were verbatim. | Keep the flag off pending E1/E4/E7 and rollout decision |
