# Plan 40 — Assistant quality program (experiments first)

Branch `mvp1/assistant-quality` (worktree `../precentis-mvp1-assistant`, from `precentis/mvp-v1` db630f78).
Started 2026-11-18.

## 0. Why

Lawyers reviewed the Assistant and rated it poor on: **drafting, editing, workflows, document update, version
matching and management, tracking (redlines / who changed what), and observability**. This plan turns each complaint
into something measured, compares several architectures for each layer on the same benchmark, and only then builds the
winner into MVP1. Rule from earlier work ([experiments before building]): every design gets a held-out seed it
was not tuned on.

## 1. What exists on MVP1 today (the baseline, "A0")

| Layer | Today | File |
|---|---|---|
| Turn routing | regex + optional model classifier → scope, mode, deliverable; may attach a playbook | `app/chat/turn_plan.py` |
| Agent loop | one model, ~24 tools, streamed, deadlines per tool, pause/resume for questions | `app/chat/agent.py`, `tools/schema.py` |
| Skills | 13 Markdown playbooks + 3 YAML workflows; picked by turn plan or the model via `list_workflows`/`read_workflow` | `app/playbooks/catalog`, `app/workflows` |
| Editing | plan → candidate paragraphs → span edits → verify (long docs); `edit_document` tool for chat | `app/editing/engine.py`, `tools/edit_tools.py` |
| Document update | `save_edits` writes a tracked-change .docx as a new version; drafts; locks | `app/documents/editing.py` |
| Version matching | custom properties stamped on Word check-out, exact SHA; otherwise the lawyer picks the document | `app/documents/docx_identity.py` |
| Version management | numbered versions, compare (paragraph/word diff), blame, restore, import of tracked changes as commits | `app/documents/editing.py`, `diff.py` |
| Workflows | YAML step engine; review engine (map over rules); tabular runner | `app/workflows/engine.py`, `app/review`, `app/tabular` |
| Observability | request ids, metrics, tracing module, chat events saved with the message | `app/observability`, `app/chat/events.py` |

## 2. What the reference products and repos teach (product level only)

Clean-room: requirements only; no code is taken from any repo, and Mike (AGPL) is not opened at all.
Sources: Harvey engineering blog posts, Legora product pages, LQ.AI README, Deep Agents README, the public Agent Skills
format (agentskills.io). Each requirement below is ours, stated without reference to anyone's implementation.

- R1 **Skills are files with a short description and a body loaded on demand.** Selection reads only descriptions; the
  body (instructions, checklists, examples) enters the context only when chosen. Skills are personal, team or firm
  scoped, versioned and lawyer-approved.
- R2 **Skills instruct; tools act.** A skill may say "verify citations" only if a verification tool exists.
- R3 **Two execution modes.** Deterministic workflows for repeatable high-stakes steps; a planning agent for open work,
  with a plan the lawyer can approve.
- R4 **Rule-parallel review.** Contract review against a playbook splits by rule; workers run in parallel; a lead
  reconciles overlapping edits (Harvey reports risk classification 59%→77%, redline rubric 53%→87%, latency +47%).
- R5 **Every element addressable.** Paragraphs/clauses carry stable ids so edits and citations point at them exactly.
- R6 **Edits are tracked changes tagged with why** (instruction, rule, skill), lightest touch.
- R7 **Every tool call, file access and model call is logged** with timing, tokens and cost, per turn.
- R8 **Build the benchmark before the feature**, all-pass grading on real tasks.

## 3. Architecture arms

Each layer is compared on the same cases. Names are ours.

| Layer | Arms |
|---|---|
| Skill selection | K0 turn-plan regex (today) · K1 BM25 over descriptions · K2 embeddings (MiniLM, local) · K3 LLM router over all descriptions · K4 hybrid: embeddings top-k → LLM pick · K5 agent-pulled (index in system prompt, `load_skill` tool) |
| Skill loading | L0 nothing / today's playbook attach · L1 all skills in the prompt · L2 progressive (description index, body on demand) |
| Editing | E0 plan/candidates/edit/verify (today) · E1 anchor-quote ops in one call · E2 whole-document rewrite + diff · E3 deterministic-first router (renames, replaces, numbers, dates by code; E0 for the rest) · ×model Flash vs Pro |
| Version matching | V0 custom property + exact SHA (today) · V1 normalised-text hash · V2 title/filename · V3 paragraph-shingle similarity · V4 cascade V0→V1→V3 with thresholds and a "newer/older/sibling" relation |
| Workflow execution | W0 one agent loop · W1 deterministic DAG with model steps · W2 orchestrator + per-rule workers + reconcile |
| Redline output | T0 today's `_edit_docx` tracked mode · checked for Word fidelity |

## 4. Benchmark suites (400 cases)

Corpus: realistic matter packs from `scripts/legal_docs.py` / `legal_packs.py` (engagement letters, SPAs with three
drafts, pleadings, witness statements, memos, minutes…), generated from fixed seeds. **Dev seeds** for design,
**holdout seeds** never looked at until the decision run.

| Suite | Cases | What is measured | Model? |
|---|---|---|---|
| S1 Version identification | 60 | document top-1, version exact, relation (identical / edit of vN / older / sibling-same-template / unrelated), false-match rate | no |
| S2 Version operations | 30 | compare = gold change set; three-way concurrent edit → conflicts found, clean merges correct; restore exact | no |
| S3 Tracking / redline fidelity | 40 | tracked .docx: accept-all = target text, reject-all = original, styles/numbering kept, author/date set, XML opens, one revision per change | no |
| S4 Editing | 70 | edit recall, precision, unintended changes (must be 0), defined-term/number consistency, latency, tokens | yes |
| S5 Drafting | 30 | template fill: no blank left, no invented fact, defined before use; precedent adaptation: required changes made, rubric score (Pro judge) | yes |
| S6 Skill selection + loading | 90 | top-1 accuracy, "no skill" accuracy, multi-skill recall, prompt tokens, selection latency | some |
| S7 Workflows | 30 | playbook review: rule coverage, risk-classification accuracy vs seeded deviations, redline acceptance; chronology/table completeness; time | yes |
| S8 Live assistant (HTTP) | 30 | right tool path, answer correct, citations valid, time to first token, total time | yes |
| S9 Observability | 20 | each turn: trace id, every tool/model span with ms, tokens, cost, model, errors, version ids touched | no |

Total 400. Latency (p50/p95) and tokens are recorded for every model-using case.

## 5. Experiments, in order

| # | Experiment | Hypothesis | Status |
|---|---|---|---|
| X1 | S1 V0–V6 | content cascade finds the right document and version where properties are stripped (email, Save As, PDF) | done: V6 banded, 100% final / 0 false auto-attach (holdout) |
| X2 | S3 on T0 | today's tracked output keeps accept/reject exactness and styles | done: T0 fails on numbered clauses + stacked ids; T1 100% (holdout) |
| X3 | S6 K0–K4 | hybrid beats regex on paraphrased requests at < 1 s | done: refuted — model router over full index wins (95.6%, 0 wrong); hybrid 86.7% |
| X4 | S6 L0–L2 | progressive loading keeps quality of all-in-prompt at a fraction of tokens | |
| X5 | S4 E0–E3 | deterministic-first removes most unintended edits and halves time on global changes | done (exact-gold kinds): E3b 97% vs 86%, 2.3× faster; judgement edits pending (X5b) |
| X6 | S4 Flash vs Pro | Pro worth it only for semantic rewrites | |
| X7 | S2 merge | three-way merge on paragraph ids finds every conflict | |
| X8 | S7 W0–W2 | rule-parallel beats one loop on coverage at acceptable time | |
| X9 | S5 drafting | template fill via structured blanks never invents facts | |
| X10 | S8 live, best arms combined vs A0 | end-to-end improvement survives the real API | |
| X11 | S9 | every turn fully traced | |
| X12 | Holdout run of the chosen architecture | no regression on unseen seeds | |

## 6. Decision rules

- Unintended edits, false version matches, permission leaks: must be 0 on holdout; any arm that is not is out.
- Then quality metric of the suite; then p95 latency; then tokens.
- A gain on dev that does not hold on holdout is not a gain.

## 7. Harness

`evals/p40/` — `corpus.py` (seeded packs), one `s*_*.py` per suite, results to `evals/p40/results/<suite>_<seed>.json`
+ `.md`. Model calls through the deployment's Azure endpoint; writer DeepSeek-V4-Flash, judge DeepSeek-V4-Pro (judge
differs from writer). The Flash deployment allows ~125k tokens/min: model suites run paced, never back to back with
other evals.

## 8. Log

- 2026-11-18: plan written. Baseline map (§1), reference review (§2), arms (§3), 400-case design (§4).
- 2026-11-18 **X1 / S1 version identification** (`evals/p40/s1_version_match.py`, results `evals/p40/results/s1_*`).
  10 query kinds × 6 on dev (seeds 1–3), 10 × 6 on holdout (1001–1002), thresholds frozen from dev.
  Holdout: V0 today 50.0% (fails every re-save, email round trip, counterparty markup, PDF, rename); V1 +text hash
  80.0%; V4 IDF-shingle cascade 90.0% with 2 false matches; V5 revision-aware + "own text kept" 96.7% with 2 false
  matches (same client, same kind of document, other matter — not separable by text); **V6 banded 100% final,
  0 false auto-attaches, 91.7% right with no question, lawyer asked 5/60, p95 46 ms. Decision: V6.**
  Reading tracked files with changes rejected is what makes counterparty markups match (3/6 → 6/6).
  Scale note: the brute-force scan is per firm library; production needs an index (pg_trgm or MinHash LSH) — S1-scale.
- 2026-11-18 **X2 / S3 redline fidelity** (`evals/p40/s3_redline_fidelity.py`, arm `evals/p40/arms/redline_t1.py`).
  9 kinds, 90 cases per run. Holdout, T0 today → T1: word-level 52% → 100%; marked/changed characters 25.4× → 1.0×
  (numbered clauses 55×); formatting of unchanged words kept 52% → 100%; tabs written as real tabs 52% → 100%;
  stacked Assistant edits with unique revision ids 0/10 → 10/10; accept/reject exactness 100% both.
  Root causes: a `w:tab` after the clause number ("4.1⇥…") makes every numbered clause "complex" → whole paragraph
  struck and retyped with a literal tab and the last run's formatting; revision ids restart at 9001 on every save
  (duplicates once the file holds earlier Assistant changes). **Decision: T1, port into `app/drafting/docx_tracked.py`.**
  Also found: table-cell paragraphs have no paragraph id (0% editable: chronologies, schedules, checklists) → X2b;
  the writer leaves `xmlns:nsN="urn:precentis:edit"` on every paragraph (harmless to Word, clean up).
- 2026-11-18 **X3 / S6 skill selection** (`evals/p40/s6_skill_select.py`, data `evals/p40/data/skills.py`: 28 skills =
  16 shipped + 12 planned; 90 requests, dev = even, holdout = odd). Holdout (45, thresholds from dev):
  K0 today 15.6% exact (nothing selects a skill automatically); K1 BM25 64.4% (6 wrong skills loaded); K2 MiniLM 57.8%
  (9 wrong); K3 Flash router over all descriptions 93.3% (3 wrong), p50 1.9 s, 1.1k prompt tokens; **K3p Pro router
  95.6%, 0 wrong skills loaded (its 2 misses are safe "no skill"), p50 2.2 s**; K4 MiniLM top-8 → Flash 86.7% (the
  shortlist drops the right skill). **Decision: model router over the description index (Pro), run in parallel with
  the turn plan, chosen skill shown as a removable chip.** Catalogue defect: 3 tasks exist twice (playbook + workflow:
  cease-and-desist, contract triage, MSA review) — merge. At ~250 skills the index is ~10k tokens → shortlist top-20.
- 2026-11-18 **X5 / S4 editing, exact-gold tasks** (`evals/p40/s4_editing.py`; 7 kinds × 5 per seed; Flash).
  Fresh holdout seed 1002 (nothing tuned on it): E0 today 86% exact, 6 unintended changes, misses occurrences in
  plain renames (e.g. half of "Subscription Price"), p50 6.3 s, 2.6 calls, 1.3k tokens; **E3b deterministic-first
  (one small call → structured edit → code; company short names derived by code; judgement edits fall back to E0)
  97% exact, 1 unintended, p50 2.7 s, 1 call, 0.3k tokens.** Holdout 1001: E0 86% (4 unintended), E1 one-call 54%
  (14 tasks with unintended changes — rejected), E3 86% with 0 unintended. Gold fix during dev: a party's new name
  also changes its short form (both engines did this; the first gold did not). Open: "Delete clause 4" where two
  paragraphs are numbered 4 → must ask, not guess (E0 deleted 4 wrong paragraphs). p95 ≈ 50 s in every arm is the
  125k TPM quota under 4 parallel workers — a production capacity limit, not an architecture property.
  Not yet measured: judgement edits (make mutual, tighten, redraft) — needs the Pro-judged set (X5b).
