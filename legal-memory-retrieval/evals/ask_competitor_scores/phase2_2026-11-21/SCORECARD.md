# Ask the Firm experiment round two

This round ran 64 new cases and 282 local API replays across the variants. I froze 40 synthetic document searches without canonical matter or document titles, 14 questions about three full judgments, and 10 requests for absent records. The document searches cover 10 new matters, with a filed copy, draft, court order, and internal note per matter. Each matter also has a screened copy. Half of the searches specify a matter through the app. The judgment labels were checked against the PDFs before the replay. [Document manifest](purpose-manifest.json) · [Judgment manifest](judgment-manifest.json) · [Absent-record manifest](absent-manifest.json)

Ask ran through the local streaming API using the application role. Codex searched read-only files containing the same authorized records. Codex also judged anonymized judgment answers. Claude Code reported its five-hour account limit and a 7:30 p.m. IST reset. The runs below use no fresh Claude score.

## Document search

| System | First | Top five | First with matter selected | First firm-wide |
| --- | ---: | ---: | ---: | ---: |
| Current Ask | 32/40 | 37/40 | 16/20 | 16/20 |
| Ask with lexical and semantic candidate union | 33/40 | 39/40 | 16/20 | 17/20 |
| Ask with candidate union and document-purpose reranking | 37/40 | 39/40 | 20/20 | 17/20 |
| Ask with reranking and a stream gate based on the final answer status | 27/40 | 28/40 | 11/20 | 16/20 |
| Ask with direct file selection and required excerpt | 32/40 | 32/40 | 16/20 | 16/20 |
| Codex | 40/40 | 40/40 | 20/20 | 20/20 |

The union recovered two top-five misses. Reranking matched the requested lifecycle or role against metadata after passage relevance ranking and moved five cases into first place relative to current Ask. All three remaining first-place misses were firm-wide. The variants exposed zero screened copies and zero out-of-scope documents in the checked stream or final document fields. The matching rules and synthetic fixtures were developed in the same round. [Per-case ranked IDs](purpose-scores.json)

## Judgment evidence and attribution

| System | Correct source PDF | Exact quote on labeled page | Accurate attribution | Passed all four blind checks |
| --- | ---: | ---: | ---: | ---: |
| Current Ask | 13/14 | 7/14 | 9/14 | 3/14 |
| Ask reading to the end of the deciding opinion | 14/14 | 10/14 | 11/14 | 7/14 |
| Ask with source-role labels and citation gate | 14/14 | 12/14 | 14/14 | 12/14 |
| Codex | 14/14 | 9/14 | 14/14 | 10/14 |

The role-aware prototype reads bounded passages from an identified opinion or named separate opinion. It labels the source role for the writer, restricts the grounding verifier to the selected evidence, and checks that shown citations come from the eligible source pages. Blind review requires accuracy, completeness, attribution, and a pinpoint that supports the outcome. Reviewers may accept a verified alternative pinpoint. The independent exact-quote score uses the predeclared pages. The role-aware path had a higher pass count on this slice and both systems reached full attribution. All three holdings files share the U.S. Supreme Court slip-opinion format. [Blind verdicts](judgment-blind.json) · [Quote checks](judgment-deterministic.json) · [Ohio v. EPA](https://www.supremecourt.gov/opinions/23pdf/23a349_0813.pdf) · [CFPB v. Community Financial Services Association](https://www.supremecourt.gov/opinions/23pdf/22-448_o7jp.pdf) · [Harrow v. Department of Defense](https://www.supremecourt.gov/opinions/23pdf/23-21_3e04.pdf)

## Absent records and the evidence stream

| Variant | Cases with preliminary document cards or sources | Cases with final document cards or citations | Clean abstention |
| --- | ---: | ---: | ---: |
| Current Ask | 10/10 | 10/10 | 0/10 |
| Candidate union and document-purpose reranking | 10/10 | 10/10 | 0/10 |
| Stream gate based on the final answer status | 0/10 | 0/10 | 10/10 |
| Direct file selection and required excerpt | 2/10 | 2/10 | 8/10 |

Current Ask and the reranker attached records even when their final answer reported no match. Buffering the document results until final verification cleared both evidence surfaces on the 10 absent-record cases. The general answer writer treated several genuine matches as insufficient, and the same gate hid them on the positive suite. The direct selector required an authorized document ID and a literal supporting excerpt. It still accepted two topical distractors and rejected eight genuine matches. Clean abstention in this table measures structured evidence and the final status. A short, neutral abstention message needs a separate check, since some final answers still described related records in prose. [Absent-record outcomes](absent-scores.json)

## Decision

Carry the source-role gate forward to more courts and document layouts, including orders without reliable headers and cases comparing several opinions. Continue document-purpose reranking in the matter-selected slice. Test a document-specific verifier that scores topic, requested action and record version independently so a related excerpt alone cannot get through. The next validation batch should include real filings with deduplicated document families, new matters, and larger judgments with heterogeneous layouts. Follow those checks with the frozen 571-case regression and full API load tests. The variants ran through experiment switches in the local harness.
