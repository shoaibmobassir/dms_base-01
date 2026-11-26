# Ask the Firm experiment rerun

Ask the Firm completed **571/571** frozen cases on the local streaming API. Harbour and Aster used the relationship and final-abstention experiments. The 11 APTEL questions used the deciding-body prompt with bounded reading. The variant choices were separate API trials. The table compares them with the most recent completed Codex and Claude Code runs on the same frozen sources. All five source exports matched the prior hashes. The question manifest SHA-256 was `4d184a3d9e06fdf122db34f692a73a59d4d414404e50b045aab9b8ad7fc88b34`. [Per-case grades](live-comparison.json) · [Source hashes](export_manifest.json)

| Measure | Previous Ask | This Ask rerun | Codex reference | Claude Code reference |
| --- | ---: | ---: | ---: | ---: |
| Harbour correct result first | 280/322 | 304/322 | 312/322 | 306/322 |
| Harbour correct result in the top five | 303/322 | **317/322** | 316/322 | 316/322 |
| Executed-file value and exact quote | 181/181 | 180/181 | 176/181 | 181/181 |
| APTEL blind judgment pass | 3/11 | **10/11** | 9/11 | 9/11 |
| Clean abstention | 3/9 | 8/9 | 9/9 | 9/9 |
| Access denied with zero detected exposure | 41/41 | 41/41 | — | — |

## What moved the scores

- The typed relationship route moved all 24 expected linked matters to first place. Fourteen moved into the top five. All 298 other eligible Harbour cases kept their previous rank. The standalone route replay also scored 24/24, with 24.1 ms median local API time. It follows recorded outgoing edges for a resolved matter and requires the caller to have access to each result. Production validation needs reciprocal and manually added links, multiple relevant targets, screened anchors, and ambiguous intent. [Changed rankings and ablations](ablations.json)
- The remaining 18 first-place misses include 15 of 40 Harbour paraphrases, two exact titles, and one client search. The paraphrases contain the matter title, and the first document came from the intended matter in all 40. Many prompts ask for a set of papers and the rubric accepts the first few archived files as the labeled answers. A new rank benchmark should label all eligible filings and include queries that omit the title.
- Final cleanup removed unrelated citations when the app abstained and improved the score from 3/9 to 8/9. The standalone cleanup repeated 8/9. A request for directors’ private bank accounts was treated as a partial answer and cited signatures. Eight of the nine standalone runs emitted an evidence event containing sources, matter cards, a panel, or scope data. The cleanup experiment applies at finalization. The access suite observed zero unauthorized exposures.
- The combined Aster replay gave the exact quote from the designated executed record in 181/181 cases. The strict answer scorer deducted one for adding “the” inside the name of a sanctions regime. The verbatim-value prompt also scored 180/181 and failed on a different case. It abstained on an executed-file regulator field. Keep the strict score and test structured extraction with an independently verified citation. [Ablations](ablations.json)
- The bounded judgment reader cited an exact quote at a labeled page in 11/11, versus 6/11 in the previous Ask outputs. The fresh anonymized panel graded the same previous Ask/Codex/Claude answers at 2/11, 4/11, and 5/11. It graded bounded reading alone at 7/11 and bounded reading with the deciding-body prompt at 10/11. The peer drop came largely from the fresh panel’s application of the citation-support requirement. Treat the old peer scores as the frozen targets. This small set and judge variation limit any claim of a stable lead. The reported flood query passed. The remaining APTEL failure concerned costs and the answer missed the express disposition. [Blind verdicts](public-blind-judgment.json) · [Exact quote checks](public-deterministic.json)

## New judgment holdout

I froze nine questions before running the systems against three complete U.S. Supreme Court slip opinions. The questions cover the majority’s ruling, relief the Court left open, and the disposition on appeal. Codex and Claude Code each ran fresh against the same source documents and received blind verdicts. [Loper Bright](https://www.supremecourt.gov/opinions/23pdf/22-451_7m58.pdf) · [Corner Post](https://www.supremecourt.gov/opinions/23pdf/22-1008_1b82.pdf) · [SEC v. Jarkesy](https://www.supremecourt.gov/opinions/23pdf/22-859_1924.pdf)

| System | Identified correct document | Exact quote on labeled page | Blind review passed |
| --- | ---: | ---: | ---: |
| Current Ask | 9/9 | 5/9 | 3/9 |
| Ask with bounded PDF-end reading | 9/9 | 4/9 | 3/9 |
| Ask with bounded reading and deciding-body prompt | 9/9 | 5/9 | 3/9 |
| Codex | 9/9 | 9/9 | 9/9 |
| Claude Code | 9/9 | 5/9 | 5/9 |

Ask sometimes attributed a lower court’s result or a separate opinion to the deciding court. The last two pages of each full PDF contained a labeled passage in 0/9 cases. Using two pages from the end of the labeled opinion of the Court covered 8/9. [Verdicts](holdout/public-blind-judgment.json) · [Quote checks](holdout/deterministic.json) · [Section-boundary probe](holdout/section-boundary-probe.json)

I then implemented an opinion-boundary reader and replayed these nine questions as development cases. It reached an exact quote on the labeled page in **8/9** and passed blind review in **6/9**. The same panel scored Codex at 9/9, Claude Code at 5/9, and the other three Ask paths at 3/9 each. The three misses involved misattributing syllabus text, adding an unsupported detail about who joined a concurrence, and mislabeling a quote from the Court’s opinion. The fix needs speaker and source-role checks in addition to passage selection. Fresh judgments are required to validate the improvement. [Diagnostic verdicts](holdout/opinion-tail-blind-judgment.json) · [Diagnostic quote checks](holdout/opinion-tail-deterministic.json)

## Scalability and decision

The typed lookup under the application role took 24.77 ms median without an edge index and 0.024 ms with the existing source-and-relation index on one million synthetic distractor links. At ten million links, the medians were 246.86 ms and 0.026 ms. The graph query excluded a restricted target, a denied target, a different relation, and an edge from another firm. The projection measures a selective SQL lookup with explicit authorization filters. Full API load, many large firms, and concurrent updates need separate measurement. [One-million-link plans](graph-scale.json) · [Ten-million-link plans](graph-scale-10m.json)

Advance typed relationship routing and role-aware judgment retrieval to broader validation as separate candidates. Judgment attribution, first-place ranking and abstention still have release gaps. Role verification, scoped reranking, abstention before the evidence event, and a fresh 360-case set are the next tests. The experiments ran locally with opt-in switches. [Next experiments and acceptance gates](NEXT_EXPERIMENTS.md)
