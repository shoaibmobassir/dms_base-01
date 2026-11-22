# S1 version identification — dev (seeds [1, 2, 3])

| arm | cases | doc % | version % | relation % | all-correct % | right with no question % | lawyer asked | false matches | ms p50 | ms p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| V0 props+sha (today) | 60 | 50.0 | 50.0 | 50.0 | 50.0 | 50.0 | 0 | 0 | 0.069 | 1.207 |
| V1 +text hash | 60 | 80.0 | 80.0 | 80.0 | 80.0 | 80.0 | 0 | 0 | 0.784 | 1.201 |
| V2 file name | 60 | 73.3 | 63.3 | 46.7 | 41.7 | 41.7 | 0 | 7 | 3.834 | 5.531 |
| V3 shingles@0.5 | 60 | 81.7 | 81.7 | 81.7 | 81.7 | 81.7 | 0 | 11 | 0.895 | 1.329 |
| V3w idf-shingles@0.7 | 60 | 88.3 | 88.3 | 88.3 | 88.3 | 88.3 | 0 | 2 | 3.915 | 5.695 |
| V4 cascade@0.7 | 60 | 91.7 | 91.7 | 91.7 | 91.7 | 91.7 | 0 | 2 | 1.133 | 5.588 |
| V5 revision-aware + own text@0.6 | 60 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0 | 0 | 1.252 | 26.763 |
| V6 banded (auto / suggest / new) | 60 | 96.7 | 96.7 | 96.7 | 100.0 | 93.3 | 4 | 0 | 1.403 | 60.496 |

## All-correct by query kind

| arm | exact | resaved | stamped_edit | emailed_edit | counterparty_tracked | older_draft | pdf_text | renamed_resaved | sibling | unrelated |
|---|---|---|---|---|---|---|---|---|---|---|
| V0 props+sha (today) | 6/6 | 0/6 | 6/6 | 0/6 | 0/6 | 6/6 | 0/6 | 0/6 | 6/6 | 6/6 |
| V1 +text hash | 6/6 | 6/6 | 6/6 | 0/6 | 0/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| V2 file name | 6/6 | 4/6 | 0/6 | 0/6 | 0/6 | 0/6 | 5/6 | 0/6 | 4/6 | 6/6 |
| V3 shingles@0.5 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 1/6 | 0/6 |
| V3w idf-shingles@0.7 | 6/6 | 6/6 | 4/6 | 5/6 | 4/6 | 6/6 | 6/6 | 6/6 | 4/6 | 6/6 |
| V4 cascade@0.7 | 6/6 | 6/6 | 6/6 | 5/6 | 4/6 | 6/6 | 6/6 | 6/6 | 4/6 | 6/6 |
| V5 revision-aware + own text@0.6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| V6 banded (auto / suggest / new) | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |

Weighted similarity of best library match: {'true': [0.514, 1.0], 'sibling': [0.151, 0.841], 'unrelated': [0.44, 0.464]}