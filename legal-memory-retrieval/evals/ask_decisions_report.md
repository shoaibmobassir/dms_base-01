# Ask the Firm decision search

## What failed

On the `mvp-v1` baseline at `db630f78`, the exact question “Flood was held to be a Force Majuere event” missed the synthetic award. It also missed the award with the correct spelling. Repeated statements of claim occupied the candidate list, and the streaming answer fell back to extracts from those statements. The same pattern occurred for a rail embargo when the award was filed under a generic document type. These reproductions use synthetic records. The expected document, lawyer’s access and indexing state in the reported deployed incident still need confirmation.

The pasted Cursor proposals describe different points in the product’s evolution. Its current documentation describes indexed text search and file reads. We tested the corresponding design choice for firm records with the existing Postgres index, ACLs and hybrid retrieval. [Current Cursor search](https://cursor.com/docs/agent/tools/search) · [Fast regex search](https://cursor.com/blog/fast-regex-search) · [Earlier semantic search](https://cursor.com/blog/semsearch)

## Benchmark and experiments

[The fixture](ask_decisions_cases.json) has 24 prompts. For the 21 answerable prompts it labels the preferred passage and, where appropriate, additional relevant rulings. Cases cover lawyer shorthand, legal spelling errors, paraphrases, opposing holdings, a generic file type, an issued ruling versus a draft, ordinary non-decision questions, explicit matter scope and search from both sides of an ethical wall. Three cases with no accessible answer exercise insufficiency and denial. The holdout slice contains three extra legal topics authored for this fixture.

The main metrics are preferred passage rank, presence in the writer’s assembled context, mean recall of all labeled passages in the first 12 hits and restricted-source exposure in hits or context. Timings include scope resolution, retrieval, ranking and context assembly. They exclude answer generation and verification. Test modes are interleaved after model warm-up with Redis off. The large fixture had 100,025 visible documents, 300,025 passages, 1,015 matters and 10,025 embedded passages. Background documents use repeated templates with heavy topic overlap. Postgres 16 ran in Docker on an Apple M2.

| First-round variant | 2,525 documents, expected passage in context | 100,025 documents, expected passage in context |
| --- | ---: | ---: |
| Release baseline | 14/21 | 13/21 |
| Spellings corrected | 14/21 | 13/21 |
| Focused indexed lookup for decisions | 18/21 | 18/21 |
| Focused indexed lookup blended with hybrid | 20/21 | 19/21 |

The first indexed probe still missed an award whose document type was generic. It also dropped the rail embargo paraphrase when it took over without a strong match. The second probe required issue terms and deciding language in the passage, excluded recognized secondary source types, and kept the best passage per document. It identified the generically filed award using the tribunal’s wording.

| Second-round variant at 100,025 documents | Expected passage in context | Mean recall@12 | Evidence p50 | Evidence p95 |
| --- | ---: | ---: | ---: | ---: |
| Release baseline | 12/21 | 57.1% | 714 ms | 1,323 ms |
| Strong matches blended with hybrid for each query | 20/21 | 95.2% | 767 ms | 1,341 ms |
| Strong matches first, hybrid when empty | 20/21 | 95.2% | 107 ms | 1,051 ms |

The short query “judgment on forfeiture waiver” surfaced intermittently through hybrid search. The strict lookup did not bridge “waiver” and “waived”. The retrieval result varied between runs in the presence of heavily tied background passages, including for the release baseline.

## Implemented

For eligible questions, Ask corrects a short list of legal spelling variants after scope resolution. It looks for issue terms and decisional language in a single indexed passage, then applies the existing document and matter access checks before selecting up to four distinct documents. Firm-wide questions use the focused results when present and fall back to hybrid search when empty. Matter and client scope keep their usual passage retrieval with relevant decision passages promoted. The search uses the existing chunk index and works with already indexed content.

The writer is instructed to attribute holdings to the deciding body, cite the deciding passage and explain differing outcomes. When the writer cannot produce a usable response, an outcome query reports that the ruling could not be verified. The stored answer version advances so asking an old question again can rerun the revised path.

The API benchmark grades the real streaming path with the configured writer and verifier. It checks the original flood wording against the two labeled rulings and page-level quotes, a negative holding, the rail embargo, insufficient evidence for a cyclone and an inaccessible scope. The baseline produced a verified negative holding and an insufficient cyclone answer, and surfaced claimant excerpts for the flood and rail embargo cases.

## Verification of the implementation

The final A/B used two interleaved runs of each query. Each mode had 48 total requests and 42 answerable requests. The evidence and access gates passed.

| Metric at 100,025 documents | Release baseline | Implemented |
| --- | ---: | ---: |
| Expected passage in writer context | 24/42 | 40/42 |
| Preferred passage ranked first | 22/42 | 34/42 |
| Mean recall@12 | 57.1% | 95.2% |
| Evidence p50 | 714 ms | 116 ms |
| Evidence p95 | 1,324 ms | 1,127 ms |
| Restricted source exposures | 0/48 | 0/48 |

The exact wording returned the two relevant rulings in both retrieval trials. The single repeated miss was the terse forfeiture query. In the live API run, the five answer and citation checks passed. The flood answer cited page 3 of each fixture ruling. The cyclone answer correctly reported insufficient evidence and included some tangential flood material. The 62 existing Ask, saved-answer, follow-up, highlight and number tests passed against the separate seeded demo database.

These measurements cover synthetic data, partial vector coverage and serial evidence requests on one machine. Postgres chose a parallel scan for a frequent-term lookup on the synthetic archive. The data supports the choice of retrieval route for the measured workload. Its latency and citation scores on production archives remain to be measured.

[Per-query retrieval data](last_ask_decisions_retrieval.json) · [Streaming answers and verified quotes](last_ask_decisions_answers.json)

## Benchmark plan for the next iteration

1. **Lock a lawyer-labeled evaluation set.** Record the incident’s expected source, version, pinpoint and permitted account, then verify that the upload has searchable text. Sample at least 120 real questions across holdings, clauses and amounts, exact matter and case identifiers, paraphrases, comparative questions and no-answer cases. Split by matter before tuning and label the supporting passages, contrary authority and source role. Include scanned orders, scanned annexes and a permission matrix across walls, private documents and firms.
2. **Compare retrieval variants on the same snapshots.** Use the current hybrid engine, the implemented decision probe and a bounded search-then-read variant that reads adjacent paragraphs from authorized documents, then retries with citation or topic aliases if evidence is thin. Score retrieval recall, answer correctness, pinpoint coverage and refusal when the expected evidence is inaccessible. Inspect failure reasons in order of extraction, indexing, scope resolution, retrieval, context packing and generation.
3. **Measure firm-scale operation.** Use representative snapshots at 10,000, 100,000 and 1 million files with realistic page counts and vector coverage. Record cold and warm p50 and p95 under 1, 4 and 12 concurrent users, plus query work, index size, ingestion throughput, time from upload to searchable and time from revocation to disappearance. Compare Postgres plans before adding an index or considering a separate search service. Include replacement, removal and concurrent uploads. Keep embeddings and extracted text keyed to document versions, with permissions checked at read time.
4. **Gate release on staged evidence.** Require the reported incident and all wall cases to pass, including zero unauthorized candidates in the model context. Compare citation-supported answer rate, correct insufficiency rate and p95 to the deployed revision on identical data. Review all severe citation errors and the lowest-scoring slices with a lawyer before widening the rollout.

## Reproduce

Start with a disposable migrated Postgres and pgvector database named `ask_bench*`. Point `DATABASE_URL` at its owner login and `APP_DATABASE_URL` at its `precentis_app` login to exercise row-level security. Use locally available MiniLM and the configured cross-encoder. Run from the application directory.

```bash
export REDIS_URL='' MODEL_DEVICE=cpu
python scripts/migrate.py
python evals/ask_decisions_bench.py --seed 2500 --modes baseline normalize indexed hybrid-indexed --out /tmp/ask-decisions-small.json
python evals/ask_decisions_bench.py --seed 100000 --modes baseline normalize indexed hybrid-indexed strong-blend production --check --out /tmp/ask-decisions-large.json
python evals/ask_decisions_bench.py --repeat 2 --check --out /tmp/ask-decisions-confirm.json
```

For the answer benchmark, configure the writer and verifier for the synthetic records and set `AUTH_ENABLED=false` in the local benchmark process so the fixture member can call the app.

```bash
python evals/ask_decisions_answers.py --out /tmp/ask-decisions-answers.json
```
