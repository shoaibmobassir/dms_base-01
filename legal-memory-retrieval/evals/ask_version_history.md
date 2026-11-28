# Ask the Firm version history experiments

The prototype uses the DMS's immutable versions and records when each copy entered the DMS. A question that names one matter document by DOC ID or exact title in double quotes can list its versions, read a numbered version, compare two versions, or retrieve the version on file at the end of a given UTC date. Comparisons preserve addition and removal evidence from each version. Inline citations open their own versions. Saved results recheck document and version access, and purging a version removes saved answers that quoted it.

Four queries to try

- Show the version history of "Supply Agreement".
- What did version 1 of "Supply Agreement" say about notice?
- What changed from v1 to v2 in "Supply Agreement"?
- What notice was on file in "Supply Agreement" as of 2026-01-15?

The live prototype uses deterministic keyword matches and exact excerpts. It is limited to explicitly identified matter documents and bounded text comparisons. A missing version, purged content, or ambiguous document produces an abstention. Legal terms in force require effective-date evidence. That capability was evaluated offline.

## Offline evidence selection

| Dataset | Latest only | Effective date only | Effective date and recorded date |
| --- | ---: | ---: | ---: |
| Synthetic supply agreement, three independent clauses, late amendments, prospective changes, and a conflict | 3/16 | 6/16 | 16/16 |
| Published Blackbaud lease deadlines and landlord changes | 1/13 | 13/13 | — |

The synthetic scorer requires the full expected set of supporting records. The cases include the same effective day queried before and after the firm learned of a correction, and two active sources when a conflict cannot be resolved by chronology. Semantica's public temporal adapter returned the same 16 support sets, and its rule engine derived a payment consequence only after the relevant clause took effect. All 49 upstream temporal truth-maintenance tests passed. [Semantica temporal model](https://github.com/semantica-agi/semantica/blob/084a6d440ed12efbd47e4951887bb43193e2cbaf/docs/reference/temporal_truth_maintenance.md)

The lease replay loads Utopia's published questions and its interval grader. For the 13 cases covered by the deadline and landlord timelines, the inputs use the annotated amendment dates and terms in the corpus README. The other five cases cover different fields. This replay measures how the same facts answer historical questions after interval filtering. Full upstream ingestion, amendment matching, date extraction and live answer generation were outside the run. [Utopia lease benchmark](https://github.com/deeplethe/utopia/tree/04b5e2418d9b5e7370fc037c8c629b2e9c7cefa9/scripts/bench/corpora/contracts) · [Utopia two-wave QA benchmark](https://github.com/deeplethe/utopia/blob/04b5e2418d9b5e7370fc037c8c629b2e9c7cefa9/scripts/bench/temporal.mjs)

## Reproduce

Run from `legal-memory-retrieval`.

```bash
python evals/ask_bitemporal_eval.py
python evals/ask_bitemporal_eval.py --semantica --utopia /path/to/utopia
python -m pytest -q tests/test_ask_version_history.py tests/test_version_purge.py
```

The optional Semantica run requires its checkout on `PYTHONPATH` or an installed package in a supported Python environment. The DMS tests require a disposable migrated PostgreSQL database with the CI fixture from `scripts/seed_ci_minimal.py`.

The next accuracy comparison should grade the extracted amendment-to-clause link, both dates and the exact source passage independently on held-out matters. That would measure the errors excluded by these pre-annotated replays before connecting effective-date reasoning to Ask.
