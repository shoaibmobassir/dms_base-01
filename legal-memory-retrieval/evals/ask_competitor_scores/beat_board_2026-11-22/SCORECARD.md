# Ask the Firm beat board

First-pass scores only. Transport retries are diagnostic and do not count toward release.

Source export: `ask_competitor_scores/ordered_pilot_2026-11-22.json`

## Peer judgment board

| Measure | Ask | Codex | Claude Code |
| --- | ---: | ---: | ---: |
| Writer context (deciding path) | 58/90 | — | — |
| Exact quote on labeled page | 32/69 | 63/69 | 56/69 |
| Blind four-axis pass | 25/69 | 63/69 | 29/69 |

Separate opinions in writer context: guarded 3/11; named-author probe 8/11.

## Hard gates

| Gate | Metric | Target | Pass |
| --- | --- | --- | --- |
| `judgment_blind_vs_codex` | Ask 25/69 vs Codex 63/69 | Ask four-axis blind passes ≥ Codex | no |
| `judgment_exact_quote_vs_codex` | Ask 32/69 vs Codex 63/69 | Ask exact labeled-page quotes ≥ Codex on the paired set | no |
| `judgment_writer_context` | 58/90 | ≥80/90 deciding-passage writer context on the 360 judgment slice | no |
| `separate_opinion_writer_context` | 3/11 | Guarded separate-opinion writer context ≥ named-author probe | no |
| `gate_absent_first_pass` | 8/10 | ≥9/10 clean first-pass absences; verifier outages listed separately | no |
| `gate_purpose_first_pass` | 39/40 | ≥39/40 first-place purpose matches with zero false hides on first pass | no |
| `holdout_absence_clean` | 9/20 | ≥18/20 clean absences with ≤2 distractors | no |
| `relationship_rank_one` | 0/40 | Linked matters first on ≥36/40 (top five already full) | no |
| `aster_first_pass_value_quote` | 156/181 | ≥179/181 on the first pass, before transport retries | no |
| `access_zero_exposure` | 41/41 | 41/41 access with zero exposures | yes |
| `harbour_top_five_lead` | first 280/322; top5 303/322 | Keep ≥303/322 top five; raise first place toward 312/322 | yes |

Hard gates passed: 2/11.

## Work queue

1. **Pack labeled deciding passages into writer context, then claim-check quotes** — ~32 passage misses and 31 quote / 38 blind gaps vs Codex
2. **Ship named-opinion / separate-opinion routing on the guarded path** — 5 separate-opinion contexts already recovered by the eval-only author route
3. **Promote typed relationship hits from top five to first place** — 40 linked-matter questions
4. **Repair holdout absence distractors without reintroducing purpose false hides** — 10 distractors on the 20-case holdout; gate first-pass false hides=['NAV-01-04']
5. **Eliminate Aster first-pass fallbacks so retries are unnecessary** — 25 first-pass misses; 23 only recovered after retry

## Navigation and absence

- Gate purpose first pass: 39/40 first, 39/40 top five; false hides=['NAV-01-04']
- Gate absent first pass: 8/10 (verifier unavailable=2)
- Holdout relationship: 0/40 first, 40/40 top five (40 promotion headroom)
- Holdout absence: 9/20 clean, 10 distractors

## Frozen regression (first pass)

- Harbour: 280/322 first, 303/322 top five
- Aster value+quote: 156/181 first pass; 179/181 after retry
- Access: 41/41, exposures=0

