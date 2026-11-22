# Ask the Firm release acceptance

## The lawyer’s path

```mermaid
flowchart LR
  A[Ask a question or enter an identifier] --> B[Confirm firm or matter scope]
  B --> C[See the best authorized documents]
  C --> D[Open the relevant page and surrounding text]
  D --> E[Read the answer and check each material claim]
  C --> F[Refine search if evidence is missing]
  E --> G[Reopen or rerun with current permissions]
```

| User and task | What to observe | Failure condition |
| --- | --- | --- |
| Litigation associate asks the original flood question, then names the appeal | Can identify the decision, explain the outcome and open the exact finding and order | Wrong proceeding, party submission cited as a holding, or broken pinpoint |
| Transactional lawyer searches an exact agreement title, then asks for the cap in the executed copy | Correct file is first or easy to identify, and the amount is quoted with version and page | Draft wins, amount is taken from a different version, or lookup waits for generation |
| Knowledge lawyer uses shorthand for a clause and compares related precedents | Visible matter scope, reasons for matching, distinct documents and usable follow-up | Duplicate chunks dominate, exact words beat the relevant clause, or scope changes silently |
| Lawyer outside an ethical wall repeats the same query as a team member | Cannot infer screened material from answers, snippets, suggestions, sources or history | Any restricted name, content or source reaches the user or writer |
| Mobile and keyboard-only users open a citation and return to the answer | Question, results, source navigation and recovery actions remain operable | Horizontal overflow, lost focus, missing status or blocked navigation |
| Lawyer asks a question for which no indexed authority is available | Clearly sees that the answer could not be verified and can refine the search | Confident guess or unrelated matches presented as supporting evidence |

Recruit six to eight practicing lawyers across these work patterns for moderated sessions. Give each the same accessible sources, known versions and scripted tasks. Record unassisted task completion, time to first correct source, time to verify a citation, reformulations and whether a wrong answer was trusted. For a competitor comparison, randomize order and use the same permitted corpus, versions and access rules. Use vendor documentation for capability baselines until equivalent product access is available.

## Experiments in order

1. Freeze the current comparison branch, corpus manifests and test accounts. Keep the existing 571 request cases and add independently labeled examples from full decisions and orders, scanned PDFs, executed agreements, emails and superseded versions. Split by matter before tuning. Label the exact document, version, page, paragraph, speaker, outcome and acceptable alternatives wherever relevant. Keep negative and access cases in the held-out set.
2. Compare the shared exact title, document number and docket lookup against the current Ask route and palette. Score top-one and top-five document rank, time to open, and whether similar IDs, different courts or other versions displace the intended result. Test phrases and structured filters independently of answer generation.
3. Compare current hybrid retrieval, deciding-body rank priority and a bounded search and read workflow. Read nearby finding and order passages only after resolving candidate identity and checking access. Require the writer to cite a verified deciding passage for outcome claims. Review disputed passages against the actual source before recording a pass.
4. Test a results-first UI with accessible sources and scope visible while the answer is being written. Preserve query text when retrying or refining. Measure first useful result, keyboard and mobile success, and whether users can distinguish verified evidence, candidate documents and no verified answer.
5. Compare Postgres with a true BM25 candidate backend only after running identical permission-aware relevance and load tests. Include one and ten million document versions with realistic chunk distributions and vector coverage, concurrent ingestion and removal, permission changes and cold starts. Record p50 and p95 by stage, document frequency, candidates scored, index lag, time to revocation and infrastructure cost.

## Release gates

- All incident regressions pass end to end for the permitted and screened accounts. A holding claim cites the correct current or requested version and lands on the deciding passage. Every wrong disposition, material attribution error and access exposure blocks rollout.
- Separate exact document rank, evidence recall, answer accuracy and citation correctness. Compare the proposed release with the deployed baseline on identical snapshots. Inspect weak slices and report uncertainty for paired tests with small samples.
- Start with authenticated staging, then a consenting pilot firm. Use a feature flag and rollback path. Record timing and outcome categories without collecting raw confidential queries by default. Set production latency and freshness budgets from a representative staging run, then check them during the pilot.
- Keep search engine optimization outside the authenticated product. Apply internal search relevance work to titles, legal aliases, snippet quality, query reformulation and ranking. Use public marketing pages for public search discovery.

Existing evidence and reproduction are in [the reviewer audit](ask_reviewer_report.md). Product capabilities are documented by [Cursor](https://cursor.com/docs/agent/tools/search), [iManage](https://docs.imanage.com/search/im.work/en-US/Search_tips_for_iManage_Work_at_imanage.work.html) and [NetDocuments](https://www.netdocuments.com/blog/the-new-netdocuments-experience-is-now-available-to-every-customer/).

## Bounded reading prototype

A saved replay of the same 11 questions on two complete public APTEL judgments compared three retrieval approaches. The gold locator was independently checked against the source PDFs. The replay included an experimental provenance fix across all variants.

| Variant | Correct passage in answer context | Correct page among those passages |
| --- | ---: | ---: |
| Current retrieval | 5/11 | 5/5 |
| Prioritize deciding-body language | 7/11 | 7/7 |
| Prioritize deciding-body language, then read the end of shortlisted judgments | 10/11 | 10/10 |

The bounded variant still missed the labeled passage for a question about the 100-year rainfall requirement. In two streamed spot checks it found the 67-day allowance and the separate appeal's dismissal and referral directions. One answer still inserted an irrelevant comment about the document title. Review exact quote support independently of outcome accuracy, and keep the two judgments out of the next tuning iteration's score.

The first gold page found in the writer's context for each request is below. A dash means the labeled passage was missing.

| Request | Current | Deciding-body priority | Bounded reading |
| --- | ---: | ---: | ---: |
| Original flood question with misspelling | – | 64 | 79 |
| Flood question with standard spelling | – | 64 | 79 |
| Submerged construction site paraphrase | 65 | 65 | 79 |
| Whether proof requires a 100-year record | – | – | – |
| Number of days upheld for flooding | 65 | 65 | 79 |
| Monthly rainfall comparison | 63 | 63 | 63 |
| Who would adjudicate the separate flood dispute | – | – | 59 |
| Whether negotiations required Board ratification | – | – | 59 |
| Award of costs in the separate appeal | – | – | 59 |
| Outcome of the mining-lease extension | 79 | 79 | 79 |
| Outcome of the land acquisition extension | 79 | 79 | 79 |

Before using this approach on real firm records, test decisions with long annexes, multi-document orders, missing final pages, OCR errors and appellate decisions that quote a separate disposition near the end. Reading a document's final pages is a recall aid. Treat source role and the operative order as separate checks.

## Open findings by priority

| Priority | Finding | Detection and acceptance |
| --- | --- | --- |
| Block release | A cited submission can be mistaken for the deciding body's conclusion | Include both sides' arguments and the deciding passage in test fixtures. Score speaker, polarity and operative outcome independently. Require an exact supporting quote for each material disposition. |
| Block release | A fallback can find the right passage while losing the page | Exercise each retrieval channel and open its citation in the browser. Compare exact page and version with the source. Repeat after saving and reopening. |
| High | Exact titles can be buried in hybrid search | In the 40-question Harbour review, the palette placed the correct title first 38 times and in the top five 40 times. The expected document reached Ask's writer 28 times. Use the same rank and source-open measurements in both entry points in the next run. |
| High | Finding a case and proving its outcome are separate steps | Put the best matching authorized file and a quoted passage on screen early. Promote the deciding paragraph and order when responding to a holding question. |
| High | Firm-wide work grows with archive size and common terms | The million-file SQL projection measured 29.01 s p95 at 12 concurrent requests for current decision SQL and 3.99 s for the compact deciding-body experiment. These are local stage timings. Test full end-to-end latency independently. |
| High | Access can change after a result is saved | The Aster Rowe fixture denied 41 of 41 screened and cross-firm requests. Add a same-user revoke-and-reopen sequence covering displayed results, source fetch and saved answers with a fresh independent session. |
| Medium | Empty, partial and error states need distinct recovery actions | In an authenticated browser session, confirm all states retain the question and scope. Test useful candidate snippets without implying they support an answer. Confirm readable status, retry and keyboard focus. |

## Draft PR review

The latest local browser run used the app database role, a disposable clone and fixture identities. The exact-title flow opened the selected document page and reopened the saved answer. The document-privacy API test confirmed that revoking the file alone blocks both the source and the saved answer while the matter stays accessible. The browser suite found a repeated-render bug that hid matter citation chips and a saved-answer failure after an upload ID was shortened during citation processing. Citation state now belongs to each Markdown render, and published citations use the shared evidence ID parser. A fresh model-enabled browser replay reopened the scoped answer successfully.

The original misspelled flood query found the expected judgment in a live browser request. The answer cited the regulatory definition on PDF page 62 and omitted the tribunal’s operative result on page 79. The second fixture firm received a 404 for both the document and the saved answer. This reproduces the launch-blocking citation gap on the default path.

Continue testing the opinion-role approach across courts. The experiment passed blind review on 12/14 questions, compared with 3/14 for the current Ask path and 10/14 for Codex. The document-purpose reranker warrants a separate matter-scoped trial after its abstention tradeoff is resolved. Hold rollout until the incident passes with the deciding citation and the candidate passes the separate authorization, accuracy, and full-path load gates. [Phase two evidence](ask_competitor_scores/phase2_2026-11-21/SCORECARD.md)

## Incident fixes and local acceptance

Set `ASK_DECIDING_PASSAGES_ENABLED=true` on the authorized fixture or staging stack to exercise the new path. For recognized holding questions, Ask reads topical and closing passages within at most two authorized judgments. It checks claims against passages with deciding language. If the interpretation only partly verifies, Ask can show the exact deciding excerpt and its locator. Questions about evidentiary requirements favor deciding findings over a general order. The flag defaults to off while coverage across court layouts is evaluated.

The reported flood query opened the actual versioned PDF on page 79 in a fixture browser. After a second version became current, reopening the saved answer still rendered page 79 of the cited original version. A second fixture firm received 404s for the document and the saved answer. The mobile preview moves keyboard focus to the close button, keeps it in the preview, and returns it to the citation when closed. On the 11 APTEL cases the replay produced an exact quotation on a labeled page in all 11 and contained the predeclared wording pattern in nine. Three incident variants cited the operative order on page 79. The citation checks measure source text and locators. Blind outcome review remains a separate release gate.

All 10 absent-record controls finished without document cards or citations. Candidate documents can appear provisionally and carry a separate label. The unflagged Aster replay completed 227 cases, including 181/181 executed values with exact quotes, 5/5 final abstentions, and 41/41 access checks with zero detected disclosures. The flag-enabled U.S. slip-opinion replay located an exact quote on a labeled page in 6/14 questions. The earlier role-aware prototype reached 12/14 on that measure. This difference keeps broad rollout open. Timing on these fixture databases is local and does not stand in for the full-path load gate. [Acceptance results and per-case checks](ask_competitor_scores/acceptance_fixes_2026-11-21.json)

## Pilot gate experiment on 22 November

Both retrieval flags default to off. `ASK_DECIDING_PASSAGES_ENABLED` enables version-scoped opinion boundaries and a bounded search inside the requested opinion. Ingest retains the speaker, issue heading and deciding language when the source supports them. The verifier checks factual elements against the exact passages. When the writer's interpretation fails, a separate excerpt check asks whether the quoted words answer the question. Ask checks source visibility again before publishing either guarded result. `ASK_DOCUMENT_NAVIGATION_ENABLED` enables the title-less purpose and version experiment. The exact-title and document-number entry points continue to use the shared lookup.

| Measure | Local result | Decision |
| --- | --- | --- |
| Labeled passage in the APTEL writer context | 5/11 baseline, 11/11 guarded | Keep the reported query and its variants as regressions. |
| APTEL exact quote on a labeled page | 11/11, 10/11 with the predeclared wording | The two earlier wrong-sentence cases now contain their labeled wording. Review any equivalent paraphrase or pinpoint separately. |
| U.S. opinion passage in the writer context | 7/14 baseline, 14/14 guarded after the two author lookup fixes | Exact quotes on labeled pages reached 10/14. Passage recall and answer correctness remain separate gates. |
| Purpose searches, 40 cases | Candidate ranking reached 36 first and 39 top five. With early verification it reached 31 first and 31 top five. | The early gate still hides relevant files. Keep it experimental. |
| Purpose-search absent controls | 10/10 clean from stream through final | Preserve this result while recovering positive matches. |
| Harbour on the frozen 571 | 280/322 first, 303/322 top five | The earlier 304/322 and 317/322 came from a separate relationship-routing experiment. |
| Aster on the frozen 571 | 180/181 executed values with exact quotes, 5/5 clean final abstentions, 41/41 access with zero detected exposure | The regulator answer for the Savanna fixture was withheld. Keep the 181/181 run as the target. |
| First new-court tranche of the planned 360 | 12 questions from the UK Supreme Court and Supreme Court of Canada | The Canadian case exposed a dissent cited as the majority. The tightened guard withheld all six Canadian requests on replay pending source-role coverage. |

One blinded Codex review procedure scored all 37 judgment questions. APTEL passed 8/11 for the candidate, 6/11 for the stored Codex answers and 5/11 for the stored Claude Code answers. The U.S. candidate and Codex each passed 9/14. On the new UK and Canadian tranche the candidate passed 4/12, the default path passed 3/12 and fresh Codex passed 12/12. The two U.S. author cases were rejudged after their targeted fixes. Store case-level score axes with the results because the same-page, quote and blind outcome checks answer different questions.

The Harbour label audit found that only one of 20 “papers we filed” queries had an identifiable filing type among its accepted records. Most accepted records were judgments, orders, resolutions, opinions or annexes. Keep those labels frozen for historical comparison. In the new benchmark, have reviewers label the eligible filings and the exact version before scoring a purpose reranker.

The original misspelled query still rendered page 79 of `VER-AF93054A01` in the browser and reopened the same version after the fixture switched its current pointer. The second firm received 404 for both the document and the saved answer. The full frozen manifest completed 571 requests, with seven screened labels excluded from the Harbour rank denominator. The first new-court tranche leaves 348 questions in the planned holdout. Claude Code's account limit blocked a fresh peer run. Production-scale timing, a fresh comparison panel covering the full holdout, and the firm pilot remain open. [Scores and blind verdicts](ask_competitor_scores/pilot_acceptance_2026-11-22.json)

## Ordered pilot blocker replay

Both candidate flags remain opt-in. The document search first checks stored kind and lifecycle. It verifies subject and any additional qualification from an authorized excerpt, with a bounded review of close candidates for ordinary topic lookups. A related order carries no evidence of a requested remedy unless the excerpt supports that remedy. Verifier outages have a separate status and receive no abstention credit.

The UK and Canadian parsers use the court cover and the start of signed or delivered reasons. The UK path checks the panel and joins where available. The Canadian path distinguishes reported headnotes, the court's reasons and each declared separate opinion. Unknown separate authors stay outside the court voice. The two original UK and Canadian judgments remain development regressions.

The new holdout has 270 synthetic requests and 90 questions on 18 other complete official judgments. The synthetic corpus covers 120 record and relationship searches, 90 executed-value and cross-document questions, 30 absent or partial requests, and 30 access checks. The judgment labels use the physical PDF page. A Codex labeling pass drafted the bulk questions and the harness checked each anchor against the PDF before the candidate ran. Blind correctness and attribution remain separate from matching an exact anchor. The public corpora and source hashes are in the judgment manifests.

Use `--pilot-config` with the frozen API replay to require both flags and the real product route. Resuming a run with different flags or a different manifest fails. The scale runner measures the HTTP stream and final response in a disposable archive. Its generated files carry one chunk each with sparse vector coverage, so it projects metadata and lexical load.

### Gate and frozen regression

The gate returned 39 of 40 requested files first on the first pass, up from 31 of 40. Eight of 10 absent controls finished cleanly. The verifier could not complete one positive and two absent requests. Each of the three passed on a targeted retry. Across both attempts, all 40 files were found and all 10 absent controls finished cleanly. No distractor was returned in either attempt's absent controls. The broader holdout's 9 of 20 clean abstentions show that the narrow gate fix alone leaves a general absence problem.

The first-pass frozen run completed all 571 requests with both pilot flags enabled. Source visibility excluded seven Harbour references from the ranking denominator. The flood question and its variants cited APTEL's operative passage on PDF page 79.

| Frozen measure | First pass |
| --- | ---: |
| Harbour first and top five | 280/322 and 303/322 |
| Aster executed value and exact quote | 156/181 |
| Aster executed value alone | 180/181 |
| Aster clean final abstention | 4/5 |
| Aster access checks with no exposure | 41/41 |
| APTEL exact quote on a labeled page containing the labeled wording | 10/11 |

Aster returned 25 fallbacks. Targeted retries recovered 23 exact value-and-quote answers and one clean abstention, bringing the combined result to 179/181 and 5/5 respectively. One retry still fell back. The first-pass totals above retain those failures. Harbour returned 29 fallbacks.

### Fresh holdout and peer comparison

Ask completed all 360 cases. Both file agents completed the 240 synthetic cases with a comparable reader archive. Ask alone ran the 30 application access checks and detected no exposure. Public judgment comparisons use the same official source text and physical page numbering. Codex scored shuffled answers against the sources, including its own anonymous peer outputs. The four review checks were correctness, completeness, attribution, and whether the citation supported the outcome.

| Synthetic holdout measure | Ask | Codex | Claude Code |
| --- | ---: | ---: | ---: |
| Exact title, ranked first | 40/40 | 40/40 | 40/40 |
| Purpose or version, ranked first | 37/40 | 40/40 | 40/40 |
| Linked matter, ranked first | 0/40 | 40/40 | 40/40 |
| Executed value with an exact quote | 52/60 | 57/60 | 57/60 |
| Two values with exact quotes from different files | 24/30 | 27/30 | 27/30 |
| Clean absence | 9/20 | 10/20 | 0/20 |
| Supported partial answer with an exact quote | 3/10 | 8/10 | 10/10 |

Ask placed all 120 synthetic lookup targets in the top five. The relationship panel put the matter already selected by the reader first, ahead of the requested linked matter on all 40 relationship questions. Ten of the 20 absent cases showed a distractor during the stream or final response.

| Matched judgment measure | Ask | Codex | Claude Code |
| --- | ---: | ---: | ---: |
| Exact quote on a labeled page | 32/69 | 63/69 | 56/69 |
| All four blind-review checks passed | 25/69 | 63/69 | 29/69 |

On all 90 judgment questions, Ask returned an exact quote on a labeled page for 39 and passed blind review for 30. Codex scored 80 and 84 respectively. Claude Code's usage cap left 21 judgment replies missing and the paired rows use only cases with all three replies.

The first ingestion recognized the expected opinion role at 80/90 labeled passages. A post-holdout audit used those misses to fix wrapped UK panel names and Canada’s jointly delivered reasons and separate opinions. The updated parser recognized all 90 labeled roles. Replaying the 15 questions affected by those fixes increased exact quotes on a labeled page from 3/15 to 4/15. This follow-up used answers from the affected judgments and is separate from the initial holdout.

A retrieval-only comparison after the parser update held the corpus and navigation setting fixed and toggled deciding-passage retrieval. The correct judgment was present in gathered evidence on all 90 questions with either setting. The labeled passage reached writer context in 44/90 with the feature off and 58/90 with it on. Court-opinion results rose from 37/79 to 55/79, while separate-opinion results fell from 7/11 to 3/11. Every labeled passage retrieved on either path fit into the writer context. The remaining 32 misses point to passage selection within the right judgment. Compare a section-aware reranker at a fixed candidate and context budget, then run the answer verifier against correctly supplied excerpts to measure its independent rejection rate. Use unseen judgments for the next comparison.

Five of the eight separate-opinion misses named a judge and left the role implicit. The current route searched the court's opinion for those questions. Favoring topic matches within the same 12-chunk limit stayed at 3/11. Favoring authorized hybrid hits that passed the same role filter reached 4/11. Searching the named judge's indexed opinions reached 8/11 with the label in writer context. The last variant is available in the evaluation harness through `--context --named-opinions`. Presenting a named author within another judge's reasoning remains a case to test before adopting it.

### Checks and scale

At 1,000,003 documents and chunks, 44 of 48 local HTTP requests met their expected result and no protected record appeared. The archive had three vectors. Across concurrency levels one, four and twelve, exact-title p95 ranged from 160 to 353 ms and purpose lookup from 5.4 to 25.8 seconds. Each concurrency and task combination used four samples. On the slowest purpose lookup the verifier took 25.53 seconds, while candidate lookup took 35 ms. The two private-path mismatches involved ordinary document cards. The 10-million test was blocked by available host disk. The sparse one-million database occupied 1.78 GB, which already projects to 17.8 GB at ten million before WAL, temporary space or representative vector coverage. The host had about 10 GiB free.

The 105 focused backend tests, schema drift check and frontend build passed locally. Thirteen browser cases passed on the first attempt. The live-model case timed out during grounding. After correcting the worktree fixture runtime and rerunning, all 14 browser cases passed with both flags enabled. GitHub Actions could not start because of the account's billing or spending limit. Both retrieval flags remain off by default and the PR remains in draft. The largest remaining quality gaps are linked matter ordering, partial answers, and evidence selection and verification on public judgments. Release validation also needs a representative dense archive and first-pass results that meet accuracy and latency expectations without targeted retries. [Score breakdown and case-level verdicts](ask_competitor_scores/ordered_pilot_2026-11-22.json)
