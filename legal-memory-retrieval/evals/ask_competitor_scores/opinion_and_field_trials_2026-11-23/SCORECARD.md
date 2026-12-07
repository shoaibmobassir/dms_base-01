# Ask the Firm opinion and executed-field experiments

These local runs reused the frozen 90 judgment questions, the full 227-request Aster suite, and the 60 purpose and absence cases from the synthetic holdout. Both pilot flags were enabled for the scored API requests. The first quote-backed run failed because the provider required an explicit JSON instruction. The corrected setup used a fresh first-pass output directory.

## Executed fields

| Aster first pass | Executed value and exact quote | Fallbacks | Access |
| --- | ---: | ---: | ---: |
| Previous candidate | 179/181 | 1 | 41/41 |
| Single-field table lookup | 180/181 | 1 | 41/41 |
| Explicit executed-version wording | 181/181 | 0 | 41/41 |
| Verified matter-name wording | 181/181 | 0 | 41/41 |

All 181 values in the final run came from the exact cited table row. The other 46 requests included five clean abstentions and 41 access checks with zero detected exposure. The route requires one authorized matter, a current executed or signed source, and one unambiguous matching field. A matter name in the question must match the resolved scope. Requests for a court’s holding follow the judgment path. The route runs under the navigation pilot flag.

## Passage selection

| Writer-context trial | Labeled passage out of 90 |
| --- | ---: |
| Current guarded shortlist | 70 |
| One passage per page before filling remaining slots | 66 |
| Rank around topical sentences inside each chunk | 69 |
| Topical windows with page diversity | 61 |
| Distinct lexical term coverage in the shortlist | 66 |
| Operative-order priority | 70 |
| Allow the leading judgment to fill the existing writer slots | 74 |

Removing the per-document cap recovered four passages with no lost matches on this set. Separate-opinion coverage stayed at 10/11. The next retrieval test needs questions that genuinely require two judgments or competing opinions. The current writer-context gate is 80/90.

On the 20 measured retrieval misses, the quote-backed writer returned one exact quote on a labeled page. A diagnostic supplied one authorized indexed passage containing the label and repeated the same answer path. It returned 15 exact quotes on a labeled page and reproduced the labeled wording on 13 of those cases. The blind panel improved from 5/20 to 14/20. The diagnostic used the labels to choose the passage, so it carries no release credit.

## Judgment answers

The table uses the 69 cases with replies from both peers. Codex reviewed all candidates under the same blinded four-axis rubric. The 21 missing Claude Code replies kept the remaining cases out of the three-way comparison.

| Answer path | Exact quote on a labeled page | All four blind checks | Correct attribution |
| --- | ---: | ---: | ---: |
| Current Ask | 44/69 | 30/69 | 57/69 |
| Quote-backed claims | 44/69 | 40/69 | 53/69 |
| Case-title and opinion checks | 42/69 | 40/69 | 53/69 |
| Codex | 63/69 | 57/69 | 69/69 |
| Claude Code | 56/69 | 17/69 | 68/69 |

On all 90 cases the quote-backed writer returned 59 exact labeled-page quotes and the current writer returned 53. Neither experimental verifier recovered the attribution loss. The judgment writer changes remain evaluation variants. The next trial should combine better paragraph selection with speaker attribution checks on unseen judgments and separate the deciding court from any lower court or precedent quoted in the same paragraph.

## Purpose ranking

Letting the verifier order its approved files scored 36/40 first and 39/40 top five. The retained candidate scored 38/40 first and 40/40 top five. The trial still cleared all 20 absence controls. The frozen Harbour baseline misses first place on 15 matter paraphrases, two duplicate-title requests, and one client-name request. Use separate intent labels for duplicate titles and matter-level versus file-level requests before comparing a new ordering.

[Case-level results](results.json) · [Reproduction and next experiments](../REPRODUCE.md)
