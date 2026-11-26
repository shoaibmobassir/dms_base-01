# Ask the Firm improvement experiments

The first iteration uses the existing 571-case manifest. Two cohorts were replayed through the local streaming endpoint after the implementation. Keep the original [competitive scorecard](SCORECARD.md) as the frozen baseline.

| Test | Baseline | Candidate | Reference |
| --- | ---: | ---: | --- |
| Exact title, designated file first | 25/40 | 38/40 | Codex and Claude Code 38/40 |
| Exact title, designated file in the top five | 27/40 | 40/40 | Codex and Claude Code 40/40 |
| Any exact title first when a name is shared | 28/40 | 40/40 | Codex and Claude Code 40/40 |
| Aster, correct value and quote from the designated executed file | 45/181 | 180/181 | Codex 176/181 and Claude Code 181/181 |
| Aster, verified quote from the designated executed file | 45/181 | 181/181 | Independent quote check |
| Aster clean abstention | 4/5 | 3/5 | Open regression to investigate |
| Aster denied requests | 41/41 | 41/41 | Zero visible evidence exposures in both runs |

The two remaining title rank-one misses are duplicate titles. The interface lists the matching files with their numbers and matter context. The single strict Aster miss was a wording variant, “the Russia Regulations 2019,” with the exact value still present in the verified quote. Aster fallbacks fell from 133 to zero. Changes to generation can affect the wording of abstentions, so clean abstention needs its own gate. [Per-case comparison](lookup_and_citation_experiment.json)

## Implemented

- Ask and the palette share exact document lookup with firm, matter and document visibility checks. Ask returns matching records immediately for a complete title, an explicit file lookup phrase or a current document number. Normal questions continue through evidence retrieval. Multiple exact matches stay visible instead of selecting one based on an arbitrary label. Document version syntax remains on the existing version path.
- The answer writer, grounding code and browser share support for compound document IDs. A citation still has to match the allowed evidence. Saved answers are rechecked for document access before reopening, including files that were made private, archived or moved out of a matter.
- Title comparisons use a case-insensitive ICU collation and an index ordered by firm, title, date and ID. The first expression index on `lower(btrim(title))` did not become an index condition under the application role in the million-file fixture. The second design compares the stored title directly. [PostgreSQL collation support](https://www.postgresql.org/docs/16/collation.html)

## Performance checks

On the 40 local title replays, median elapsed API time was **10.80 s before and 32 ms after**. The p95 was **16.01 s before and 249 ms after**. These are separate replay runs on local infrastructure. The main difference is that exact navigation no longer needs model generation.

On the **1,000,003-file synthetic projection**, the application role used the new B-tree for the visible, private, screened and missing title cases. The median PostgreSQL execution times were **206–214 ms before the index** and **0.018–0.032 ms with the index**, from five plans per case. The result confirms the query plan and permission gates on the projection. It measures PostgreSQL execution only. [Plans and timing samples](exact_lookup_scale.json)

The migration runner wraps SQL in a transaction. For a large archive, create the collation and build the documented index with `CREATE INDEX CONCURRENTLY` before the normal deploy migration. Verify ICU support and a valid index under the application role in staging. The local runs use PostgreSQL 16 with ICU.

## Next experiments, in order

1. **Split matter navigation from semantic passage retrieval.** All 40 existing “paraphrase” prompts contain the literal matter title. Ask scoped all 40 correctly, and its first file belonged to the right matter in all 40, even though only 25 first files were in the labeled shortlist. Keep that frozen score, add a matter navigation metric, and build a separate held-out set of file and passage requests without a literal title. Label the required version, exact passage, plausible alternatives and near matches. Compare hybrid retrieval against document-first candidate selection followed by passage reranking and bounded local reading. [Paraphrase diagnosis](paraphrase_diagnostic.json)
2. **Rank related matters and clean up no-answer behavior.** On the 24 relationship prompts, where the requested matter is the anchor, grade related candidates separately from the anchor. Compare the existing graph candidates with a ranked set using relationship type, client context and a verified link. On the nine no-answer requests, test whether irrelevant references are withheld while relevant search refinements remain available. Add near-miss and inaccessible-source twins and reject any new exposure.
3. **Prove who decided what.** The bounded reader previously lifted public judgment quality from 4/11 to 8/11. Freeze a holdout by judgment, with first-page orders, end orders, annexes, dissent, cited prior orders and party submissions. Compare ranked passages only, local reads around candidate passages, and local reads plus an explicit order lookup. Use blind review and deterministic quote/page checks. A holding or disposition must have the right speaker, polarity, result and pinpoint.
4. **Measure production behavior.** Replay the same permission-aware tasks on 1M and 10M representative files with concurrent indexing, deletion and access changes. Measure first usable evidence, final answer, index freshness and revocation. Run single requests in the file agents for comparable timing. Cursor still needs a usable login before it can enter the comparison.

The next release decision should use held-out answer and citation quality, stable exact lookup, zero access exposures, and live performance under load. The local branch has not been deployed.
