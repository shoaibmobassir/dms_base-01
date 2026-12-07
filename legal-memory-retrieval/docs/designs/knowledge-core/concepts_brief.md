# Precentis knowledge core

* **Author:** (unset: no git author is configured, and none was invented)
* **Date:** 2026-11-07
* **Baseline:** `mvp-v1` at `8d3bc46`. The audit is in `audit_2026-11-07.md`, in this folder.

## Overview

Precentis keeps a law firm's documents, versions and matters, and lets four kinds of reader search them:

- lawyers, on the search page and the documents list;
- Ask the Firm;
- the drafting Assistant and its features (tabular review, workflows, research);
- outside AI agents, through the context API and MCP.

The product promises one thing above everything else: each reader sees only what they are allowed to see, and gets the same answer from the same evidence.

The code does not keep that promise in a way that can be proved. The storage design is sound: one Postgres database with pgvector, a precomputed permissions table, and row-level security between firms. Nothing in this review argues for a new database, search engine or service. The defects are in how the pieces are joined:

- Search is done by at least eight code paths, not one.
- The rule for who may read what is pasted into about ten of them.
- When a call names no person, each copy allows the whole firm. At least one feature already reaches that state.
- No measurement covers all the paths.

This brief proposes a **knowledge core**: one place that decides what a reader may see, enforced by the database rather than by every developer remembering. A small set of ranking profiles sits on top of it, along with one harness that measures every path. Features outside the core may reach documents only through it.

## Analysis

Seven independent reviewers examined the hypothesis without seeing this conversation. All seven reported. Five needed a second attempt after a network error. The lenses were: skeptical architect, code facts, zoom-out, clarity, implementation readiness, structure, and inventive catalyst.

### 1. Problems that exist today

Each item is marked **verified** (checked in the code while writing this brief) or **reported** (one reviewer, with file references; not yet re-checked).

| # | Problem | Status | Evidence |
|---|---|---|---|
| L1 | **Tabular review sends documents behind ethical walls to the model.** Adding rows or columns creates `pending` cells. Opening a review that was never run sees pending cells and no lease, so it starts a run with `run_by = NULL`. `_readable(conn, None, …)` then lets every document through. Folder rows are not checked for access when they are added. | verified | `tabular/__init__.py:128`, `routers/tabular.py:123`, `tabular/runner.py:153-162`, `runner.py:266` |
| L2 | **The retrieval cache key leaves out the firm.** Calls with a named person are safe, because member ids belong to one firm. Calls with no person from two firms share cache entries. | verified | `retrieval/engine_v2.py:758`, `engine.py:134` |
| L3 | **Search has its own copy of the matter rule, without the firm check.** Row-level security catches this on the app login, but not on the owner login that workers use. | verified for `km/scope.py:19`; reported for `keyword.py`, `semantic.py`, `metadata.py`, `graph.py`, `storage/postgres.py:32`, `context/tools.py:184` | |
| L4 | **`doc_read` contradicts its own docstring.** The docstring says "missing member = no access" for project and library documents. The code allows them all. | verified | `api/acl.py:34-41` |
| L5 | **Row-level security can be bypassed.** It binds only the `precentis_app` login; no table uses `FORCE ROW LEVEL SECURITY`. Workers and jobs use the owner login. `connect("firm")` silently falls back to the owner URL when `APP_DATABASE_URL` is not set. | reported | `migrations/20261016d_rls.sql:189`, `db/connection.py:51-56` |
| L6 | **A person's MCP key can bypass the "closed to AI" setting on a matter.** The plain MCP `search` tool goes through `documents_list` and never checks `agents_allowed`. `search_context` does check it. | reported | `api/routers/mcp.py:281`, `agents/runtime.py:66,136` |
| L7 | **Vector search loses results for people behind walls.** HNSW returns its nearest neighbours first and the permission rule filters them afterwards. With no `ef_search` or `iterative_scan` set, a heavily walled person can get few or no results, silently. | reported | `storage/postgres.py:135`, `context/search.py:103`, `chat/tools/precedents.py:38` |
| L8 | **Permission changes can outlive the cache.** If the permission-version query fails, the cache key falls back to the constant `"unavailable"`, so cached results survive revoked access while that query keeps failing. | verified | `api/acl.py:53-54` |
| L9 | **Share links keep working after their creator is walled off.** | reported | `sharing.py:314` |

These are bugs, not architecture questions. They should be fixed before any restructuring, and each fix should come with a test.

### 2. Why the hypothesis changed

**"One retrieval pipeline" was the wrong unit.** Five reviewers said so independently.

- A title lookup, the documents list, find-in-document, ranked passages for Ask, and agent recall are different jobs with different speed budgets.
- Sending all of them through cross-encoder ranking slows the cheap ones and fills the core with switches. `engine_v2` already has eleven ranking channels controlled by environment variables.

What every path must share is **which documents this reader may see**, not the ranking. The revised core is:

1. **One readable set.** The question "may this principal see this chunk or document?" is answered in one place, and that place fails closed.
2. **A few named ranking profiles over that set.** For example:
   - `lookup`: titles, numbers and names, no model;
   - `list`: filters and full-text search, ordered by date or relevance;
   - `ranked`: keyword + vector + fusion;
   - `answer`: `ranked` plus the cross-encoder and evidence.

   A shallow profile returns the top of a deep one, so two readers never get contradictory results. Agents and Ask use the same profile.
3. **One measurement harness**, keyed by profile and by caller.

**"One permission check in Python" was too weak.** The 165 uses of `ACL_CLAUSE`/`doc_acl`/`doc_read` all come from one module. That did not stop L1, L3 or L4. A shared helper only works when every developer remembers to call it, which is the same weakness as today.

The reviewers proposed moving enforcement into Postgres:

- Set `app.member_id` on every connection, the same way `app.firm_id` is set now.
- Add row-level policies on `documents` and `chunks` that read the compiled `permissions` table and `visible_to` through a STABLE function, not a per-row `EXISTS`.
- Turn on `FORCE ROW LEVEL SECURITY`.
- Give workers and jobs a named login that is not the owner, and an explicit system principal.

A missing person then matches no rows. That covers raw SQL written in future, plan-38 code, and paths nobody has listed.

This is the one significant redesign the evidence supports. It has two risks that must be measured before it is adopted:

- Row-level policies block non-LEAKPROOF operators (`@@`, `ILIKE`) from being pushed down. That can stop the planner from using the GIN or text indexes.
- The pgvector ANN problem (L7) is not fixed by row-level security.

If the benchmark fails, the fallback is:

- a required `Principal` type (never `None`);
- a single query module that owns all SQL on `documents` and `chunks`;
- an import-linter rule and a release-time check that refuse SQL outside that module.

### 3. Trade-offs the hypothesis treated as unavoidable, and the fixes found

- **Permission filter vs vector recall.** Turn on pgvector's iterative index scan (`hnsw.iterative_scan`). Switch to an exact scan when the reader's readable share is small; the agent path already does this below 3,000 documents. Record "results requested vs returned" as a metric so a shortfall is visible. A per-chunk visibility key, compiled the same way `visible_to` is, is the option if iterative scans are not enough.
- **OCR findability vs trust.** Record how each chunk's text was produced and how confident OCR was; tesseract's TSV output gives per-word confidence, and `pdf.py:28-44` throws it away today. Low-confidence text can still help find a document. It is never used as a highlight or a quoted citation; the answer points to the page image instead. A missing tesseract becomes an alert, not an info log. Add Hindi and regional-language OCR packs.
- **Measuring reuse without asking lawyers.** Count observable events:
  - a retrieved passage reappears almost word for word in a draft saved later (compare hashes, not stored text);
  - a document opened from search is copied, used as a template, or linked to another matter;
  - a search is followed by an upload of a near-duplicate document. That is a "should have been found" miss.

  Define these now. The numbers only mean something once a pilot firm is using the product.
- **Outside-DMS permissions vs one model.** Feed outside permissions into the same compiler, intersected with the firm's own rules. An outside system can only narrow access. Principals that can't be mapped resolve to nobody. This is designed now so the core does not need another rebuild when connectors arrive; it is not built now.

### 4. The strongest counter-argument (zoom-out lens)

The real bottleneck is not the code. There is:

- no pilot firm;
- no question set judged by lawyers;
- no reuse data;
- no working CI;
- 31 known test failures, so "green" means nothing;
- a production build 35 commits behind `mvp-v1`;
- 43 routers of features, each one a permission surface.

The 98.9 % top-5 figure was measured on synthetic questions written from the corpus. Tuning a unified ranking against it risks building the wrong thing well.

This brief accepts the argument in part:

- Ranking work (moving the search page and documents list onto profiles) waits for a lawyer-judged question set.
- Permission enforcement does not wait. It is about safety, not relevance, and L1 is reachable today.

### 5. Implementation readiness

- **Plan 38 overlap.** The p38 branches do not touch `app/retrieval/`, `app/km/`, `app/context/`, `api/acl.py`, `routers/search.py` or `block_search.py`. Work there can start now. They do change `documents_router.py`, `auth/deps.py`, `access/*`, `tabular/*`, `workspaces/documents.py` and `tests/conftest.py`. Changes to those files must be ordered with the plan-38 owners. The tabular fix (L1) is small and should go first, with a note to the p38 sessions.
- **No safety net.** Before stage 1:
  - record the exact failing test IDs at `8d3bc46` and define "pass" as "no new failures";
  - run that check and the 20-check e2e inside `deploy/release.sh` until CI billing is fixed.
- **Evals.** Only `evals/aster_rowe_gold.jsonl` (181 questions) is current. Retire `retrieval_eval.py`, `gate.py` and `gate_baseline.json`, or mark them as stale.
- **Rollback.** Each caller move sits behind a per-caller switch (old / new / shadow). The row-level-security change is rehearsed on a private database clone first, never on the shared database.
- **Riskiest step: turning "no person" into "deny".** Get it wrong one way and it leaks across walls. Get it wrong the other way and workers, workflows, reviews and evals silently return empty. It ships only after:
  - every no-person caller is listed;
  - the system principal exists;
  - an adversarial leak suite covers requests and background jobs;
  - a dry run on a clone has passed.

## Goals vs. Non-Goals

**In-scope goals**
1. Fix L1–L9, each with a regression test.
2. One enforced readable set that fails closed on both firm and person, with an explicit audited system principal. The database-enforced version is adopted only if it passes the benchmark.
3. Ranking profiles. Agents (context API, MCP `search` and `search_context`) and Ask the Firm return the same evidence for the same question.
4. Delete the duplicates: `retrieve_legacy` and the channel modules only it imports; the pasted permission copies; the near-identical `_readable` helpers; the `d.body ILIKE` scan.
5. One harness that runs every path over live HTTP and reports, per profile and caller:
   - success on the current gold set;
   - citation correctness;
   - an adversarial leak suite (a walled member, a member with a private document, another firm's member, no person, a background job);
   - p95 latency and cross-encoder CPU;
   - "results requested vs returned".
6. Trace and metric labels by caller (`purpose`), so a slow or leaky result can be traced back to its caller.
7. OCR provenance and confidence on chunks; low-confidence text never quoted.
8. Release gate: a written baseline of known test failures, plus the harness and e2e checks in `release.sh`.

**Out-of-scope non-goals**
- New databases, search engines, graph stores or services.
- New connectors (Outlook, SharePoint, iManage, NetDocuments). The design of permission intake for them is in scope; building them is not.
- Reworking the ranking for the search page and documents list beyond replacing the `ILIKE` scan. This waits for a lawyer-judged question set.
- Find-in-document (`block_search.py`). It searches one open document in memory and stays separate on purpose.
- Merging plan 38 or the email PRs.
- Reuse dashboards. Only the events are defined and recorded.

## Alternatives Weighed

- **One ranking pipeline for every caller.** Rejected by five reviewers: it slows the cheap paths and turns the core into a set of switches. Replaced by a shared readable set plus profiles.
- **One permission helper in Python, enforced by convention.** Rejected: the current helper already exists and L1, L3 and L4 happened anyway. It is kept only as the fallback if the row-level-security benchmark fails, and then backed by an import-linter rule and a release-time check on SQL.
- **A full rebuild, or a separate search or vector engine.** Rejected: the audit and all seven reviewers found Postgres + pgvector + row-level security the right size. The defects are duplication and fail-open defaults, and both can be fixed in place.
- **A per-chunk visibility bitmap as the main permission mechanism.** Deferred. It is kept as the next step if pgvector's iterative scans and exact fallback do not fix the recall loss. It adds rewrite cost every time access changes.
- **Consolidating only after a pilot (zoom-out).** Accepted for ranking, rejected for permissions, which is a confidentiality problem that exists today.
- **Moving every caller at once.** Rejected: there is no CI and the test baseline is noisy. Callers move one at a time behind switches, with shadow comparison.

## Key Decisions & Staging for Next Steps

Proposed order. Each stage can ship and be measured on its own.

0. **Hotfixes:** L1 (tabular runs with no person), L2 (firm in the cache key), L4, L6, L8, each with a test. Notify the p38 sessions about the tabular change.
1. **Measure first, change nothing.**
   - Record the baseline of known test failures.
   - Build the harness across all paths on the Aster Rowe gold set.
   - Build the adversarial leak suite for requests and jobs.
   - Publish the baselines for success, citations, leaks, p95 latency and results returned.
2. **Benchmark row-level security on a private clone.** Policies on `documents` and `chunks` with `app.member_id`. Measure index use, p95 latency and recall against stage 1. Decide between database enforcement and the Python fallback.
3. **Introduce the principal, then fail closed.**
   - Add the `Principal` and system-principal types.
   - Give workers and jobs a non-owner login.
   - List every no-person caller.
   - Then make "no person" mean deny, on a clone first.
4. **Agents onto the `answer`/`ranked` profile**, in shadow first, so agents and Ask agree. Delete the pasted permission copies and `retrieve_legacy`.
5. **Vector recall fix:** iterative scan plus the exact fallback, and the "requested vs returned" metric.
6. **OCR provenance and confidence**, and language packs.
7. **After a lawyer-judged question set exists:** move the search page and documents list onto profiles.

**Decisions only the owner can make**
- Whether to freeze product surface outside the core (drafting, Word editor, tabular, workflows, research, the agent protocol, plan 38) while this work runs. The zoom-out reviewer recommends freezing it; this brief takes no position, because it is a business call.
- When a pilot firm or design-partner lawyer can supply 50–100 real questions.
- CI billing.
