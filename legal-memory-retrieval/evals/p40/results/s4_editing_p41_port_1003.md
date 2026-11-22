# S4 editing — p41_port_1003 (seeds [1003], model DeepSeek-V4-Flash, 35 tasks)

| arm | kind | n | exact % | recall | precision | unintended | tasks w/ unintended | s p50 | s p95 | calls/task | tokens/task | errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| PROD product plan_edits (E3b ported) | ALL | 35 | 97 | 1.00 | 0.99 | 1 | 1 | 1.9 | 2.4 | 1.0 | 0 | 0 |
| E0 today (plan/verify engine) | ALL | 35 | 83 | 0.99 | 0.95 | 6 | 6 | 5.1 | 50.9 | 2.6 | 1208 | 0 |
| E3b + code-derived short names | ALL | 35 | 97 | 0.97 | 0.97 | 0 | 0 | 2.2 | 45.5 | 1.0 | 289 | 0 |

## By kind

| arm | kind | n | exact % | recall | precision | unintended | tasks w/ unintended | s p50 | s p95 | calls/task | tokens/task | errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| PROD product plan_edits (E3b ported) | rename_term | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.3 | 2.3 | 1.0 | 0 | 0 |
| PROD product plan_edits (E3b ported) | rename_trap | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.9 | 2.4 | 1.0 | 0 | 0 |
| PROD product plan_edits (E3b ported) | party_name | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.9 | 2.2 | 1.0 | 0 | 0 |
| PROD product plan_edits (E3b ported) | figure | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.9 | 2.3 | 1.0 | 0 | 0 |
| PROD product plan_edits (E3b ported) | scoped_replace | 5 | 80 | 1.00 | 0.90 | 1 | 1 | 2.2 | 13.6 | 1.0 | 0 | 0 |
| PROD product plan_edits (E3b ported) | delete_clause | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.8 | 2.2 | 1.0 | 0 | 0 |
| PROD product plan_edits (E3b ported) | insert_after | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.9 | 2.0 | 1.0 | 0 | 0 |
| PROD product plan_edits (E3b ported) | ALL | 35 | 97 | 1.00 | 0.99 | 1 | 1 | 1.9 | 2.4 | 1.0 | 0 | 0 |
| E0 today (plan/verify engine) | rename_term | 5 | 80 | 1.00 | 0.97 | 1 | 1 | 3.8 | 7.7 | 2.4 | 1274 | 0 |
| E0 today (plan/verify engine) | rename_trap | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 4.0 | 8.0 | 2.6 | 1630 | 0 |
| E0 today (plan/verify engine) | party_name | 5 | 20 | 0.90 | 0.78 | 4 | 4 | 7.3 | 50.9 | 3.6 | 1580 | 0 |
| E0 today (plan/verify engine) | figure | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 47.6 | 49.4 | 2.0 | 869 | 0 |
| E0 today (plan/verify engine) | scoped_replace | 5 | 80 | 1.00 | 0.90 | 1 | 1 | 7.3 | 52.8 | 3.4 | 1427 | 0 |
| E0 today (plan/verify engine) | delete_clause | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 4.2 | 5.2 | 2.0 | 794 | 0 |
| E0 today (plan/verify engine) | insert_after | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 4.1 | 5.3 | 2.0 | 881 | 0 |
| E0 today (plan/verify engine) | ALL | 35 | 83 | 0.99 | 0.95 | 6 | 6 | 5.1 | 50.9 | 2.6 | 1208 | 0 |
| E3b + code-derived short names | rename_term | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.6 | 2.2 | 1.0 | 287 | 0 |
| E3b + code-derived short names | rename_trap | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 45.1 | 47.9 | 1.0 | 282 | 0 |
| E3b + code-derived short names | party_name | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 43.1 | 43.9 | 1.0 | 297 | 0 |
| E3b + code-derived short names | figure | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.4 | 4.2 | 1.0 | 290 | 0 |
| E3b + code-derived short names | scoped_replace | 5 | 80 | 0.80 | 0.80 | 0 | 0 | 2.7 | 2.8 | 1.0 | 300 | 0 |
| E3b + code-derived short names | delete_clause | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.6 | 2.7 | 1.0 | 259 | 0 |
| E3b + code-derived short names | insert_after | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.5 | 2.8 | 1.0 | 310 | 0 |
| E3b + code-derived short names | ALL | 35 | 97 | 0.97 | 0.97 | 0 | 0 | 2.2 | 45.5 | 1.0 | 289 | 0 |

## Not exact

- PROD · scoped_replace · In clause 4 only, replace "business" with "business and agreed". Do not change i · recall 1.00 unintended 1 missed 0
- E0 · rename_term · Rename the defined term "Orchid Hospitality" to "Orchid Hospitality Party" throu · recall 1.00 unintended 1 missed 0
- E0 · party_name · The party "Meridian Renewables Private Limited" is now called "Northstar Renewab · recall 1.00 unintended 1 missed 0
- E0 · party_name · The party "Meridian Renewables Private Limited" is now called "Northstar Renewab · recall 1.00 unintended 1 missed 0
- E0 · party_name · The party "Kestrel Logistics Inc." is now called "Northstar Logistics Inc.". Upd · recall 1.00 unintended 1 missed 0
- E0 · party_name · The party "Hospitality Group plc" is now called "Northstar Group plc". Update it · recall 0.50 unintended 1 missed 1
- E0 · scoped_replace · In clause 4 only, replace "business" with "business and agreed". Do not change i · recall 1.00 unintended 1 missed 0
- E3b · scoped_replace · In clause 4 only, replace "business" with "business and agreed". Do not change i · recall 0.00 unintended 0 missed 1