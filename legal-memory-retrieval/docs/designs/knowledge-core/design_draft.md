# Precentis knowledge core: one fail-closed read boundary

*   **Author:** (unset: no git author is configured, and none was invented)
*   **Status:** Draft
*   **Date:** 2026-11-08
*   **Inputs:** `concepts_brief.md` and `audit_2026-11-07.md` in this folder; owner decisions of 2026-11-07 (selective freeze, hotfixes first, database enforcement only if its benchmark passes) and 2026-11-11 (section 1 approved with eight refinements).

--------------------------------------------------------------------------------

## Overview

Precentis holds a law firm's documents, versions and matters. Several kinds of reader search them:

*   lawyers, on the search page and the documents list;
*   Ask the Firm;
*   the drafting Assistant and the features it drives (tabular review, workflows, research);
*   outside AI agents, through the context API and MCP.

Every one of these readers relies on one promise: you see only what you are allowed to see.

This design gives the product a **knowledge core**. It is one boundary that answers "may this principal read this document or passage?" and fails closed when no person is named. A small set of named ranking profiles sits on top of it, and one harness measures every path through it.

Storage stays as it is: Postgres, pgvector, the precomputed `permissions` table, row-level security between firms, and one worker. This design changes how reads reach that storage, not where data lives.

## The Problem

The permission rule is applied by convention, not by structure. The audit and seven independent reviewers found:

*   **At least eight read paths over the same passages** (the audit's five search engines, plus the documents list, chat tools and research), with the matter rule hand-copied into 13 files (`grep -l allowed_members app`). Some copies leave out the firm check (`km/scope.py:19`, `storage/postgres.py:32`, `retrieval/keyword.py`, `semantic.py`, `metadata.py`, `graph.py`).
*   **"No person named" means "the whole firm"** in every copy. In `api/acl.py` it also skips the firm filter.
    *   Row-level security binds only the `precentis_app` login, and no table uses `FORCE ROW LEVEL SECURITY`.
    *   Workers and jobs use the owner login, which bypasses it.
    *   56 function parameters named `member_id` default to `None` (an AST count of `app/`; 59 including `actor` and `viewer`).
*   **The convention has already failed nine times.** The hotfix branch has fixed these:

    | Bug | What happened |
    |---|---|
    | L1 | Tabular review sent documents behind ethical walls to the model |
    | L2 | Firm-blind cache keys |
    | L4 | `doc_read` contradicted its own docstring |
    | L6 | A personal API key could reach matters closed to AI |
    | L8 | Stale permissions could be served from the cache |
    | L9 | A document made private stayed open through share links |
    | L10 | A revocation that committed out of order left the cache epoch unchanged |
    | L12 | In every firm but the first, a document made private never moved the cache epoch |
    | — | An expired grant kept reading for up to 10 minutes (now 15 s) |

    Each of these was a new path that forgot, or bent, the rule. The next feature will hit the same trap unless the rule is enforced in a way a developer cannot bypass by accident.
*   **Agents and lawyers can get different evidence for the same question.** The context API ranks over `c.tsv` with its own SQL, Ask over `km/passages`, and the Assistant over `engine_v2`.
*   **Vector search can silently starve people behind walls.** The HNSW index returns its top rows before the permission filter runs. No setting or metric covers this.
*   **Row-level security already costs the keyword index (L11, measured 2026-11-11).** On the request login, the firm policy stops Postgres using the GIN index for `tsv @@` (the operator is not `LEAKPROOF`), so every keyword search scans all passages. On the 36,752-passage clone: 0.5 ms with the index against 44 ms without, warm; 26 ms against 0.9–8.3 s cold. The cost grows with the corpus.
*   **Nothing measures the whole surface.**
    *   Latency figures are from September.
    *   No test runs every path as a person behind a wall.
    *   CI is off.
    *   The test suite has known failures that nobody has listed.

**The proposed solution:**

*   Make one boundary the only way to read documents and passages. Request and job logins lose direct read access to the core tables; they read only through owner-rights candidate functions that apply the rule with index-friendly predicates. A bypass then fails in the database, not in review.
*   Require an explicit principal on every read: a person, or an audited system job. Never `None`.
*   Put named ranking profiles on top, so agents and Ask share evidence while title lookup stays cheap.
*   Measure every path for leaks, recall and latency before and after each change.

## Principles

These come from the owner's decision of 2026-11-11 and bind every section below.

*   **Security is not traded for speed.** Measurement decides *how* the rule is enforced, never *whether*. Row-level policies were measured (L11) and lose the keyword index, so the design uses the equally strict alternative: revoked table access plus owner-rights candidate functions, tested independently. A weaker rule is not an option.
*   **Fail closed by default.** Missing principal, unreadable permission state, stale outside permissions, unknown job: each one yields nothing, plus an audit event.
*   **Checks that catch different faults.** Check 1 applies the rule inside the query. Check 2 re-checks every id on the way out and catches plumbing and cache faults (a path that skipped the boundary, stale cached rows); it cannot catch a wrong rule, because it uses the same rule. Rule errors are caught by an **independent test oracle**: a second implementation of the plain-English rule, written separately in test code, that the leak suite compares with the core for every principal and document.
*   **Simplicity and one owner.** There is one rule, one module, and one place to change it. The module has a named owner, and changes to it are reviewed against the leak suite.
*   **Measured, not assumed.** Code that exists is not proof of correctness. A stage is complete only when:
    *   its critical journeys pass end to end;
    *   its security and regression tests pass;
    *   it meets its measured performance goals.

## Goals

Each goal is pass/fail and measured by the harness in stage 1. G1–G4, G8, G9 and G10 are firm. G5–G7 are **provisional**: stage 1 measures the baseline and confirms or revises their numbers, with evidence, before stage 2 begins.

1.  **No leaks: G1.**
    *   **Who:** the adversarial suite runs every read path as each of these principals:
        *   a member behind an ethical wall;
        *   a member who is not a reader of a private document;
        *   a member of another firm;
        *   no principal;
        *   a background job for firm A reading firm B;
        *   an AI key on a matter closed to AI;
        *   a revoked key;
        *   a deactivated member.
    *   **Which paths:** search page, documents list, Ask, Assistant tools, context API, MCP `search`/`fetch`/`search_context`/`get_item`, tabular review, workflows, review, research, share links, and the retrieval cache.
    *   **Pass:** zero forbidden documents or passages returned, quoted, cited, counted, sent to a model or cached.
2.  **Fail closed: G2.**
    *   A read that names no principal returns nothing and writes an audit event. In production it raises an error instead.
    *   There is no unrestricted reader across the whole system. Each background job has its own system principal, which declares:
        *   an identity;
        *   one firm;
        *   a purpose;
        *   the smallest set of tables and rows it may read;
        *   an audit trail of each run.
    *   A job that needs several firms runs once per firm, each time with that firm's principal.
3.  **One rule: G3.**
    *   No SQL reads `documents`, `chunks`, `document_versions` or `permissions` except through the core's candidate functions.
    *   A release check fails the build on a new occurrence.
    *   Pass: zero occurrences outside an allow-list. The allow-list shrinks with each stage and is empty at the end.
4.  **Agents and Ask receive the same evidence: G4.**
    *   **One function.** The context API, MCP `search_context` and Ask all call the `answer` profile with the same principal, scope and filters. A structural test checks the call.
    *   **Same top 10, in one index state.** Within one process and one index state, the two entry points return identical passage ids, in the same order, with the same scores. A determinism test checks it.
    *   **Generated text may differ.** Only the evidence must match.
    *   **Ordering and index changes:** ties break on fixed ids. A re-embed or index rebuild may change results; that is expected, and the harness re-baselines after one (Technical Plan §6).
5.  **No loss of recall: G5 (provisional).** On the Aster Rowe gold set (181 questions), measured per path:
    *   top-5 hit rate falls by no more than 1 point against the stage-1 baseline;
    *   first-place rate does not fall.
6.  **People behind walls are not starved: G6 (provisional).**
    *   For a member who can read 10 % of the firm, a search that asks for 60 passages returns at least 57 whenever 60 readable matching passages exist.
    *   Every search records "requested vs returned" as a metric.
    *   Vector recall is measured against an exact (non-index) search over the same readable set.
7.  **Latency inside budget: G7 (provisional).**
    *   **Where it is measured:** p95 per profile on the production host shape (2 uvicorn workers, CPU models, the Aster Rowe corpus), at 1, 4 and 16 concurrent requests, excluding the answer writer.
    *   **What is reported:** the authorization overhead (time with the rule minus time without it), measured separately.

    | Profile | Provisional ceiling | Change against the stage-1 baseline |
    |---|---|---|
    | `lookup` | 300 ms | no worse than +10 % |
    | `list` | 800 ms | no worse than +10 % |
    | `ranked` | 1.5 s | no worse than +10 % |
    | `answer` | 3 s | no worse than +10 % |

    A profile that misses its ceiling at baseline gets its own ticket; it does not block the boundary.
8.  **A release gate that means something: G8.**
    *   **The 30 failures at `8d3bc46` are gone (2026-11-11).** 28 came from a test-database clock 5.7 days behind the host; the suite now stops when the clock is more than 5 s off. Two were environment-dependent tests, now fixed. `tests/known_failures.txt` is empty and may only stay empty or list non-security tests temporarily.
    *   **Security tests are never allow-listed.** Tests for authentication, tenant isolation, permissions and revocation must pass before any production deploy. The gate refuses an allow-list entry whose test file matches these areas.
    *   **The gate refuses a release on:**
        *   any new failure;
        *   any leak in G1;
        *   any revocation test failure in G9;
        *   any recall regression in G5 (deterministic on a fixed gold set).
    *   **Latency (G7) is not a per-release gate.** It is too noisy on one host; it is checked at each stage exit and on a nightly run.
    *   **Who runs it:** `deploy/release.sh` runs the gate until CI is billed (`scripts/release_gate.py`, built in stage 0).
9.  **Revocation takes effect, with a stated bound: G9.**
    *   Once a permission change has committed, no read that starts afterwards returns the revoked material. Permission changes include:
        *   a screen;
        *   a removed grant or team member;
        *   a document made private;
        *   a deactivated member;
        *   a revoked key;
        *   a matter closed to AI;
        *   an expired grant.
    *   This holds for every path, the cache, share links and running jobs.
    *   A request already past its final check may complete once. Its window is bounded and measured, and must be at most the `answer` p95.
    *   Race and delayed-sync tests prove both statements (Technical Plan, "Revocation").
10. **Every journey works end to end: G10.** No stage of the migration is complete until these pass their critical journeys, live over HTTP against a migrated clone:
    *   search;
    *   documents list;
    *   Ask;
    *   Assistant;
    *   MCP and context API;
    *   tabular review;
    *   workflows;
    *   share links;
    *   ingest, embedding and the access refresher.

## Non-Goals

*   New databases, search engines, vector stores, graph stores or services.
*   New connectors (Outlook, SharePoint, iManage, NetDocuments). The core is designed so outside permissions can only narrow access; building connectors is out of scope.
*   Relevance tuning of the search page and documents list. That waits for a question set judged by lawyers. The only change is replacing the `ILIKE` scan of `d.body`.
*   Ranking changes judged only on synthetic questions.
*   Find-in-document (`documents/block_search.py`). It searches one open document the reader already holds.
*   Merging plan 38 or the email PRs (see "Selective freeze").
*   Reuse dashboards. Only the reuse events are defined and recorded.
*   OCR language packs and confidence scoring. These are part of the knowledge core plan, but tracked as a separate design so this one stays about the read boundary.

## Selective freeze (confirmed by the owner, 2026-11-11)

The stage-5 review proposed narrowing the freeze to the rule, connection and auth files once stage 3b ships. The owner has not changed the confirmed scope, so it stands until stage 4 ships.

*   **Frozen until stage 4 ships.** Any change to the following, from any branch, including plan 38:
    *   `app/access`
    *   `app/api/acl.py`
    *   `app/auth/deps.py`
    *   `app/tabular`
    *   `app/workspaces/documents.py`
    *   `app/api/routers/documents_router.py`
    *   `app/sharing.py`
    *   `app/context`
    *   `app/km`
    *   `app/retrieval`
    *   `app/db/connection.py`
    *   `app/db/firm_context.py`
    *   `app/agents/runtime.py`
    *   any new SQL that reads the four core tables
*   **Allowed.** Isolated work that cannot bypass or destabilize the boundary may continue: UI, drafting, the Word pane, and research providers that read no firm documents.
*   **Shared files.** Before anyone edits a file that is shared but not frozen, its owner is agreed in writing, in the plan's log.
*   **Security hotfixes** to frozen files are allowed. Each needs a regression test and must be announced to the plan-38 sessions.

## Open Questions

*   **Where enforcement lives: decided.** Measurement on 2026-11-11 (L11) showed row-level policies lose the keyword index. The core uses owner-rights candidate functions with the request and job logins' direct table access revoked (Technical Plan §4). Stage 2 benchmarks that one mechanism; if it misses its criteria, the owner decides the next step with the numbers in hand.
*   **Agent cost budget.** `app/resilience/rate_limit.py::check_rate_limit` already exists; what is open is the values (a per-key rate and a cross-encoder CPU budget for `answer`), which depend on the expected pilot load (business input). Until then the existing per-key limits apply.
*   **The lawyer-judged question set (owner).** When a pilot firm or design-partner lawyer can supply 50–100 questions. This gates ranking work, not this design.

## Critical User Journeys (CUJs)

### CUJ 1: A lawyer behind an ethical wall searches

*   **Given**: Member M is screened from matter X. X holds a document that matches M's query exactly.
*   **When**: M searches on the search page, filters the documents list, asks Ask the Firm, and asks the Assistant.
*   **Then**:
    *   No surface shows, quotes, cites or counts X's document.
    *   M still receives a full set of results from matters M can read; G6 holds.

### CUJ 2: An AI client uses a person's key

*   **Given**: Member M has a personal key. Matter Y is closed to AI. M can read Y in the browser.
*   **When**: An AI client calls MCP `search`, `fetch`, `search_context` and `get_item` with M's key.
*   **Then**:
    *   Y's documents are answered exactly as if they did not exist.
    *   The audit trail records the key and every item returned.

### CUJ 3: A background job runs

*   **Given**: A tabular review, a workflow run or a re-index job runs outside a request.
*   **When**: The job reads documents.
*   **Then**:
    *   It reads either as the person who started it (tabular, workflows) or as a named system principal (re-index, ingest).
    *   A job with neither reads nothing and writes an audit event.
    *   No job reads across firms.

### CUJ 4: Access is revoked

*   **Given**: Member M has read matter Z and has cached results from it. A share link made by M includes a document on Z.
*   **When**: A manager screens M from Z, or the document's author makes the document private.
*   **Then**:
    *   M's next search, cached or not, excludes Z.
    *   The link stops showing the document.
    *   No path serves a result cached before the change.

### CUJ 5: Agents and lawyers agree

*   **Given**: Member M and an agent holding M's key both ask "what notice period applies to the Penhallow lease?"
*   **When**: Both requests run.
*   **Then**: Both receive the same ranked evidence (passage ids, order and scores) under the same profile version and index state. Their written answers may differ.

### CUJ 6: Release

*   **Given**: A change to anything under the core.
*   **When**: `deploy/release.sh` runs.
*   **Also**: any authentication, tenant-isolation, permission or revocation test fails, even one listed in `known_failures.txt`.
*   **Then**:
    *   The release is refused on a new test failure, a leak, or a recall or latency regression beyond the goals.
    *   The refusal names the path and the principal.

--------------------------------------------------------------------------------

## Technical Plan

### 1. Shape

```text
 callers:  search page · documents list · Ask · Assistant tools · context API · MCP
           tabular · workflows · share links · ingest/embedding · evals
                              │  every call carries a Principal (never None)
                              ▼
 ┌──────────── app/knowledge (the core; one owner) ──────────────────────────────┐
 │  profiles      lookup │ list │ ranked │ answer      (ranking only, no rule)   │
 │                              │  ids + scores                                 │
 │  boundary      calls candidate functions           ── check 1 (in the query)  │
 │                re-checks every id returned         ── check 2 (plumbing/cache)│
 │                cache (key: firm, principal, acl_version, profile_version)     │
 └──────────────────────────────┬────────────────────────────────────────────────┘
                                ▼  login: precentis_app (requests) / precentis_worker (jobs)
 ┌──────────── Postgres ─────────────────────────────────────────────────────────┐
 │  firm RLS on every tenant table (exists today)                                 │
 │  documents, chunks, document_versions, permissions: no direct SELECT for the   │
 │    app and worker logins; read only through kc_* SECURITY DEFINER functions    │
 │  owner login: migrations, the compile functions, the job dispatcher            │
 └────────────────────────────────────────────────────────────────────────────────┘
```

The core has three parts and nothing else:

*   **The principal.** Who is reading.
*   **The boundary.** What that principal may read: applied in the query, re-checked on the way out.
*   **The profiles.** How the readable material is ranked.

Ranking code never sees a forbidden row, so a ranking change cannot cause a leak. A boundary change cannot alter ranking except by changing the readable set.

### 2. Authorization model: one rule

A principal *P* may read a document *D* (and its versions and passages) only if all of these hold:

1.  **Firm.** `D.firm_id = P.firm_id`, and the firm is active.
2.  **Home.**
    *   **Matter:** the matter is open to the firm or lists *P* as allowed, and *P* is not screened from it.
    *   **Firm library:** readable by the firm.
    *   **Project or personal library:** *P* is on the compiled reader list; an empty list means nobody.
3.  **Document privacy.** `D.visible_to` is NULL, or contains *P*. Privacy only narrows.
4.  **Not archived**, unless the path is one that shows archived documents to their readers (the document page).
5.  **AI keys.** If *P* reads through any key, the matter allows AI (`matters.agents_allowed`).
6.  **Jobs.** If *P* is a system job, it reads only its own firm, and only through the functions its registry entry names (§3).

Any part that cannot be evaluated counts as false. Outside sources (future connectors) may only narrow this rule; their mechanism belongs to the connector design.

The rule is written once, as SQL inside the candidate functions (§4). The Python helpers that today repeat it (`ACL_CLAUSE`, `doc_acl`, `doc_read`, `context/permits.may_read`, `tabular._readable`, `tabular._readable_documents` and the retrieval copies) become calls to those functions, then are deleted.

**The test oracle.** `tests/leak_suite/oracle.py` implements this section's plain-English rule again, separately, in Python over plain table reads. The leak suite compares the core with the oracle for every (principal, document) pair in the fixture firm. It is the only check that can catch a wrong rule, and production does not depend on it.

### 3. Principals and their lifecycle

`Principal` grows out of what exists: the firm contextvar in `app/db/firm_context.py` and the key contextvar in `app/auth/principal.py` are folded into one value, held in one contextvar, and propagated to worker threads by the existing `ContextThreadPoolExecutor`.

```python
@dataclass(frozen=True)
class Principal:
    kind: Literal["member", "key", "job"]
    firm_id: str
    member_id: str | None        # the person read as; None only for a system job
    key_id: str | None           # set for "key"; implies the AI rule
    job: str | None              # registry name for "job"
    run_id: str | None           # one job run, for the audit trail
```

**How a principal is made.** Three constructors only: `from_request` (the auth dependency, for a signed-in member or a key), `for_job(name, firm, run_id, acting_for=None)` (from the job registry), and a test helper. Core functions take `principal` as a required argument with no default, so the 56 `member_id=None` defaults go away. A call without one fails: a type error, a failing test, and a `PermissionError` at runtime.

**Job registry** (`app/knowledge/jobs.py`). Every job that reads firm documents outside a request is declared here, with its purpose and the candidate functions it may call. An undeclared job cannot get a principal. Row-level reach per job is not built: the threats it would answer (a job reading other documents of its own firm) are much smaller than the ones this design exists for (no principal, another firm).

| Job | Reads as | May call | Writes |
|---|---|---|---|
| tabular review | the person who ran it, re-checked per row | by-id | cells |
| workflow run | the person who started it, re-checked per step | by-id, ranked | run results |
| admin export | the requesting admin, plus the export grant | by-id, list | export file |
| ingest | `job:ingest` for one firm | by-id (its batch's documents) | chunks, versions |
| embedding | `job:embed` for one firm | chunk text without vectors | vectors |
| access refresher | `job:access` for one firm | none (calls the compile functions) | `permissions` |
| webhooks | `job:webhooks` for one firm | none (audit events only) | deliveries |
| archive import, source sync | `job:import` for one firm | by-id | documents |
| evals | a named eval member in an eval firm; refused in a customer firm | the member's rule | none |

**Lifecycle.**

1.  **Made:** at request start or job start.
2.  **Validated:** the firm is active; the member is active; the key is not revoked or expired; the job is registered.
3.  **Bound:** the connection is given the principal the way `_act_for` gives it the firm today: session settings (`app.firm_id`, `app.member_id`, `app.key_id`, `app.job`) set at checkout and committed, and cleared by the pool's `reset` callback (`_forget_firm`). Session settings survive the many commits a caller makes on one connection; the reset stops a pooled connection carrying a principal to its next user.
4.  **Re-validated:** at each checkpoint of a long run (each row, each step, each batch).
5.  **Ended:** at request end or run end.

Failing validation ends the run with an audit event (`principal.invalid`, with the reason). Every job run writes `job.started` and `job.finished`, with counts of documents read and written.

**Logins.**

*   Requests keep `precentis_app`. Jobs move to a new login, `precentis_worker`, also without BYPASSRLS. Both lose direct `SELECT` on the four core tables and get `EXECUTE` on the `kc_*` functions. They keep the write grants they have, and writes keep today's firm policies.
*   The owner login is used only by migrations, the compile functions (which must read unfiltered to compile correctly) and the dispatcher. A release check fails if `connect("system")` appears in a module that reads a core table.
*   Jobs that cover several firms use the existing `for_each_firm`, switching only the login and the principal.

### 4. Enforcement: candidate functions, then a check on the way out

**Why this mechanism.** Row-level policies, and `security_barrier` views, make Postgres refuse to use an index for any user condition whose operator is not `LEAKPROOF`. `@@`, `ILIKE` and the array operators are not, and only a superuser can change that. This was measured on 2026-11-11 (L11): the existing firm policy already turns keyword search into a full scan. A member-level policy would add recursion on `permissions` and would filter the compile functions' own reads. So the rule goes into ordinary `WHERE` clauses inside functions, where the planner keeps its indexes, and the tables are closed by grants, so no query can go around the functions.

**Check 1: candidate functions.** A small set of `SECURITY DEFINER` SQL functions, owned by the table owner, each with `SET search_path = public, pg_temp`:

| Function | Returns | Used by |
|---|---|---|
| `kc_documents(ids text[])` | readable document rows among `ids` | by-id reads, `fetch`, `get_item`, check 2 |
| `kc_lexical(q tsquery, scope jsonb, n int)` | `(chunk_id, document_id, rank)` | `ranked`, `answer`, `list` text filter |
| `kc_vector(v vector, scope jsonb, n int)` | `(chunk_id, document_id, distance)` | `ranked`, `answer` |
| `kc_list(filters jsonb, after text, n int)` | readable document rows, keyset-paged | `list`, `lookup` |
| `kc_chunks(ids text[])` | readable passage text | passage expansion, model input |

Each function:

*   reads the principal from the session settings, never from an argument the caller controls;
*   returns nothing when `app.member_id` and `app.job` are both unset (fail closed);
*   applies §2 as plain predicates: `firm_id = $firm`, `matter_id = ANY($readable_matters)` (computed once per call from `permissions`), and the `visible_to`, home and archive conditions.

Fusion, rerank and passage expansion stay in Python, over the ids and scores these return.

**Check 2: on the way out.** Before any result leaves the core (returned, sent to a model, written to the cache, listed by a share link), its document ids go through `kc_documents` once more, in the same transaction as the response is built. Check 2 catches a path that did not use check 1, and cached rows that are no longer readable. It uses the same rule, so it does not catch a wrong rule; the oracle (§2) does. A mismatch drops the row and writes `kc.check_mismatch` at error level, and in tests it fails the test.

**What it costs.** Candidate SQL lives in migrations, so changing a channel's SQL is a schema change with a tested down script. Definer functions are privileged code: each is reviewed with the leak suite, and `search_path` is pinned.

### 5. Retrieval profiles

Each profile is a function `profile(principal, query, scope, filters, *, limit) -> Evidence`. `Evidence` carries the ordered `(passage_id, document_id, score)`, `profile_version`, `requested`, `returned` and timings.

| Profile | For | Method | Never does |
|---|---|---|---|
| `lookup` | number/title jump, pickers, `fetch`/`get_item` | exact and prefix match on number and title | vectors, rerank |
| `list` | documents list, filters | metadata filters, keyset pages, full-text on `tsv` (replaces `ILIKE d.body`) | vectors, rerank |
| `ranked` | search page, MCP `search`, quick agent calls | lexical + vector, fused by reciprocal rank | cross-encoder |
| `answer` | Ask, Assistant, context API and MCP `search_context` | `ranked` candidates → cross-encoder rerank → passage expansion | write answers |

The four profiles share the boundary and the cache and differ only in ranking. `engine.retrieve_legacy`, `km/passages.scoped_passages`, `context/search._channels` and the hand-copied rules (13 files) are deleted once their callers move (stage 4).

### 6. Deterministic evidence (G4)

*   **Total order.** Results sort by `(round(score, 6) DESC, document_id, passage_id)`, so equal scores never reorder.
*   **`profile_version`** is a constant string in each profile module, bumped by hand when its parameters or models change, and returned with every result.
*   **Index changes.** HNSW search is deterministic for a fixed index and fixed settings. A re-embed or an index rebuild may change results; that is expected. The harness records the index's build time with each run, and a run after a rebuild becomes the new baseline. No snapshot table is built.
*   **How G4 is judged.** A structural test: both entry points call `answer` with the same arguments. A determinism test: two calls in one process return identical evidence.
*   **Cache key.** Firm, principal (member and key), `acl_version` and `profile_version`.

### 7. Vector recall behind walls (G6)

*   **The problem.** The HNSW scan stops after `ef_search` candidates, and the readable filter then removes most of them for a member who can read little.
*   **Iterative scan.** `kc_vector` sets `hnsw.iterative_scan = relaxed_order` with a bounded `hnsw.max_scan_tuples`. This needs pgvector 0.8 or later: the test database has 0.8.2; production is confirmed in stage 2 and upgraded on a clone first if older.
*   **Exact search when little is readable.** When the readable chunk count is below a threshold (default 20,000, set from stage-2 measurements), `kc_vector` scans the readable chunks exactly.
*   **Measurement.** Every search records `requested` and `returned`. Stage 1 measures recall against exact search over the same readable set, at readable fractions of 100, 50, 10 and 1 %.
*   **Next step if this fails G6:** a per-chunk visibility bitmap (Alternative E).

### 8. Revocation (G9)

| Change | How it takes effect |
|---|---|
| screen, grant removed, team change, matter mode | `permissions` recompiled in the same transaction; `acl_version` advances (done: L10) |
| document made private, shares changed | `visible_to` updated in the same transaction; `acl_version` advances in that firm (done: L12) |
| grant expiry | the refresher recompiles only what expired since the last compile, every 15 s (done). Exact: `kc_*` test `expires_at` at read time once they exist (stage 3b) |
| member deactivated, key revoked | principal validation fails on the next request or job checkpoint |
| matter closed to AI | `kc_*` exclude it for keys on the next call |

**`acl_version`** (migration `20261111a`, shipped in stage 0) is one counter per firm, bumped by triggers on any effective change to `permissions` or to a document's readers. The bump holds the firm's row lock until commit, so it advances in commit order. Recompiles that change nothing leave it alone.

**The cost (B3).** Every ACL change in a firm empties that firm's retrieval cache. Stage 1 measures the cache hit rate; if it is too low to matter, the counter stays (YAGNI). If not, a per-member counter is the next step.

**The bounds the tests assert:**

*   A read that starts after the commit never returns the revoked material, even from the cache, because check 2 runs after the cache lookup.
*   A request already past check 2 may finish. The gap from check 2 to the response is measured and must stay at or below the `answer` p95.
*   Tabular and workflows re-validate the principal and re-check the next row's document before reading it; a refusal marks the cell `blocked`.
*   Share links re-check the maker's rights on every open (done in L9).

**Race tests** (`tests/test_revocation_races.py`; the first three exist):

1.  Two ACL transactions committing out of order: the epoch advances (L10). **Done.**
2.  A document made private in a second firm: that firm's epoch advances (L12). **Done.**
3.  A grant expires: closed within one refresh, and a no-op refresh leaves the epoch alone. **Done.**
4.  Revoke between check 1 and check 2: check 2 drops the row (needs the core's test barrier, stage 3b).
5.  Revoke while a cache write is in flight: the next read misses the cache.
6.  Revoke during a tabular run: the next row is not read.
7.  Deactivate a member with an open MCP session: the next call is refused.

### 9. Benchmark criteria (stage 2, on a private clone)

**Setup.** The Aster Rowe corpus on Postgres 16 (the production version), the production host shape, principals at readable fractions of 100, 50, 10 and 1 %, and 1, 4 and 16 concurrent clients. The candidate functions are measured against the stage-1 baseline.

| Criterion | Pass |
|---|---|
| Authorization | zero G1 leaks; core and oracle agree on every pair; check-2 mismatches = 0 |
| Recall | G5 and G6 (values as confirmed in stage 1) |
| Index use | `EXPLAIN (ANALYZE, BUFFERS)` of each `kc_*` function's queries uses the HNSW, GIN `tsv` and B-tree indexes; no sequential scan on `chunks` above 20,000 rows |
| Latency | G7 per profile and concurrency; authorization overhead reported separately |
| Stability | three repeated runs within ±5 % p95 |

The result is written up as a decision record next to this design, with the raw numbers. If a criterion fails, the owner decides the next step with the numbers in hand; the rule is not weakened.

### 10. Failure handling

| Failure | Behaviour |
|---|---|
| no principal | empty result + `kc.no_principal` audit; `PermissionError` in production |
| principal fails validation | refused; `principal.invalid` with reason |
| permission state unreadable (`acl_version`, `permissions`) | no cache use; if the query also fails, an error, never an unfiltered result |
| check-2 mismatch | row dropped; `kc.check_mismatch` at error level. Three mismatches on one caller within 10 minutes switch that caller back to its last safe mode automatically and alert the owner. The fallback never weakens the rule: check 2 stays on |
| exact-search fallback over budget | returns what it has, with `returned < requested` recorded; never widens the readable set |
| a job calls a function its registry entry does not name | the job stops |

### 11. Migration sequence

Each stage ships behind a switch and must pass G10 on a migrated clone before production. Exits are evidence, not calendar time: the leak suite covers 100 % of read routes (route introspection), the suite and leak suite are green, and each path has seen real calls. Where a live window is stated, it is a minimum.

| Stage | Change | Switch | Exit (all must hold) |
|---|---|---|---|
| 0 | hotfixes L1–L12, test clock, release gate | none | **done 2026-11-11**: suite 2,063 passed, 0 failed; known-failure list empty |
| 1 | harness over every path; leak suite with the oracle; baselines (recall, latency, cache hit rate) | none (measure only) | baselines published; G5–G7 numbers confirmed or revised |
| 2 | `kc_*` candidate functions on a clone; benchmark | none (clone only) | §9 criteria met; decision record |
| 3 | `Principal`, job registry, `precentis_worker`; then "no principal" means deny | `KC_FAIL_CLOSED` (log, then enforce) | zero `kc.no_principal` from known callers across the leak suite, a full replay of the registered jobs, and at least 3 days live in log mode |
| 3b | `kc_*` in production; revoke direct `SELECT`; check 2; fixes L11 | `KC_ENFORCE` | G1, G3 (allow-list shrinking), G7; oracle agreement |
| 4 | callers onto profiles; delete legacy paths and copies | `KC_PROFILE_<caller>` per caller, shadow first | **same-algorithm callers** (Ask): zero shadow diff. **Deliberate-change callers** (context API, MCP, chat tools, research): G5 recall against the stage-1 baseline, zero forbidden ids, zero check-2 mismatches. G3 allow-list empty |
| 5 | iterative scan + exact fallback + metrics | `KC_VECTOR_ITERATIVE` | G6 |
| 6 | (separate design) OCR | — | — |
| 7 | search page and documents list onto profiles, after lawyer-judged questions exist | `KC_PROFILE_search` | G5 on the lawyer set |

### 12. Dependency map

```text
 stage 0 (done) ──► stage 1 ──► stage 2 ──► stage 3 ──► stage 3b ──► stage 4 ──► stage 7
                       │                                   │
                       └── baselines ──────────────────────┴──► stage 5 (needs harness + kc_vector)

 outside this design:
   owner: lawyer question set ─► stage 7      CI billing ─► the gate runs in CI, not only release.sh
   owner: agent cost values   ─► stage 4      pgvector ≥ 0.8 on prod ─► stage 5
   plan 38: frozen files wait for stage 4; announced changes: tabular/runner.py (L1), access/refresher.py (15 s)
```

### 13. Rollback

*   **Switches.** Each stage turns off with its switch, with no data change.
*   **Additive migrations.** Roles, `acl_version`, the `kc_*` functions and the grant changes each have a down script tested on a clone. The 3b down script re-grants direct `SELECT`.
*   **Never rolled back:** the hotfixes; check 2; the fail-closed default once enforced (turning it off needs the owner's approval and a logged reason).
*   **Before each production migration:** a database backup (the plan-36 recipe) and a dry run on a fresh clone of production.
*   **Rollback trigger:** a G1 leak, the check-2 circuit breaker tripping, or a G7 breach for 30 minutes. The incident is written up.

### 14. Release gates

`deploy/release.sh` runs `scripts/release_gate.py` against a private clone and refuses a release unless:

1.  **Tests.** The full suite passes, except entries in `tests/known_failures.txt`, which may hold no security test. **Built in stage 0.**
2.  **Leaks and revocation.** The leak suite (with the oracle) and the revocation suite pass. *(Stage 1.)*
3.  **One rule.** The G3 static check finds nothing outside its current allow-list, and no `connect("system")` reaches a core table. *(Stage 1.)*
4.  **Recall.** G5 holds on the gold set against the recorded baseline. *(Stage 1.)*

Latency (G7) is checked at stage exits and nightly, not per release.

--------------------------------------------------------------------------------

## Alternatives Considered

### Alternative A: One ranking pipeline for every caller

*   **Pros**:
    *   One code path to test.
    *   Agreement between callers is automatic.
*   **Cons**:
    *   Title lookups and list filters would pay for vectors and a cross-encoder they do not need.
    *   The pipeline grows a switch for each caller, which rebuilds today's divergence inside one function.
*   **Reason for Rejection**: Rejected by author. Five of seven brief reviewers agreed. The shared part is the readable set, not the ranking. Profiles keep cheap paths cheap and make G4 hold where it matters (`answer`).

### Alternative B: The Python permission helper, enforced by convention only

*   **Pros**:
    *   Already exists.
    *   No database change.
    *   Easy to read.
*   **Cons**:
    *   It already existed when L1, L4, L6, L8 and L9 happened.
    *   Nothing stops a new query from skipping it.
    *   "No person" is easy to pass by accident.
*   **Reason for Rejection**: Rejected by author. A rule a developer can forget is not a boundary. The chosen design closes the tables by grants, so a query that forgets the rule fails in the database.

### Alternative C: Only check results after ranking (check 2 alone)

*   **Pros**:
    *   Simplest to add.
    *   One query.
    *   No change to ranking SQL.
*   **Cons**:
    *   Forbidden rows still take ranking slots, so walled members are starved (G6).
    *   Counts and facets reveal that forbidden documents exist.
    *   Forbidden text reaches the reranker's memory.
    *   The cache could hold forbidden rows.
*   **Reason for Rejection**: Rejected by author as the only check. It is kept as the second, independent check, because it is cheap and catches a first-check defect.

### Alternative D: A separate search engine with document-level security (OpenSearch, Vespa, a hosted vector store)

*   **Pros**:
    *   Mature filtered vector search.
    *   Document-level security is built in.
*   **Cons**:
    *   A second copy of every document and permission to keep in sync. A sync delay becomes a revocation delay (G9).
    *   A new service to run and secure.
    *   It does not remove the need for one rule in the application.
*   **Reason for Rejection**: Rejected by author. The audit and all seven reviewers found Postgres + pgvector + RLS the right size for the pilot corpus. The defects are duplication and fail-open defaults, which this design removes in place. This is reopened only if stage 2 shows pgvector cannot meet G6 and G7 even with exact fallback.

### Alternative E: A per-chunk visibility bitmap or per-principal partitions as the main mechanism

*   **Pros**:
    *   The filter becomes a cheap bit test.
    *   Vector search could pre-filter, which solves starvation directly.
*   **Cons**:
    *   Every screen, grant or privacy change rewrites the bits for many chunks, so revocation becomes a batch job with a delay.
    *   Partitions per matter or principal do not scale with the number of matters.
*   **Reason for Rejection**: Deferred by author. This is the next step only if iterative scan plus exact fallback fails G6 in stage 5.

### Alternative F: Consolidate only after a pilot (the zoom-out reviewer's position)

*   **Pros**:
    *   Avoids rework before real usage is known.
    *   Keeps the team on customer-facing features.
*   **Cons**:
    *   The leaks are confidentiality defects that exist today, and six have been found in one audit.
*   **Reason for Rejection**: Accepted for ranking and rejected for permissions, by the owner's decision of 2026-11-07. Relevance work waits for lawyer-judged questions (stage 7). The boundary does not wait.

### Alternative G: Move every caller to the core at once

*   **Pros**:
    *   Shorter calendar time.
    *   No period with two paths.
*   **Cons**:
    *   No CI.
    *   A noisy test baseline.
    *   Many callers.
    *   A single cut-over hides which caller regressed.
*   **Reason for Rejection**: Rejected by author. Callers move one at a time behind `KC_PROFILE_<caller>` switches, with shadow comparison (stage 4).

### Alternative H: Member-level row-level security policies (FORCE RLS) on the core tables

*   **Pros**:
    *   Enforcement lives entirely in Postgres; any query on any login is filtered.
    *   No candidate SQL in migrations.
*   **Cons**:
    *   Measured (L11): under a policy, Postgres will not use the GIN index for `tsv @@`, because `@@` is not `LEAKPROOF`. The existing firm policy already turns keyword search into a full scan on the request login (0.5 ms against 44 ms warm; 26 ms against up to 8.3 s cold, on 36,752 passages).
    *   A policy on `permissions` read by its own helper recurses, unless the helper runs with owner rights.
    *   FORCE RLS also filters the compile functions' reads, so a manager's change would compile access from a filtered view: a silent mis-compile.
    *   `security_barrier` views have the same index problem.
*   **Reason for Rejection**: Rejected by author on the measurement. Owner-rights candidate functions with revoked table grants give the same no-bypass guarantee and keep the indexes.

--------------------------------------------------------------------------------

## Non-Functional Requirements

*   **Security & Privacy**:
    *   Covered by G1–G3 and G9.
    *   No new secrets. `precentis_worker` gets a password through `scripts/provision_roles.py`, as the other logins do.
    *   Audit events record ids and counts only, never document text.
*   **Performance & Latency**:
    *   Covered by G6–G7.
    *   Check 2 adds one indexed query per result page.
    *   Each candidate function computes the readable matters once per call.
    *   Both costs are measured in stage 2.
*   **Rollout & Rollback**:
    *   Covered by Technical Plan §11 and §13.
    *   Every stage has a switch, and every migration has a tested down script.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

Paths are relative to `legal-memory-retrieval/`. Work happens on `security/kc-hotfixes` (stages 0–1), then `kc/stage-N` branches cut from it. The new package is `app/knowledge/` (`app/km/profiles.py` already exists and builds matter profiles, so the new code avoids that name at the top level). Migration file names are given as `<date>` and fixed in each stage's PR.

**Starting size of G3:** 71 files under `app/` contain SQL that reads `documents` or `chunks`. They seed the allow-list; each stage removes the files it moves.

### Stage 0: hotfixes and the baseline (done 2026-11-11)

#### 1. Done: hotfix commits on `security/kc-hotfixes`

*   `0e1ef0b9` L1, L2, L4, L6, L8; `d37a7090` L9; `5b240e87` L10, L12 and grant expiry (`app/db/migrations/20261111a_acl_version.sql`, `app/api/acl.py::acl_epoch`, `app/access/refresher.py`); `a21924b0` the release gate (`scripts/release_gate.py`, `deploy/release.sh`), the clock check in `tests/conftest.py`, two environment-dependent tests fixed, `tests/known_failures.txt` empty.
*   **Verification:** each fix's test failed on the previous code; full suite 2,063 passed, 0 failed, 12 skipped on a private Postgres with the host's clock.

### Stage 1: measure

#### 2. `evals/kc_harness.py` (Create); `evals/gate.py`, `evals/gate_baseline.json` (Delete)

*   **Type / Scope**: evaluation runner, live HTTP against a running API on a private clone seeded with `scripts/seed_aster_rowe.py`.
*   **Proposed Changes**:
    *   One runner for every read path: search, documents list, Ask, the Assistant search tool, context API, MCP `search` / `search_context` / `fetch` / `get_item`, on `evals/aster_rowe_gold.jsonl`. Answer grading reuses `evals/km_live_eval.py` and the plan-37 scorecard.
    *   **Records per path:** top-1 and top-5 hit rate; citation correctness; requested vs returned; p50 and p95 latency at concurrency 1, 4 and 16; the retrieval cache hit rate; the HNSW index's build time.
    *   Writes `evals/results/kc_baseline_<date>.json`; `--compare <file>` prints and exits non-zero on a G5 regression.
    *   `evals/gate.py` and its baseline target an old corpus and score about 0.07 whatever the code does; they are deleted in the same change, so there is one gate.

#### 3. `tests/leak_suite/` (Create)

*   **Type / Scope**: adversarial tests.
*   **Proposed Changes**:
    *   **`oracle.py`:** the §2 rule implemented again in Python over plain table reads (owner login), written from the plain-English rule, not from `app/api/acl.py`.
    *   **`principals.py`:** the eight G1 principals, built on a fixture firm: a walled member, a non-reader of a private document, another firm's member, no principal, a firm-A job reading firm B, an AI key on a matter closed to AI, a revoked key, a deactivated member.
    *   **`paths.py`:** a registry of every read path as a callable. A test walks the app's routes and MCP tools and fails if any route that returns documents is missing from the registry.
    *   **`test_leaks.py`:** for each (principal, path) pair, no forbidden id in the body, headers, counts, model inputs (the fake model's call log) or Redis keys.
    *   **`test_oracle.py`:** for every (principal, document) pair in the fixture firm, `doc_read` (now) and `kc_documents` (from stage 3b) agree with the oracle.
    *   The suite absorbs or lists `tests/test_walls.py`, `test_opposing_walls.py`, `test_cross_firm_routes.py`, `test_fail_closed.py` and `test_cache_isolation.py`.

#### 4. `scripts/check_core_sql.py`, `tools/kc_allowlist.txt` (Create); `scripts/release_gate.py` (Modify)

*   **Type / Scope**: static check (G3) and gate.
*   **Proposed Changes**:
    *   Walks the Python AST for string literals and f-strings that `SELECT` from or `JOIN` the four core tables. Writes in the ingest and editor paths are listed separately and not flagged.
    *   Fails if a file outside `app/knowledge/` and the allow-list contains one, or if `connect("system")` appears in a module that reads a core table.
    *   `release_gate.py` also runs the leak suite, this check and `kc_harness.py --compare` (recall only).

### Stage 2: candidate functions on a clone

#### 5. `app/db/migrations/<date>_kc_functions.sql` + `_down.sql` (Create)

*   **Type / Scope**: migration, applied only to a private clone in this stage.
*   **Proposed Changes**:
    *   `kc_documents`, `kc_chunks`, `kc_lexical`, `kc_vector`, `kc_list` as in Technical Plan §4: `SECURITY DEFINER`, owned by the table owner, `SET search_path = public, pg_temp`, principal from session settings, empty with no principal, `expires_at` tested at read time.
    *   `GRANT EXECUTE` to `precentis_app`. No grant is revoked yet.

#### 6. `bench/kc/` (Create)

*   **Type / Scope**: benchmark.
*   **Proposed Changes**: `run.py` runs the harness's retrieval paths through the `kc_*` functions and through today's code, captures `EXPLAIN (ANALYZE, BUFFERS)` of each function's queries, at readable fractions of 100, 50, 10 and 1 % and concurrency 1, 4 and 16, on Postgres 16. Output: `docs/designs/knowledge-core/decision_kc_functions_<date>.md` with the raw numbers and pass/fail per §9 criterion.

### Stage 3: principal, job registry, worker login, fail closed

#### 7. `app/knowledge/__init__.py`, `app/knowledge/principal.py` (Create); `app/auth/principal.py`, `app/db/firm_context.py` (Modify)

*   **Type / Scope**: Python.
*   **Proposed Changes**: the `Principal` dataclass; `from_request`, `for_job`, `validate`, and a `current()` accessor. The firm and key contextvars become views of the one principal contextvar; `use_firm` keeps working for existing callers.

#### 8. `app/knowledge/jobs.py` (Create)

*   **Type / Scope**: Python registry.
*   **Proposed Changes**: the job table from §3 as data: name, purpose, reads as, functions allowed, writes.

#### 9. `app/db/connection.py`, `app/auth/deps.py`, `app/agents/runtime.py` (Modify; frozen files, owned by this work)

*   **Type / Scope**: Python.
*   **Proposed Changes**: `_act_for` sets the principal's session settings with the firm; `_forget_firm` clears them. A `"worker"` scope uses `WORKER_DATABASE_URL`. Requests build the principal in the auth dependency.

#### 10. `app/db/migrations/<date>_worker_login.sql`, `scripts/provision_roles.py`, `deploy/env.production.example` (Create / Modify)

*   **Type / Scope**: migration + provisioning.
*   **Proposed Changes**: `precentis_worker NOLOGIN NOSUPERUSER NOBYPASSRLS`, the firm policies extended to it, table grants per the registry; the provisioning script gives it a password; `WORKER_DATABASE_URL` documented.

#### 11. `app/workers/ingest.py`, `app/workers/jobs.py`, `app/access/refresher.py`, `app/integrations/webhooks.py`, `app/tabular/runner.py`, `app/firm/archive_import.py`, `app/sources/sync_engine.py`, `scripts/embed.py` (Modify)

*   **Type / Scope**: Python.
*   **Proposed Changes**: each job obtains `for_job(...)` inside `for_each_firm` and runs on the `"worker"` scope. Tabular passes `acting_for=run_by` and re-validates per row. (Workflows have no separate engine file in this branch; `app/workflows/engine.py` is modified only if it reads documents.)

#### 12. `app/config.py` (Modify)

*   **Type / Scope**: switches.
*   **Proposed Changes**: `KC_FAIL_CLOSED` (off / log / enforce), `KC_ENFORCE` (off / on), `KC_PROFILE_<caller>` (legacy / shadow / core), `KC_VECTOR_ITERATIVE` (off / on). Defaults are safe; `release.sh` prints the production values.

### Stage 3b: enforcement in production

#### 13. `app/db/migrations/<date>_kc_enforce.sql` + `_down.sql` (Create)

*   **Type / Scope**: migration.
*   **Proposed Changes**: apply the stage-2 functions; `REVOKE SELECT` on `documents`, `chunks`, `document_versions`, `permissions` from `precentis_app` and `precentis_worker`; the down script re-grants.

#### 14. `app/knowledge/boundary.py` (Create)

*   **Type / Scope**: Python.
*   **Proposed Changes**: thin wrappers over `kc_*`; `finish(principal, evidence)` runs check 2, writes `kc.check_mismatch`, feeds the circuit breaker, then writes the cache. Every read path that today selects the core tables directly is moved onto these wrappers in the same change, because the revoke would otherwise break it; the G3 allow-list must be empty of read SQL before the revoke ships.

### Stage 4: profiles and caller moves

#### 15. `app/knowledge/profiles/{lookup,list,ranked,answer}.py`, `app/knowledge/evidence.py` (Create)

*   **Type / Scope**: Python.
*   **Proposed Changes**: the four profiles and `Evidence`, built from `engine_v2.retrieve`'s channels, `fusion.py` and `reranker.py`, with the total order of §6.

#### 16. Callers (Modify, one PR each, behind `KC_PROFILE_<caller>`)

*   **Order:** (1) `app/km/passages.py`, `app/km/answer.py`, `app/km/scope.py` — same algorithm, zero-diff exit; (2) `app/context/search.py`, `app/context/tools.py`, `app/api/routers/mcp.py`; (3) `app/chat/tools/precedents.py`, `app/chat/tools/research_tools.py`, `app/research/local_provider.py`; (4) `app/tabular/*`; (5) `app/sharing.py`. Groups 2–5 change their evidence deliberately and exit on G5 recall, zero forbidden ids and zero check-2 mismatches.

#### 17. Deletions (Modify)

*   `engine.retrieve_legacy`; the copied rules in `retrieval/{keyword,semantic,metadata,graph,disc_lexical,evidence}.py`, `storage/postgres.py`, `km/scope.py`, `workspaces/documents.py`, `documents/privacy.py`, `api/routers/matters.py`; `context/permits.may_read`; `tabular._readable` and `_readable_documents`; `ACL_CLAUSE`, `doc_acl`, `doc_read`; the 56 `member_id=None` defaults.

### Stage 5: vector recall

#### 18. `kc_vector` (Modify, by migration); `app/knowledge/profiles/ranked.py` (Modify)

*   Iterative scan with bounded `max_scan_tuples`; exact scan below the stage-2 threshold; `kc.requested` / `kc.returned` metrics.

### Risk Assessment

| Risk | Likelihood | Impact | Mitigation | Detected by |
|---|---|---|---|---|
| A definer function has a rule bug that check 2 cannot see | medium | leak | the independent oracle compares every (principal, document) pair | `test_oracle.py` |
| A definer function is abused through its arguments | low | leak | principal from session settings only; `search_path` pinned; reviewed as privileged code | leak suite |
| The revoke breaks a read path not yet moved | medium | feature stops | G3 allow-list must be empty of read SQL before 3b; full suite + G10 journeys on a clone | release gate |
| A pooled connection carries a principal into another request | low | cross-member leak | session settings cleared by the pool's `reset`, as the firm is today; leak-suite test with pool size 1 | leak suite |
| Fail-closed breaks an unlisted job | medium | job stops | log mode first; registered-job replay; `kc.no_principal` names the caller | audit count |
| Iterative scan raises p95 for broad readers | medium | G7 | bounded `max_scan_tuples`; per-fraction measurement | harness |
| Plan 38 edits a frozen file | medium | conflict or bypass | freeze list; G3 check fails the build on new core SQL | release gate |
| Worker login lacks a grant in production | medium | job fails at deploy | dry run on a fresh production clone | release gate |
| `acl_version` empties the cache too often | medium | latency | cache hit rate measured in stage 1; per-member counter if needed | harness |
| Benchmark corpus smaller than a real firm | high | numbers optimistic | report corpus size; rerun on the pilot firm's corpus before general release | decision record |

### Verification Plan

*   **Build**: `docker build` of the API image; `python scripts/migrate.py` on a fresh clone; each down script applied and re-applied.
*   **Tests**: `python scripts/release_gate.py` on a private clone (full suite, empty or non-security known-failure list).
*   **Security**: `pytest tests/leak_suite tests/test_revocation_races.py tests/test_fail_closed.py tests/test_cache_isolation.py`: zero failures; oracle agreement on every pair.
*   **Static**: `ruff check app tests`; `python scripts/check_core_sql.py` with the allow-list strictly shrinking.
*   **E2E**: `python evals/kc_harness.py --base http://localhost:<port> --compare <baseline>` on a migrated clone (G5–G7); `scripts/e2e_production_check.py` for the deployed journeys; CUJs 1–6 and G10 over live HTTP.
*   **Production watch** after each stage: `kc.check_mismatch` = 0; `kc.no_principal` from known callers = 0; p95 per profile within G7.

--------------------------------------------------------------------------------

*Drafted with EGM*
