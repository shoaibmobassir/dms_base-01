# S1 version identification — p42_port_check (seeds [2001, 2002, 2003])

| arm | cases | doc % | version % | relation % | all-correct % | right with no question % | lawyer asked | false matches | ms p50 | ms p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| V0 props+sha (today) | 60 | 50.0 | 50.0 | 50.0 | 50.0 | 50.0 | 0 | 0 | 0.062 | 1.155 |
| V1 +text hash | 60 | 81.7 | 81.7 | 80.0 | 80.0 | 80.0 | 0 | 0 | 0.776 | 1.239 |
| V2 file name | 60 | 68.3 | 60.0 | 46.7 | 43.3 | 43.3 | 0 | 10 | 4.019 | 5.403 |
| V3 shingles@0.5 | 60 | 80.0 | 80.0 | 78.3 | 78.3 | 78.3 | 0 | 12 | 0.662 | 1.231 |
| V3w idf-shingles@0.5 | 60 | 91.7 | 91.7 | 90.0 | 90.0 | 90.0 | 0 | 5 | 3.269 | 5.52 |
| V4 cascade@0.5 | 60 | 91.7 | 91.7 | 90.0 | 90.0 | 90.0 | 0 | 5 | 1.151 | 8.607 |
| V5 revision-aware + own text@0.4 | 60 | 95.0 | 95.0 | 95.0 | 95.0 | 95.0 | 0 | 3 | 1.096 | 24.725 |
| V6 banded (auto / suggest / new) | 60 | 95.0 | 95.0 | 95.0 | 100.0 | 93.3 | 4 | 0 | 1.258 | 49.908 |
| PROD version_match (V6 ported) | 60 | 95.0 | 95.0 | 95.0 | 100.0 | 91.7 | 5 | 0 | 14.483 | 34.037 |

## All-correct by query kind

| arm | exact | resaved | stamped_edit | emailed_edit | counterparty_tracked | older_draft | pdf_text | renamed_resaved | sibling | unrelated |
|---|---|---|---|---|---|---|---|---|---|---|
| V0 props+sha (today) | 6/6 | 0/6 | 6/6 | 0/6 | 0/6 | 6/6 | 0/6 | 0/6 | 6/6 | 6/6 |
| V1 +text hash | 6/6 | 6/6 | 6/6 | 0/6 | 0/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| V2 file name | 6/6 | 6/6 | 0/6 | 0/6 | 0/6 | 0/6 | 4/6 | 0/6 | 4/6 | 6/6 |
| V3 shingles@0.5 | 6/6 | 6/6 | 6/6 | 6/6 | 5/6 | 6/6 | 6/6 | 6/6 | 0/6 | 0/6 |
| V3w idf-shingles@0.5 | 6/6 | 6/6 | 6/6 | 6/6 | 5/6 | 6/6 | 6/6 | 6/6 | 3/6 | 4/6 |
| V4 cascade@0.5 | 6/6 | 6/6 | 6/6 | 6/6 | 5/6 | 6/6 | 6/6 | 6/6 | 3/6 | 4/6 |
| V5 revision-aware + own text@0.4 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 4/6 | 5/6 |
| V6 banded (auto / suggest / new) | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| PROD version_match (V6 ported) | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |

Weighted similarity of best library match: {'true': [0.581, 1.0], 'sibling': [0.41, 0.765], 'unrelated': [0.435, 0.647]}