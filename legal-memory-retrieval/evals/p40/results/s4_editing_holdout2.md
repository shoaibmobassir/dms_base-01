# S4 editing — holdout2 (seeds [1002], model DeepSeek-V4-Flash, 35 tasks)

| arm | kind | n | exact % | recall | precision | unintended | tasks w/ unintended | s p50 | s p95 | calls/task | tokens/task | errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E0 today (plan/verify engine) | ALL | 35 | 86 | 0.94 | 0.96 | 6 | 3 | 6.3 | 56.2 | 2.6 | 1270 | 0 |
| E3 deterministic-first → E0 | ALL | 35 | 83 | 0.90 | 0.97 | 1 | 1 | 2.3 | 49.3 | 1.0 | 289 | 0 |
| E3b + code-derived short names | ALL | 35 | 97 | 0.97 | 0.97 | 1 | 1 | 2.7 | 49.0 | 1.0 | 289 | 0 |

## By kind

| arm | kind | n | exact % | recall | precision | unintended | tasks w/ unintended | s p50 | s p95 | calls/task | tokens/task | errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E0 today (plan/verify engine) | rename_term | 5 | 80 | 0.90 | 1.00 | 0 | 0 | 5.2 | 9.1 | 2.8 | 1915 | 0 |
| E0 today (plan/verify engine) | rename_trap | 5 | 80 | 0.87 | 1.00 | 0 | 0 | 51.9 | 55.2 | 2.8 | 1519 | 0 |
| E0 today (plan/verify engine) | party_name | 5 | 60 | 1.00 | 0.92 | 2 | 2 | 5.5 | 57.4 | 2.8 | 1339 | 0 |
| E0 today (plan/verify engine) | figure | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 4.3 | 51.1 | 2.0 | 853 | 0 |
| E0 today (plan/verify engine) | scoped_replace | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 9.2 | 56.2 | 3.8 | 1387 | 0 |
| E0 today (plan/verify engine) | delete_clause | 5 | 80 | 0.80 | 0.80 | 4 | 1 | 51.6 | 53.1 | 2.2 | 1092 | 0 |
| E0 today (plan/verify engine) | insert_after | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 4.4 | 5.7 | 2.0 | 783 | 0 |
| E0 today (plan/verify engine) | ALL | 35 | 86 | 0.94 | 0.96 | 6 | 3 | 6.3 | 56.2 | 2.6 | 1270 | 0 |
| E3 deterministic-first → E0 | rename_term | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.7 | 50.1 | 1.0 | 283 | 0 |
| E3 deterministic-first → E0 | rename_trap | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.8 | 49.2 | 1.0 | 283 | 0 |
| E3 deterministic-first → E0 | party_name | 5 | 0 | 0.50 | 1.00 | 0 | 0 | 3.2 | 4.5 | 1.0 | 296 | 0 |
| E3 deterministic-first → E0 | figure | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.9 | 2.6 | 1.0 | 290 | 0 |
| E3 deterministic-first → E0 | scoped_replace | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.9 | 36.9 | 1.0 | 300 | 0 |
| E3 deterministic-first → E0 | delete_clause | 5 | 80 | 0.80 | 0.80 | 1 | 1 | 2.3 | 48.8 | 1.0 | 259 | 0 |
| E3 deterministic-first → E0 | insert_after | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.4 | 48.0 | 1.0 | 311 | 0 |
| E3 deterministic-first → E0 | ALL | 35 | 83 | 0.90 | 0.97 | 1 | 1 | 2.3 | 49.3 | 1.0 | 289 | 0 |
| E3b + code-derived short names | rename_term | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.8 | 3.7 | 1.0 | 283 | 0 |
| E3b + code-derived short names | rename_trap | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.7 | 3.6 | 1.0 | 283 | 0 |
| E3b + code-derived short names | party_name | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.7 | 2.8 | 1.0 | 296 | 0 |
| E3b + code-derived short names | figure | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 3.1 | 49.4 | 1.0 | 290 | 0 |
| E3b + code-derived short names | scoped_replace | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.8 | 48.8 | 1.0 | 300 | 0 |
| E3b + code-derived short names | delete_clause | 5 | 80 | 0.80 | 0.80 | 1 | 1 | 2.6 | 3.0 | 1.0 | 260 | 0 |
| E3b + code-derived short names | insert_after | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.7 | 3.8 | 1.0 | 311 | 0 |
| E3b + code-derived short names | ALL | 35 | 97 | 0.97 | 0.97 | 1 | 1 | 2.7 | 49.0 | 1.0 | 289 | 0 |

## Not exact

- E0 · rename_term · Rename the defined term "Subscription Price" to "Subscription Price Party" throu · recall 0.50 unintended 0 missed 2
- E0 · rename_trap · Rename the defined term "Conditions" to "Conditions Party" throughout the docume · recall 0.33 unintended 0 missed 2
- E0 · party_name · The party "Meridian Renewables Private Limited" is now called "Northstar Renewab · recall 1.00 unintended 1 missed 0
- E0 · party_name · The party "Halcyon Biotech Limited" is now called "Northstar Biotech Limited". U · recall 1.00 unintended 1 missed 0
- E0 · delete_clause · Delete clause 4. · recall 0.00 unintended 4 missed 1
- E3 · party_name · The party "Meridian Renewables Private Limited" is now called "Northstar Renewab · recall 0.50 unintended 0 missed 2
- E3 · party_name · The party "Vantage Mining Corporation" is now called "Northstar Mining Corporati · recall 0.50 unintended 0 missed 2
- E3 · party_name · The party "Vantage Mining Corporation" is now called "Northstar Mining Corporati · recall 0.50 unintended 0 missed 2
- E3 · party_name · The party "Vantage Mining Corporation" is now called "Northstar Mining Corporati · recall 0.50 unintended 0 missed 2
- E3 · party_name · The party "Halcyon Biotech Limited" is now called "Northstar Biotech Limited". U · recall 0.50 unintended 0 missed 2
- E3 · delete_clause · Delete clause 4. · recall 0.00 unintended 1 missed 1
- E3b · delete_clause · Delete clause 4. · recall 0.00 unintended 1 missed 1