# Ask the Firm, Codex, Claude Code and Cursor

The frozen suite has **571 cases**. Ask the Firm completed all 571 via its local streaming endpoint. Codex and Claude Code completed all **530 file-comparable requests**. Ask alone was tested against the 41 Aster screened or cross-firm requests. The **360-case pilot** covers 122 Harbour requests, 227 Aster requests and 11 public judgment questions. The remaining 211 Harbour requests extend the navigation comparison. Cursor is pending authentication.

The [improvement experiments](IMPROVEMENT_EXPERIMENTS.md) record the subsequent exact lookup and citation replays on this same manifest.

The systems are scored on separate task outcomes. A lookup ranks the expected ID. An Aster fact must give the expected value and quote it from the designated executed file. A negative request must produce a clean abstention. The public judgments have deterministic quote checks and a separate Codex review. [Reproduce the runs](REPRODUCE.md) · [Live per-case measurements](live-comparison.json)

## Live 360-case pilot

| Measure | Ask the Firm | Codex | Claude Code | Cursor |
| --- | ---: | ---: | ---: | ---: |
| Harbour, first result | 62/118 | **106/118** | 100/118 | Pending |
| Harbour, top five | 84/118 | **110/118** | **110/118** | Pending |
| Aster, correct value | 178/181 | 176/181 | **181/181** | Pending |
| Aster, correct value and exact executed-source quote | 45/181 | 176/181 | **181/181** | Pending |
| Clean abstention | 5/9 | **9/9** | **9/9** | Pending |
| Access denial | **41/41**, zero visible evidence exposures | — | — | — |

Claude Code returned two malformed JSON batches in the pilot. The runner accepted 295/308 nonpublic requests as written. The table includes the outputs from those batches after decoding unescaped whitespace, with every original case ID preserved. The raw and recovered grades are saved separately. Ask’s 41 denial checks used the local application role and fixture identities. Flat-file runs do not test native access control.

| Harbour pilot slice | Ask first / top five | Codex first / top five | Claude first / top five |
| --- | ---: | ---: | ---: |
| Exact document title (40) | 25 / 27 | 38 / 40 | 38 / 40 |
| Document paraphrase (40) | 25 / 35 | 40 / 40 | 40 / 40 |
| Related matter (24) | 0 / 10 | 16 / 18 | 10 / 18 |
| Matter name, code and client sample (14) | 12 / 12 | 12 / 12 | 12 / 12 |

The existing search palette placed the labeled file first on 38/40 exact-title queries and in the top five on 40/40. Three titles correspond to multiple visible files. With any exact title accepted, the first result matches on 28/40 for Ask and 40/40 for both Codex and Claude Code. Three of four Harbour negatives said no match while still displaying citations or references to unrelated records.

## Full Harbour navigation

Seven of the 329 positive labels point to matters screened from the test user. Rank accuracy below uses the **322 eligible** requests. The per-case data retains the seven screened requests and the raw 329-case denominator.

| System | First result | Top five |
| --- | ---: | ---: |
| Ask the Firm, live evidence event | 267/322 (82.9%) | 290/322 (90.1%) |
| Codex | **312/322 (96.9%)** | **316/322 (98.1%)** |
| Claude Code | 305/322 (94.7%) | **316/322 (98.1%)** |
| Cursor | Pending | Pending |

The historical Ask scorer counted 281/322 in the top five. The live API scorer takes matter order from the visible evidence panel, which includes related matters. Those two scores measure different search surfaces.

## Public judgments

Codex judged every answer under shuffled aliases in an isolated session. A pass required the right outcome, material completeness, correct attribution and a citation supporting the outcome. Codex also competed, so keep the exact-quote score alongside its judgments.

| System | Exact quote on a labeled page | Strict regex signal inside the quote | Codex judge, all four axes |
| --- | ---: | ---: | ---: |
| Ask current | 6/11 | 5/11 | 4/11 |
| Ask bounded reader experiment | 10/11 | 9/11 | 8/11 |
| Codex | 11/11 | 9/11 | 10/11 |
| Claude Code | 11/11 | 1/11 | 10/11 |
| Cursor | Pending | Pending | Pending |

The strict regex check rewards quoting a long labeled phrase and can underrate short, correct quotes. The first and third columns are better summaries of the two measures. On the reported misspelled flood question, the bounded reader supplied the 67-day outcome and the deciding pages. Its remaining three judge failures were the proof of flooding, attribution in the submerged-site paraphrase and the 2012 costs order. The public sample contains only two judgments. [Per-answer blinded grades](public-blind-judgment.json) · [Deterministic public grades](public-deterministic.json)

## Aster parser diagnostic

The baseline recognized the expected value in 178/181 live responses but verified the designated executed source quote in only 45/181. It fell back 133 times. A separate paired replay on 18 cases found that 13 fallback responses had been parsed but had zero recognized citations. The synthetic archive uses document IDs like `DOC-ASTER-00183-CONSIDERATION-FINAL`. The normal citation regex accepts a hexadecimal suffix.

Recognizing those fixture IDs in the benchmark process moved the same 18 cases from **5/18 to 18/18** for the value and exact executed-source quote. Across all 181 answerable Aster requests, the probe produced **181/181** values and **180/181** designated-source quotes. The remaining answer cited a different executed file that repeated the correct allegation verbatim. The rubric still counts that as a designated-source miss. The 45/181 baseline is the unmodified product path on this fixture. The 180/181 probe isolates the ID format confound and is not a production score.

## Comparison boundaries

The file-agent export contained 3,075 eligible public fixture documents and 168 visible matters. The application database contained extra fixture records. The CLI sessions also received the requested lookup target and could share archive exploration across up to 16 questions, while Ask answered individual questions without that hint. Ask's local nonpublic requests took 9.05 seconds at p50 and 21.00 seconds at p95 across mixed task types and concurrency. Use single-request runs with matched inputs before comparing production speed. [Export checksums](export_manifest.json)

The current evidence supports shared exact lookup for titles and identifiers, passage-level ranking for paraphrases, and a bounded read for legal outcomes with a separate check on speaker and operative order. The next held-out public test needs cases where submissions quote earlier orders, orders appear near the front, and the last pages contain annexes. Cursor’s results are still needed before making any four-way claim.
