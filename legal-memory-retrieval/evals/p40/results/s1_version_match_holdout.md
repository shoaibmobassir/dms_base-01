# S1 version identification — holdout (seeds [1001, 1002])

| arm | cases | doc % | version % | relation % | all-correct % | right with no question % | lawyer asked | false matches | ms p50 | ms p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| V0 props+sha (today) | 60 | 50.0 | 50.0 | 50.0 | 50.0 | 50.0 | 0 | 0 | 0.062 | 1.305 |
| V1 +text hash | 60 | 80.0 | 80.0 | 80.0 | 80.0 | 80.0 | 0 | 0 | 0.843 | 2.097 |
| V2 file name | 60 | 80.0 | 70.0 | 46.7 | 45.0 | 45.0 | 0 | 3 | 3.997 | 6.458 |
| V3 shingles@0.5 | 60 | 80.0 | 80.0 | 80.0 | 80.0 | 80.0 | 0 | 11 | 0.869 | 1.337 |
| V3w idf-shingles@0.7 | 60 | 88.3 | 88.3 | 88.3 | 88.3 | 88.3 | 0 | 2 | 3.955 | 6.155 |
| V4 cascade@0.7 | 60 | 90.0 | 90.0 | 90.0 | 90.0 | 90.0 | 0 | 2 | 1.195 | 5.951 |
| V5 revision-aware + own text@0.6 | 60 | 96.7 | 96.7 | 96.7 | 96.7 | 96.7 | 0 | 2 | 1.255 | 21.91 |
| V6 banded (auto / suggest / new) | 60 | 93.3 | 93.3 | 93.3 | 100.0 | 91.7 | 5 | 0 | 1.37 | 46.145 |

## All-correct by query kind

| arm | exact | resaved | stamped_edit | emailed_edit | counterparty_tracked | older_draft | pdf_text | renamed_resaved | sibling | unrelated |
|---|---|---|---|---|---|---|---|---|---|---|
| V0 props+sha (today) | 6/6 | 0/6 | 6/6 | 0/6 | 0/6 | 6/6 | 0/6 | 0/6 | 6/6 | 6/6 |
| V1 +text hash | 6/6 | 6/6 | 6/6 | 0/6 | 0/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| V2 file name | 6/6 | 5/6 | 0/6 | 0/6 | 0/6 | 0/6 | 6/6 | 0/6 | 4/6 | 6/6 |
| V3 shingles@0.5 | 6/6 | 6/6 | 6/6 | 6/6 | 5/6 | 6/6 | 6/6 | 6/6 | 1/6 | 0/6 |
| V3w idf-shingles@0.7 | 6/6 | 6/6 | 5/6 | 5/6 | 3/6 | 6/6 | 6/6 | 6/6 | 4/6 | 6/6 |
| V4 cascade@0.7 | 6/6 | 6/6 | 6/6 | 5/6 | 3/6 | 6/6 | 6/6 | 6/6 | 4/6 | 6/6 |
| V5 revision-aware + own text@0.6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 4/6 | 6/6 |
| V6 banded (auto / suggest / new) | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |

Weighted similarity of best library match: {'true': [0.44, 1.0], 'sibling': [0.174, 0.843], 'unrelated': [0.39, 0.516]}