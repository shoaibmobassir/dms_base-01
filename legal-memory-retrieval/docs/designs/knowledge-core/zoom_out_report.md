# Zoom-out review: knowledge_core.md (EGM stage 5)

*   **Reviewed:** `knowledge_core.md` (956 lines, dated 2026-11-08), read in full, with `audit_2026-11-07.md` as background.
*   **Code checked:** the `security/kc-hotfixes` worktree (`.claude/worktrees/kc-hotfix/legal-memory-retrieval`), read only.
*   **Two personas, reviewed independently:** Part A is the Skeptical Architect (zoom-out standard). Part B is the Inventive Catalyst (TRIZ).
*   **Context check (standard §0): passes.** The objective is clear: one fail-closed read boundary in place of about ten hand-copied permission rules. So is the reason: six leaks in one audit. The root problem is named correctly: the rule is applied by convention, and "no person" means "the whole firm". The findings below are about how the design gets there, not about whether it should.

--------------------------------------------------------------------------------

## Part A: Skeptical Architect (zoom-out)

### A1. Blocker: transaction-local session settings will not work with how this codebase uses connections

*   **Where:** Technical Plan §4, "Mechanism D: Session settings"; Risk table row 2.
*   **What the design says:** the principal is bound with `set_config(..., true)` (local to the transaction), so it "is cleared when the transaction ends".
*   **What the code does:** `app/db/connection.py` already handles pooled connections another way. It sets `app.firm_id` for the session (`set_config(..., false)`), commits straight away, and clears it in the pool's `reset` callback (`_forget_firm`). The comment there explains why: a transaction-local value is undone by any rollback or commit.
*   **Why this breaks:** callers hold one connection across many transactions. There are 394 `conn.commit()` calls under `app/`. `app/tabular/runner.py` commits at lines 86, 91, 197, 204, 210 and 236 inside one `with connect()` block.
    *   With transaction-local settings, every read after the first commit runs with no principal.
    *   Under mechanism D that returns nothing. That fails closed, but it silently breaks tabular review, ingest and workflows, and it will look like the "starvation" that G6 measures.
    *   Binding again at the start of every transaction is not possible without a hook on every `BEGIN`.
*   **Simpler path:** keep the existing session-scoped setting plus the reset on return. Extend `_act_for` and `_forget_firm` to carry the principal. That mechanism is already tested, and it already answers the pool-leak risk the design worries about. Correct the rationale and the Risk-table mitigation to match.

### A2. Major: mechanism D is costlier than the design states, and part of it is circular

*   **Where:** §4 Mechanism D ("Writes keep today's firm policies"; `kc_readable_matters()` reads `permissions`).
*   **Problem 1: recursion.** `permissions` is to get `FORCE ROW LEVEL SECURITY` and a member-level `SELECT` policy. But the policy's own helper, `kc_readable_matters()`, reads `permissions`.
    *   As written, that is a policy that reads a table guarded by itself. Postgres either reports infinite recursion or returns the filtered view.
    *   It works only if the helper is `SECURITY DEFINER` under a role that bypasses RLS. The design never says so.
    *   No function in `app/db/migrations/` is `SECURITY DEFINER` today.
*   **Problem 2: writes are not "unchanged".** In Postgres, an `UPDATE` or `DELETE` that reads columns, and an `INSERT ... RETURNING` or `ON CONFLICT`, are also filtered by the `SELECT` policies. Today's compile functions run as the caller, with no `SECURITY DEFINER`: `acl_compile_matter`, `doc_acl_compile`, `doc_acl_compile_home` and their triggers in `20260927a_access_model.sql` and `20260928c_document_privacy.sql`.
    *   With FORCE RLS and member policies, a manager's screen or a privacy change would compile `permissions` and `visible_to` while seeing only the rows the manager may read.
    *   That is a silent mis-compile of the ACL itself, the worst place for one.
*   **Why this matters at this altitude:** D is called "preferred", and stage 2 is a benchmark of latency and index use. Neither problem shows up in a latency benchmark. Before any benchmark, the design should state which functions become `SECURITY DEFINER`, and that the write path is audited under FORCE RLS. Otherwise D should be dropped now: see A3.

### A3. Major: three enforcement mechanisms are designed where one decision would do

*   **Where:** §4 (D, then P with `security_barrier` views, then P again with `SECURITY DEFINER` functions under `kc_reader`); §9; stage 2; item 10.
*   **The problem:** the design carries three ways to enforce check 1.
    *   Two of them (RLS policies and `security_barrier` views) run into the same `LEAKPROOF` index problem the design itself predicts for `@@` and `ILIKE`.
    *   The third (`SECURITY DEFINER` functions) is the one that keeps index use under the design's own control.
    *   A full stage, with a benchmark matrix (4 readable fractions × 3 concurrency levels × 2 mechanisms × 4 profiles, three repeats) and an owner sign-off, goes into choosing among them.
*   **YAGNI view:**
    *   Run a one-day `EXPLAIN` spike on the GIN `tsv` query under RLS. If the index is lost, which the design rates "medium", D and the views are both out.
    *   The real choice is then "Python boundary + revoked grants + definer functions", which is decidable on paper.
    *   Stage 2 shrinks to measuring that one mechanism against the baseline.
*   **Also note:** "Mixing the two would mean two rules" is not quite right. Firm-level RLS already exists and stays. Member-level rules in one place on top of it are still one member rule.

### A4. Major: the shadow-diff exit for stage 4 cannot pass for the callers it most needs to move

*   **Where:** §11 stage 4 exit ("shadow diff = 0 on G4 for 7 days"); item 21 ("returns the legacy result, and logs the difference"); item 20 ("moved with no behaviour change").
*   **The problem:** the point of moving the context API and MCP onto `answer` is to *change* their evidence. Today the context API ranks over `c.tsv` with its own SQL and no cross-encoder. Moving it to `answer` will differ from legacy on most queries by design.
    *   A zero-diff exit therefore never passes for callers 1 and 3 in the item-21 order.
    *   The only way out is "differences explained and approved", which is a manual review of every differing query for 7 days.
*   **What to do:** split the caller moves into two groups.
    *   **Same algorithm** (Ask's `km/passages` onto `answer`): a zero-diff shadow makes sense.
    *   **Deliberate change** (context API, MCP, chat tools): judge them by the G5 recall harness against the stage-1 baseline, not by diff. The shadow then only needs to prove "no forbidden id", which check 2 already logs.

### A5. Major: some goals become exact-reproducibility work that the root problem does not need

*   **Where:** G4, §6, item 20 (`corpus_state (corpus_seq, index_build)` table, `profile_version` hash including the model file hash, fixed thread counts).
*   **The problem:** the root problem in F1 is that agents and Ask run *different code*. Calling the same `answer` function with the same arguments fixes that structurally.
    *   An identical top 10 with identical scores, across processes, snapshots and index builds, is a reproducibility guarantee no user asked for.
    *   It brings a new table, writes to it from ingest and from index rebuilds, and a model-hash pipeline.
*   **Simpler version:**
    *   G4 is one test that both entry points call `answer` with the same `(principal, scope, filters)`.
    *   Add one in-process determinism test (the total order on rounded scores is cheap and worth keeping).
    *   Drop `corpus_state` until something consumes the snapshot for a real decision.

### A6. Major: the per-job "reach" in the database is speculative, and one example uses a column that does not exist

*   **Where:** §3 job registry (Reach column); §4 "Jobs get their own policy branch ... `documents.batch_id = current_setting('app.run_id')`"; item 12.
*   **What is missing in the code:** `documents` has no `batch_id` column. `batch_id` lives on `upload_batches` and `upload_batch_files` (`schema.sql:407, 425`). The run id and the batch id are also two different things.
*   **The YAGNI problem:** row-level reach per job is a second policy language. Each of nine jobs gets its own predicate, kept in step across the Python registry, the policies (D) or views (P), and the worker grants.
    *   The threat it answers is a firm-scoped job reading another document *in its own firm*. That threat is much smaller than the one the design exists for: no principal at all, or a cross-firm read.
*   **Simpler version:**
    *   Jobs that act for a person (tabular, workflows, admin export) read as that person.
    *   System jobs read as "firm F, system" on the worker login, with table-level grants.
    *   Keep the registry, since it is the list that makes a job declare itself, but drop row-level reach until a job actually needs it.

### A7. Major: rebuilding what already exists, and missed reuse

The plan creates new things where pieces already exist. Each new one should extend the old, or the plan should say why not.

| Proposed | Already in the code | Suggestion |
|---|---|---|
| `app/knowledge/principal.py` with a `Principal` contextvar "next to the firm" | `app/auth/principal.py` (key contextvar) and `app/db/firm_context.py` (firm contextvar, `use_firm`, `ContextThreadPoolExecutor`) | Grow `Principal` out of these two, or move them into it. Two homes for "who is asking" is what the design is trying to end. |
| Dispatcher that "lists firms on the owner login, then runs one per-firm job" | `firm_context.active_firms()` and `for_each_firm()`, already used by the refresher | Reuse them; switch only the login and the principal. |
| `can_read_many` (check 2) and `can_read` | `tabular/runner.py::_readable(conn, member_id, ids)`, `context/permits.py::may_read`, and `_readable` helpers in `feed.py`, `personal.py`, `workspaces/`, `chat/tools/` | List them in item 22 as deletions. The design names the retrieval copies but not these. |
| Per-key rate limit (Open Question) | `app/resilience/rate_limit.py::check_rate_limit` | It is a values question, not a build question. Say so. |
| `evals/kc_harness.py` + a new release gate | `evals/gate.py` and `gate_baseline.json` (stale, about 0.07 score whatever the code does), `km_live_eval.py`, `ask_quality_eval.py` | Delete or retire `gate.py` in the same change, so there are not two gates and one of them meaningless. |
| `tests/leak_suite/` | `tests/test_fail_closed.py`, `test_cache_isolation.py`, `test_cross_firm_routes.py`, `test_walls.py`, `test_opposing_walls.py` | Fold these in, or state that the leak suite supersedes them. |

### A8. Major: the release gate will be too slow and too noisy to stay switched on

*   **Where:** G8, §14 item 4, item 8 ("the harness regresses against the stored baseline").
*   **The problem:** `release.sh` is to run four things before every deploy, until CI is billed:
    *   the full 2,029-test suite;
    *   the leak suite;
    *   the revocation races;
    *   the live harness (181 questions × 7 paths × 3 concurrency levels), with a "+10 % p95" latency regression rule.
*   **Why it will fail in practice:** the design's own benchmark only asks for repeat runs within ±5 %. A ±10 % p95 gate on a laptop or a busy host will refuse good releases.
    *   The design already provides `RELEASE_GATE_SKIP=<reason>`. A noisy gate turns that into the normal path.
*   **Simpler version:** gate releases on correctness only: new test failures, leaks, revocation, the G3 check. Run the latency and recall harness per stage, as the stage exits already require, and on a schedule. Not on every release.

### A9. Major: calendar-based exits and a long freeze, on a pilot with little traffic

*   **Where:** §11 (stage 3: 14 days log-only; stage 4: 7 days of shadow per caller, five callers, one PR each); the selective freeze ("until stage 4 ships").
*   **The problem:**
    *   On a pilot with little traffic, "14 days with zero `kc.no_principal` from known callers" proves very little. A path nobody used in those 14 days passes.
    *   The leak suite's route introspection (item 6) is the real proof of coverage, and it runs in minutes.
    *   Read in order, the stages put the freeze on `app/km`, `app/retrieval`, `app/context`, `app/tabular`, `app/auth/deps.py` and `app/db/connection.py` for at least 14 + 5×7 days, plus stages 0 to 2. Those are the files almost every feature touches, while plan 38 is active.
*   **Suggestion:**
    *   Make the exits evidence-based: route coverage at 100 %, the leak suite green, and N real calls seen per path. Days are a minimum, not the test.
    *   Narrow the freeze to the rule and the connection layer once stage 3b ships, rather than holding it until stage 4.

### A10. Major: future-connector rules in a design that rules out connectors

*   **Where:** rule part 6; §8 row 6; race test 7; §10 last row; Non-Goals ("building connectors is out of scope").
*   **The problem:** the only connector on the branch is `fake.py` (audit F5). The design still asks for these, all for something that does not exist:
    *   a staleness check;
    *   a revocation path;
    *   a race test;
    *   a failure mode.
*   **Simpler version:** keep the one sentence of principle ("outside permissions can only narrow"). Move the mechanism and the tests to the connector design.

### A11. Nit: the facts in the Problem section do not match the audit or the code

*   "At least eight search paths" against the audit's five.
*   "77 functions default `member_id` to `None`": a direct count of `member_id: str | None = None` under `app/` finds 67. The count may use a different pattern, but the number feeds a deletion item, so state how it was counted.
*   The "seven independent reviewers" are cited three times with no link to their output.

### A12. Nit: too much code-level detail in sections meant to set direction

*   **Where:** §3 dataclass; §4 SQL fragments; §8 `UPDATE ... SET v = v + 1`; items 11 to 23 (function signatures, file names, migration file names with dates).
*   **Why it matters:** several of these details are the ones that are wrong (A1, A6). That shows the cost of fixing them in the design before the benchmark and the spike have run.
*   **Suggestion:** keep the interfaces (`Principal` fields, the `profile(...)` signature, the `Evidence` fields). Move migration names and helper names into the stage PRs.

### A13. Nit: check 2 is called "independent", but it comes from the same source as check 1

*   **Where:** Principles ("two independent mechanisms"); §2 (`can_read` and `readable_sql` "come from the same source"); item 13 (`can_read_many` lives in `rule.py` beside `readable_sql`).
*   **The problem:** under P both checks come from one definition. Check 2 catches plumbing defects: a query that forgot the clause, or a cache that served old rows. It cannot catch a wrong rule.
*   **Suggestion:** say exactly that. It is still worth having. But the principle overstates it, and a reviewer may read "two checks" as cover for rule errors. Part B, B1 develops this.

### What is right and should stay

*   An explicit principal with no `None` default.
*   Fail-closed with an audit event.
*   A per-firm `acl_version` counter in place of the `max(compiled_at)` epoch.
*   Check 2 at the exit.
*   Route introspection, so a new path cannot escape the leak suite.
*   Revoking table grants, so a bypass fails at runtime.
*   Rejecting a separate search engine (Alternative D).

These solve the root problem with no new services, and are the core of the design.

--------------------------------------------------------------------------------

## Part B: Inventive Catalyst (TRIZ)

Several false compromises were found. Each is listed with the trade-off the text accepted, a resolution, and what that resolution costs.

### B1. Major: "one rule" against "two independent checks"

*   **Where:** Principles; §2; §4.
*   **The false compromise:** the design wants a single source for the rule, and also two independent checks. It treats both as achieved. In practice one of them gives way.
    *   Under P, both checks come from `rule.py`, so they are not independent.
    *   Under D, they are independent, but then there are two expressions of the rule (the SQL policy and the Python `can_read`), and a parity test is needed to keep them in step.
*   **Proposed resolution (Segmentation of *what* each check verifies):** check 1 enforces the rule. Check 2 verifies a different, simpler property that needs no copy of the rule:
    *   "every returned id is in the readable set that check 1 computed for this request", carried in the request context; or
    *   "the epoch read at check 1 is still current".
    *   Check 2 then catches plumbing and cache defects with no second rule. The parity test is still needed for `can_read` if it is kept for single-document checks.
*   **Secondary liabilities:**
    *   The readable set (or its hash) must be carried through the request.
    *   Check 2 no longer catches a defect in the readable-set query itself. Only the leak suite does.
    *   Be explicit that this is the trade being made.

### B2. Major: database enforcement against index use

*   **Where:** §4 "Known risk", §9.
*   **The false compromise:** the design frames this as "RLS everywhere, or a Python boundary", decided by whether `@@` keeps its GIN index under a policy. Either Postgres enforces the rule and the index may be lost, or the app enforces it and the index is kept.
*   **Proposed resolution (Extraction + Intermediary):**
    *   Keep firm-level RLS as it is.
    *   Revoke direct `SELECT` on `chunks` and `documents` from the app logins.
    *   Expose a small set of `SECURITY DEFINER` candidate functions per channel (lexical, vector, metadata, by-id). Each takes the principal and puts the readable matter list in the `WHERE` clause as an ordinary, index-friendly predicate (`matter_id = ANY($readable)`), not as a policy.
    *   Fusion, rerank and expansion stay in Python, over the ids and scores these return.
    *   The database guarantees there is no bypass, through grants. The planner keeps its indexes, because the predicate is in the query, not in a policy. This is the design's own third fallback, promoted to the plan, with the benchmark reduced to confirming it.
*   **Secondary liabilities:**
    *   Candidate SQL moves into migrations, so a change to a ranking channel becomes a schema change, with deploy coupling and tested down scripts.
    *   Definer functions must pin `search_path` and be reviewed as privileged code.
    *   They are harder to debug from Python stack traces.

### B3. Major: revocation freshness against cache usefulness

*   **Where:** §6 cache key; §8 `acl_version` per firm.
*   **The false compromise:** every ACL change anywhere in the firm bumps one counter, so every cached result in the firm is invalidated. Today's global `max()` epoch behaves the same way. The cost is accepted silently.
    *   For a firm with frequent staffing changes, or a refresher that recompiles every 10 minutes, the retrieval cache becomes close to useless.
    *   The single counter row also serializes all ACL writers in the firm.
*   **Proposed resolution (Segmentation):**
    *   Version per member, or per matter, instead of per firm. Key the cache on the versions of the matters in the principal's readable set, or on a per-member counter bumped when that member's compiled access changes.
    *   Check 2 still guards the exit, so a coarse key is not needed for safety. It is only there to avoid serving old rows, and check 2 already re-checks every id on a hit.
*   **Secondary liabilities:**
    *   More counter rows, and a slightly more complex key.
    *   A bump per member must be issued by every compile path, the same burden as now, multiplied.
    *   Measure the cache hit rate in stage 1 before deciding; if it is already low, keep the firm counter (YAGNI).

### B4. Nit: proof of safety against waiting time

*   **Where:** §11 stage 3 (14 days log-only) and stage 4 (7 days of shadow per caller).
*   **The false compromise:** the design accepts that confidence takes calendar time. On a pilot with little traffic, time is a weak proxy for coverage.
*   **Proposed resolution (Preliminary Action):**
    *   Before switching `KC_FAIL_CLOSED=enforce`, replay a recorded day of production requests (ids and parameters only, no text) and the registered job set against a clone in enforce mode.
    *   Combine that with the route-introspection coverage test.
    *   Then a short live window, of days rather than weeks, confirms rather than discovers.
*   **Secondary liabilities:**
    *   A request recorder (ids only) must be built and kept honest.
    *   Replays miss timing-dependent paths (races), which the revocation suite covers separately.

### B5. Nit: the error path is passive in two places

*   **Where:** §10 ("check-2 mismatch: row dropped ... the counter is watched"); "job outside its reach: records it and continues or stops per job".
*   **The problem:** both are logged rather than acted on.
    *   A check-2 mismatch in production means check 1 is wrong for that path, and every later request on the path relies on check 2 alone. The design's rollback trigger is "mismatch rate above zero", but it is enforced by a human watching a counter.
*   **Proposed resolution (Blessing in Disguise, Beforehand Cushioning):** the first mismatch on a path turns that caller's switch back to its last safe mode automatically, as a circuit breaker, and pages the owner. A job outside its reach always stops; it never continues.
*   **Secondary liabilities:**
    *   An automatic fallback can flap if the mismatch is caused by a revocation race. Bound it with a mismatch count over a window, not a single event.
    *   An automatic downgrade must never fall back to a weaker rule. It falls back to the legacy caller, which still has check 2.

### No false compromise detected

*   **Vector starvation (§7):** iterative scan, then an exact scan below a threshold, then the bitmap only if both fail. That is a properly staged escalation, not an accepted trade-off.
*   **Profiles against one pipeline (Alternative A):** separating the readable set from ranking resolves the cost-versus-consistency tension correctly.

--------------------------------------------------------------------------------

## Order of attention

1.  **A1:** session settings against commits. This is a correctness blocker for D and for the binding in item 14.
2.  **A2 and A3, read with B2:** decide whether D is viable at all (recursion on `permissions`, writes under FORCE RLS, `LEAKPROOF`) with a short spike. Then collapse to one mechanism.
3.  **A4:** fix the stage-4 exit, which otherwise stalls on the context API and MCP.
4.  **A8 and A9:** make the release gate correctness-only, and make the exits evidence-based, so the gate stays switched on and the freeze ends sooner.
5.  **A5, A6, A10:** remove the speculative parts: snapshot reproducibility, per-job row reach, connector mechanics.
