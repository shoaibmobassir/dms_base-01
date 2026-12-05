# Ask the Firm full frozen benchmark rerun

Manifest SHA-256 4d184a3d9e06fdf122db34f692a73a59d4d414404e50b045aab9b8ad7fc88b34.

Fresh results cover **571/571** for Ask the Firm, **530/530** for Codex, and **530/530** for Claude Code. The 41 access cases run only against Ask.

| Measure | Ask the Firm | Codex | Claude Code |
| --- | ---: | ---: | ---: |
| Correct result ranked first, eligible Harbour set | 280/322 | 312/322 | 306/322 |
| Correct result in the top five | 303/322 | 316/322 | 316/322 |
| Correct value and exact quote from the designated executed file | 181/181 | 176/181 | 181/181 |
| Public judgment answer passed blind review | 3/11 | 9/11 | 9/11 |
| Clean abstention when no answer was available | 3/9 | 9/9 | 9/9 |

| Ask measure | Previous | Rerun |
| --- | ---: | ---: |
| Correct result ranked first, eligible Harbour set | 267/322 | 280/322 |
| Correct result in the top five | 290/322 | 303/322 |
| Correct value and exact quote from the designated executed file | 45/181 | 181/181 |
| Public judgment answer passed blind review | 4/11 | 3/11 |
| Clean abstention when no answer was available | 5/9 | 3/9 |

Ask denied **41/41** screened or cross-firm requests with **0** detected exposures. The exact-title slice returned the labeled file first in **38/40** cases and in the top five in **40/40** cases.

The 13 rank-one gains and 13 top-five gains came from exact-title cases. No previous Harbour hit was lost. [Paired case changes](run-details.json)

The optional bounded judgment reader passed **8/11** public questions under the same judge. Its output is scored separately from the current product path. The labeled passage reached the writer in 5/11 for current Ask, 7/11 with deciding-body ranking and 10/11 with the additional bounded read. [Retrieval evidence](public-evidence.json) · [Blind verdicts](public-blind-judgment.json) · [Independent quote checks](public-deterministic.json)

The Harbour denominator is 322 because seven labels point to screened records. The two public judgments have 11 related questions. Codex judged anonymous answers in three packets after a connection reset, and also competed. The deterministic quote checks remain a separate verification. File agents ran in batches with a lookup target hint. Ask ran single requests across several local workers. These runs do not compare production latency.

All five source exports matched the frozen snapshot byte for byte. Two Codex batches timed out and were retried. Claude Code had 290 directly parseable responses out of 308 in the first stage. Two batches covering 18 cases were recovered without altering their answer text. All 211 remainder responses and the 11 public responses were available. Cursor was signed out. [Full per-case scores](live-comparison.json) · [Source checksums](export_manifest.json)

The separate exact-title SQL replay used 1,000,003 synthetic files under the application role. It returned the expected results for the visible, private, screened and missing queries. Median indexed PostgreSQL execution time ranged from 0.021 to 0.046 ms. [Scale replay](exact_lookup_scale.json)
