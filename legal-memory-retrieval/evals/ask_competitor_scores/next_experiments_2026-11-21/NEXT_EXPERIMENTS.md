# Ask the Firm experiment plan

Keep the 571-case set fixed as a regression suite. Use the same source bytes, identities, scopes, and scoring rules across variants. Store the final response, stream evidence, authorization outcome, ranked IDs, citation checks, and latency by stage for each case. Give file agents only the records the corresponding Ask user can open. Freeze provider versions, prompts, budgets, and judge criteria for each comparison.

| Order | Experiment | Variants | Decision |
| --- | --- | --- | --- |
| 1 | Related-matter navigation | Current blended panel, typed traversal, typed traversal with coverage for reciprocal and manually linked relationships | Advance typed traversal if it improves rank and handles relationship direction, distinct edges, sparse metadata, restricted targets, and multi-intent queries. Keep the anchor available as context. Measure the lookup and panel hydration separately. |
| 2 | Matter and document retrieval | Current scoped hybrid, candidate union with literal and alias lookup, candidate union with a bounded role-aware reranker | Measure matter recall, eligible document rank, and evidence passage recall separately. Use lawyer-assigned relevance for open requests such as “papers we filed.” Measure exact-record titles and contextual searches separately. |
| 3 | Judgment evidence | Current hybrid, author-first ranking, end-of-file read, court-opinion boundaries, boundaries plus issue and speaker validation | Assign each passage a source role and record the governing issue and disposition when available. Reserve context for the deciding opinion and its order. Require a supporting pinpoint or a qualified answer. Compare role and passage recall before adding generation. |
| 4 | Executed fields and no-answer behavior | Current writer, verbatim values, deterministic extraction for explicitly labeled fields, current final cleanup, evidence-sufficiency gate before streaming | Separate zero support from verified partial findings. Preserve source spelling and figures for field answers. Check both the stream and final payload and score useful partial answers separately. |
| 5 | Scale and interface | Current PostgreSQL paths, indexed exact metadata and links, permission-filtered lexical and vector retrieval with bounded reranking | Run the Ask API and browser flows at 1 million and 10 million documents, with realistic passage counts, high-fan-out matters, skewed firm sizes, and concurrent ingest and ACL changes. Record time to first evidence, p50/p95/p99, timeouts, query plans, and index freshness. Have lawyers verify the deciding passage in the source viewer and measure time to verify. |

## New 360-case validation set

| Slice | Cases | Examples |
| --- | ---: | --- |
| Document and relationship retrieval | 120 | Forty exact or near-exact IDs and titles, forty purpose-based searches that omit the canonical title, and forty directed or reciprocal relationship requests. Label all genuinely relevant files for open requests. |
| Executed values and quotations | 90 | Sixty single-field and thirty cross-document questions. Use executed agreements, superseded drafts, amendments, tables, and inconsistent OCR. |
| Judgment answers | 90 | Hold out complete matters and judgments by court and layout. Include dissents, concurrences, quoted lower-court rulings, separate opinions, partial grants, and missing operative sections. |
| No answer and partial support | 30 | Cover missing records, irrelevant candidate passages, and support for only part of the question. |
| Access and revocation | 30 | Cover cross-firm isolation, matter walls, document ACLs, revoked permissions, and saved answers. Verify evidence events as well as the final response. |

Freeze the new questions, authorized corpus, gold passages, and scoring rules before running the candidate. Keep development and validation grouped by matter and source. Compare the candidate, current Ask, Codex, and Claude Code on the same eligible questions. Record Cursor separately when an authenticated, reproducible runner is available. Counterbalance blind candidate order. Use two independent reviewers on disputed holdings and report judge agreement separately from exact quote verification.

Advance to a controlled rollout only after the candidate beats both reference tools on the measures with headroom, ties the ceiling on perfect measures, holds access exposures at zero, and meets the existing latency targets on the scaled workloads. Publish paired case changes, regressions, and failures by slice. Require a lawyer to be able to open the exact cited page or paragraph from the answer.
