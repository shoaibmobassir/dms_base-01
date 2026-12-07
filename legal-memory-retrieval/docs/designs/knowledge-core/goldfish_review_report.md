# Goldfish Annotated Review Report

**Target:** `knowledge_core.md` (full file), Stage 5 (Initial Zoom Out), findings from `zoom_out_report.md`

**Evidence gathered since the review (2026-11-11):**

*   **Test setup.** I ran `EXPLAIN` on the private clone `legal_memory_kc` (36,752 chunks), with keyword search as the same query under two logins: the owner login, and the request login `precentis_app` with `app.firm_id` set.
*   **Owner login:** the planner uses `idx_chunks_tsv` (GIN). Time: 0.5 ms warm, 26 ms cold.
*   **`precentis_app` under today's firm-level RLS:** the planner does a sequential scan of `chunks`. Time: 44 ms warm, 935 ms to 8.3 s cold.
*   **Why:** `ts_match_vq` (`@@`), `textlike`, `texticlike` and the array operators are all `proleakproof = false`.
*   **Vector search:** `<=>` ordering keeps its HNSW index under the policy.
*   **Finding L11 (new, measured):** production requests already lose the keyword index today, because production runs requests on `precentis_app`.

## Prioritized Findings & AI Suggestions

### [Issue 1] [`zoom-out`] - Severity: Blocker (A1)

*   **Affected Scope:** Technical Plan §4 "Mechanism D: Session settings"; Risk table row 2
*   **Discrepancy Description:** Transaction-local `set_config(..., true)` is undone by each of the 394 `conn.commit()` calls. Reads after the first commit would name nobody.
*   **Rationale:** `app/db/connection.py` `_act_for` already sets the value per session and clears it in the pool's `reset` callback (`_forget_firm`), for exactly this reason.
*   ***AI Suggestion:*** PROPOSE FIX
*   ***Justification:*** Verified in `app/db/connection.py:59-68`. The existing mechanism is tested and also covers pool leaks.
*   ***Proposed Edit:***
    *   Location: §4 and the Risk table.
    *   Change: Bind the principal the way `_act_for` binds the firm: a session-level setting set at checkout and cleared in `reset`. Change the Risk-table mitigation to match.

### [Issue 2] [`zoom-out`] - Severity: Major (A2)

*   **Affected Scope:** §4 Mechanism D
*   **Discrepancy Description:** A policy on `permissions` read by its own helper recurses. FORCE RLS also filters the reads inside the compile functions, which would mis-compile the ACL.
*   **Rationale:** No migration has a `SECURITY DEFINER` function. `acl_compile_matter` and `doc_acl_compile` run as the caller.
*   ***AI Suggestion:*** PROPOSE FIX
*   ***Justification:*** Correct. Together with L11, mechanism D is withdrawn (Issue 3). The compile functions keep running unfiltered, as the owner, which the design now states.
*   ***Proposed Edit:***
    *   Location: §4.
    *   Change: Remove mechanism D. Record A2 and L11 as the reasons in Alternatives.

### [Issue 3] [`zoom-out` + `inventive-catalyst`] - Severity: Major (A3, B2)

*   **Affected Scope:** §4, §9, stage 2, item 10
*   **Discrepancy Description:** The design carries three enforcement mechanisms. Two of them hit the LEAKPROOF index problem.
*   **Rationale:** The proposal is a short `EXPLAIN` spike, then one mechanism: owner-rights candidate functions per channel, plus revoked table grants.
*   ***AI Suggestion:*** PROPOSE FIX
*   ***Justification:*** The spike has been run (see Evidence above). Policies and `security_barrier` views both lose the GIN index.
    *   **The one mechanism:** keep firm-level RLS on every table except the core read path, and revoke direct `SELECT` on `documents`, `chunks`, `document_versions` and `permissions` from `precentis_app` and `precentis_worker`.
    *   **Candidate functions:** the core reads through `SECURITY DEFINER` candidate functions (by-id, lexical, vector, metadata). Each one:
        *   is owned by the table owner and pins its `search_path`;
        *   takes the principal from the session settings, never from an argument the caller controls;
        *   puts the firm and the readable matters in its `WHERE` clause as plain, index-friendly predicates.
    *   **No weaker than RLS:** the grant revocation makes a bypass fail at runtime.
    *   **Fixes L11 as well:** the firm predicate is ordinary SQL, so the index comes back.
    *   **Stage 2 shrinks:** it now benchmarks this one mechanism against the baseline.
*   ***Proposed Edit:***
    *   Location: §4, §9, §11 stage 2, item 10.
    *   Change: Replace D and P with the one mechanism above (call it "candidate functions"). Stage 2 becomes "build and benchmark the candidate functions on a clone". Add L11 to the Problem section.

### [Issue 4] [`zoom-out`] - Severity: Major (A4)

*   **Affected Scope:** §11 stage 4 exit; item 21
*   **Discrepancy Description:** A zero-diff shadow can never pass for callers whose evidence is meant to change (context API, MCP, chat tools).
*   **Rationale:** Today the context API ranks with its own SQL and no cross-encoder.
*   ***AI Suggestion:*** PROPOSE FIX
*   ***Justification:*** Correct.
*   ***Proposed Edit:***
    *   Location: §11 and item 21.
    *   Change: Split the callers into two groups.
        *   **Same algorithm** (Ask): exit on zero diff.
        *   **Deliberate change** (context API, MCP, chat tools, research): exit on G5 recall against the stage-1 baseline. The shadow must show zero forbidden ids and zero check-2 mismatches.

### [Issue 5] [`zoom-out`] - Severity: Major (A5)

*   **Affected Scope:** G4, §6, item 20
*   **Discrepancy Description:** Identical evidence across processes, snapshots and index builds is a guarantee nobody needs. It brings a `corpus_state` table and a model-hash pipeline.
*   **Rationale:** The root cause is that the paths run different code.
*   ***AI Suggestion:*** PROPOSE FIX (partial)
*   ***Justification:*** The owner asked that the design "document how deterministic ordering and index changes are handled". So the total order on rounded scores stays, and so does a statement of how index changes are handled. `corpus_state` and the model hash are dropped.
    *   **G4 test:** both entry points call `answer` with the same arguments and get the same list within one process and one index state.
    *   **Index changes:** a rebuild or re-embed may change results, which is expected, and the harness re-baselines after one.
    *   **`profile_version`:** kept as a constant string, bumped by hand when a profile's parameters change.
*   ***Proposed Edit:***
    *   Location: G4, §6, item 20.
    *   Change: As in the justification.

### [Issue 6] [`zoom-out`] - Severity: Major (A6)

*   **Affected Scope:** §3 job registry reach; §4 job policy; item 12
*   **Discrepancy Description:** Per-job row-level reach is a second policy language. Its example uses `documents.batch_id`, which does not exist.
*   **Rationale:** `batch_id` lives on `upload_batches` and `upload_batch_files`.
*   ***AI Suggestion:*** PROPOSE FIX
*   ***Justification:*** Correct.
    *   **What stays:** jobs that act for a person read as that person; system jobs read as "firm F, system job J" on the worker login, with table-level grants.
    *   **Owner refinement 4** (minimum permissions, explicit identity, firm, purpose, audit) is met through:
        *   the registry, which holds each job's purpose and the tables it may read;
        *   table grants, which enforce those tables;
        *   one firm per run;
        *   the audit events.
    *   **What goes:** row-level reach per job.
*   ***Proposed Edit:***
    *   Location: the §3 table.
    *   Change: The "Reach" column becomes "Tables". Remove the `batch_id` example.

### [Issue 7] [`zoom-out`] - Severity: Major (A7)

*   **Affected Scope:** §3, §4, items 5, 6, 11, 13, 16, 22; Open Questions
*   **Discrepancy Description:** The design rebuilds things that already exist:
    *   `app/auth/principal.py`;
    *   `firm_context.for_each_firm` / `active_firms`;
    *   `context/permits.may_read`;
    *   `tabular._readable`;
    *   `resilience/rate_limit.py`;
    *   `evals/gate.py`;
    *   the existing wall tests.
*   **Rationale:** Verified. All of them exist.
*   ***AI Suggestion:*** PROPOSE FIX
*   ***Justification:*** Correct.
    *   `Principal` grows out of `app/auth/principal.py` and `firm_context`.
    *   The dispatcher reuses `for_each_firm`.
    *   Item 22 lists the `_readable` and `may_read` copies for deletion.
    *   The rate limit becomes a values question.
    *   `evals/gate.py` is retired in the same change that adds the new harness.
    *   The leak suite absorbs `test_walls.py`, `test_opposing_walls.py`, `test_cross_firm_routes.py`, `test_fail_closed.py` and `test_cache_isolation.py`, or lists them as members.
*   ***Proposed Edit:***
    *   Location: as listed.
    *   Change: As in the justification.

### [Issue 8] [`zoom-out`] - Severity: Major (A8)

*   **Affected Scope:** G8, §14 item 4, item 8
*   **Discrepancy Description:** A ±10 % p95 rule on every release is noisy, so the skip flag would become the normal path.
*   **Rationale:** The design's own stability bound is ±5 % across repeats on a quiet host.
*   ***AI Suggestion:*** PROPOSE FIX
*   ***Justification:*** Correct for latency. Recall on a fixed gold set is deterministic, so it is not noisy and stays in the gate.
*   ***Proposed Edit:***
    *   Location: G8 and §14.
    *   Change: Every release is gated on tests, leaks, revocation, the G3 check, and G5 recall. Latency (G7) is gated at each stage exit and on a nightly run, not on every release.

### [Issue 9] [`zoom-out` + `inventive-catalyst`] - Severity: Major (A9, B4)

*   **Affected Scope:** §11 calendar exits; the freeze
*   **Discrepancy Description:** On a pilot with little traffic, waiting 14 days or 7 days proves little, and it keeps the freeze in place for a long time.
*   **Rationale:** Route-introspection coverage is the real proof.
*   ***AI Suggestion:*** PROPOSE FIX (exits). The freeze scope is ESCALATED.
*   ***Justification:***
    *   **Exits:** each exit requires 100 % route coverage in the leak suite, the leak suite green, and at least N real calls per path, with a minimum of 3 days rather than 14 or 7.
    *   **The freeze:** the owner confirmed it "until the security migration is stable". Narrowing it to the rule and the connection layer after stage 3b is the owner's call.
*   ***Proposed Edit:***
    *   Location: §11.
    *   Change: Evidence-based exits with a minimum of 3 days. The freeze change goes to the owner.

### [Issue 10] [`zoom-out`] - Severity: Major (A10)

*   **Affected Scope:** rule part 6; §8 row 6; race test 7; §10 last row
*   **Discrepancy Description:** The design builds connector mechanics while ruling connectors out.
*   ***AI Suggestion:*** PROPOSE FIX
*   ***Justification:*** Correct. One sentence of principle stays; the mechanics move to the connector design.
*   ***Proposed Edit:***
    *   Location: as listed.
    *   Change: Remove rule part 6's mechanism, §8 row 6, race test 7 and the §10 row. Keep the sentence in Non-Goals.

### [Issue 11] [`zoom-out`] - Severity: Nit (A11)

*   **Discrepancy Description:** The counts do not match the audit: eight paths against five, and 77 against 67 defaults.
*   ***AI Suggestion:*** PROPOSE FIX
*   ***Justification:*** State how each count was made.
    *   **The five paths:** the audit's five are the search engines.
    *   **The eight paths:** the eight include list, tools and research.
    *   **The 77 against 67:** the count will be re-run in stage 0 with its pattern stated.
*   ***Proposed Edit:*** The Problem section, with each count's method stated.

### [Issue 12] [`zoom-out`] - Severity: Nit (A12)

*   **Discrepancy Description:** Too much code-level detail in the direction-setting sections.
*   ***AI Suggestion:*** DECLINE
*   ***Justification:*** The owner asked for a concrete migration plan, so it is kept in the implementation section. The wrong details (A1, A6) are fixed instead.

### [Issue 13] [`zoom-out` + `inventive-catalyst`] - Severity: Major (A13, B1)

*   **Affected Scope:** Principles; §2; §4
*   **Discrepancy Description:** Check 2 is called independent, but it comes from the same rule source as check 1, so it cannot catch a wrong rule.
*   ***AI Suggestion:*** PROPOSE FIX
*   ***Justification:*** Correct. Say exactly what each check catches.
    *   **Check 2:** catches plumbing and cache defects (a query that skipped the boundary, stale cached rows).
    *   **Rule errors:** caught by an independent **test oracle**, written separately in test code from the plain-English rule in §2. The leak suite compares the core with that oracle for every principal and document.
    *   **Why this is real independence:** the oracle is a second implementation of the rule that production does not depend on.
*   ***Proposed Edit:***
    *   Location: Principles, §2 and §4.
    *   Change: As in the justification.

### [Issue 14] [`inventive-catalyst`] - Severity: Major (B3)

*   **Discrepancy Description:** A per-firm `acl_version` empties the whole firm's cache on every ACL change.
*   ***AI Suggestion:*** PROPOSE FIX
*   ***Justification:* Stage 1 measures the cache hit rate.**
    *   If the rate is low or acceptable, the firm counter stays (YAGNI).
    *   A per-member counter is the step after that.
    *   The design states the trade-off.
*   ***Proposed Edit:*** §8.

### [Issue 15] [`inventive-catalyst`] - Severity: Nit (B5)

*   **Discrepancy Description:** Two failures are only logged, not acted on: a check-2 mismatch, and a job outside its reach.
*   ***AI Suggestion:*** PROPOSE FIX
*   ***Justification:***
    *   **Check-2 mismatch:** mismatches on a path, counted over a window, switch that caller back to its last safe mode automatically and alert the owner. A fallback never weakens the rule; check 2 stays on.
    *   **A job outside its tables:** it always stops.
*   ***Proposed Edit:*** §10.

## Resolution (2026-11-11)

The owner replied "handle the findings". Every PROPOSE FIX item was applied to `knowledge_core.md`; Issue 12 was declined as recorded. Issue 9's freeze scope was left as the owner confirmed it (the design notes the proposal). Stage 6 follows.

## Escalated to the owner

*   **Issue 9 (freeze scope).** Keep the freeze on all listed files until stage 4 ships, as now? Or narrow it to the rule, connection and auth files once stage 3b ships?
