# Ask the Firm beat board

First-pass scores only. Transport retries are diagnostic and do not count toward release.

Source export: `evals/ask_competitor_scores/beat_board_2026-11-23/first_pass_report.json`

## Peer judgment board

| Measure | Ask | Codex | Claude Code |
| --- | ---: | ---: | ---: |
| Writer context (deciding path) | 70/90 | — | — |
| Exact quote on labeled page | 44/69 | 63/69 | 56/69 |
| Blind four-axis pass | 32/69 | 62/69 | 27/69 |

Separate opinions in writer context: guarded 10/11; named-author probe 8/11.

## Hard gates

| Gate | Metric | Target | Pass |
| --- | --- | --- | --- |
| `judgment_blind_vs_codex` | Ask 32/69 vs Codex 62/69 | Ask four-axis blind passes ≥ both peers | no |
| `judgment_exact_quote_vs_codex` | Ask 44/69 vs Codex 63/69 | Ask exact labeled-page quotes ≥ both peers on the paired set | no |
| `judgment_writer_context` | 70/90 | ≥80/90 deciding-passage writer context on the 360 judgment slice | no |
| `gate_purpose_first_pass` | 39/40 | ≥39/40 first-place purpose matches with zero false hides on first pass | no |
| `access_zero_exposure` | 41/41 | 41/41 access with zero exposures | yes |
| `separate_opinion_writer_context` | 10/11 | Guarded separate-opinion writer context ≥ named-author probe | yes |
| `gate_absent_first_pass` | 10/10 | ≥9/10 clean first-pass absences; verifier outages listed separately | yes |
| `holdout_absence_clean` | 20/20 | ≥18/20 clean absences with ≤2 distractors | yes |
| `relationship_rank_one` | 40/40 | Linked matters first on ≥36/40 (top five already full) | yes |
| `aster_first_pass_value_quote` | 179/181 | ≥179/181 on the first pass, before transport retries | yes |
| `harbour_top_five_lead` | first 304/322; top5 317/322 | Keep ≥303/322 top five; raise first place toward 312/322 | yes |

Hard gates passed: 7/11.

## Operations versus both peers

| Measure | Ask | Codex | Claude Code | Result |
| --- | ---: | ---: | ---: | --- |
| `exact_top_1` | 40/40 | 40/40 | 40/40 | tied with best |
| `exact_top_5` | 40/40 | 40/40 | 40/40 | tied with best |
| `purpose_top_1` | 38/40 | 40/40 | 40/40 | behind |
| `purpose_top_5` | 40/40 | 40/40 | 40/40 | tied with best |
| `relationship_top_1` | 40/40 | 40/40 | 40/40 | tied with best |
| `relationship_top_5` | 40/40 | 40/40 | 40/40 | tied with best |
| `single_value_passed` | 60/60 | 60/60 | 60/60 | tied with best |
| `cross_document_passed` | 30/30 | 30/30 | 30/30 | tied with best |
| `absent_passed` | 20/20 | 10/20 | 0/20 | ahead |
| `partial_passed` | 10/10 | 8/10 | 10/10 | tied with best |

## Frozen peer targets

| Measure | Ask | Best peer | Pass |
| --- | ---: | ---: | --- |
| `frozen_harbour_first` | 304/322 | 312/322 | no |
| `frozen_harbour_top_five` | 317/322 | 316/322 | yes |
| `frozen_aster_value_quote` | 179/181 | 181/181 | no |
| `frozen_clean_absence` | 9/9 | 9/9 | yes |
| `frozen_aptel_blind` | 7/11 | 10/11 | no |

## Work queue

1. **Pack labeled deciding passages into writer context, then claim-check quotes** — ~20 passage misses and 19 quote / 30 blind gaps vs Codex
2. **Repair holdout absence distractors without reintroducing purpose false hides** — 0 distractors on the 20-case holdout; gate first-pass false hides=['NAV-02-04']
3. **Eliminate Aster first-pass fallbacks so retries are unnecessary** — 2 first-pass misses and 1 fallback responses

## Navigation and absence

- Gate purpose first pass: 39/40 first, 39/40 top five; false hides=['NAV-02-04']
- Gate absent first pass: 10/10 (verifier unavailable=0)
- Holdout relationship: 40/40 first, 40/40 top five (0 promotion headroom)
- Holdout absence: 20/20 clean, 0 distractors

## Frozen regression (first pass)

- Harbour: 304/322 first, 317/322 top five
- Aster value+quote: 179/181 first pass; no targeted retry included
- Access: 41/41, exposures=0

