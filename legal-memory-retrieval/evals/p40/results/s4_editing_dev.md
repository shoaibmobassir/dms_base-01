# S4 editing — dev (seeds [1], model DeepSeek-V4-Flash, 35 tasks)

| arm | kind | n | exact % | recall | precision | unintended | tasks w/ unintended | s p50 | s p95 | calls/task | tokens/task | errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E0 today (plan/verify engine) | ALL | 35 | 86 | 1.00 | 0.92 | 13 | 5 | 8.0 | 53.0 | 2.5 | 1216 | 0 |
| E1 one call, whole document | ALL | 35 | 57 | 0.87 | 0.76 | 24 | 14 | 2.8 | 50.5 | 1.0 | 964 | 0 |
| E3 deterministic-first → E0 | ALL | 35 | 100 | 1.00 | 1.00 | 0 | 0 | 2.1 | 46.2 | 1.0 | 252 | 0 |

## By kind

| arm | kind | n | exact % | recall | precision | unintended | tasks w/ unintended | s p50 | s p95 | calls/task | tokens/task | errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E0 today (plan/verify engine) | rename_term | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 4.7 | 9.9 | 2.8 | 1413 | 0 |
| E0 today (plan/verify engine) | rename_trap | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 6.3 | 53.0 | 2.2 | 1468 | 0 |
| E0 today (plan/verify engine) | party_name | 5 | 0 | 1.00 | 0.44 | 13 | 5 | 9.1 | 58.8 | 3.2 | 1470 | 0 |
| E0 today (plan/verify engine) | figure | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 50.9 | 52.2 | 2.0 | 898 | 0 |
| E0 today (plan/verify engine) | scoped_replace | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 8.1 | 51.8 | 3.4 | 1384 | 0 |
| E0 today (plan/verify engine) | delete_clause | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 50.8 | 51.5 | 2.0 | 840 | 0 |
| E0 today (plan/verify engine) | insert_after | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 4.7 | 5.5 | 2.0 | 1039 | 0 |
| E0 today (plan/verify engine) | ALL | 35 | 86 | 1.00 | 0.92 | 13 | 5 | 8.0 | 53.0 | 2.5 | 1216 | 0 |
| E1 one call, whole document | rename_term | 5 | 60 | 1.00 | 0.93 | 2 | 2 | 3.0 | 4.4 | 1.0 | 1039 | 0 |
| E1 one call, whole document | rename_trap | 5 | 40 | 0.89 | 0.92 | 2 | 2 | 49.3 | 50.7 | 1.0 | 1137 | 0 |
| E1 one call, whole document | party_name | 5 | 0 | 1.00 | 0.40 | 15 | 5 | 2.7 | 4.0 | 1.0 | 933 | 0 |
| E1 one call, whole document | figure | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.9 | 3.8 | 1.0 | 793 | 0 |
| E1 one call, whole document | scoped_replace | 5 | 80 | 1.00 | 0.90 | 1 | 1 | 2.1 | 3.9 | 1.0 | 1037 | 0 |
| E1 one call, whole document | delete_clause | 5 | 60 | 0.60 | 0.60 | 2 | 2 | 48.4 | 50.5 | 1.0 | 790 | 0 |
| E1 one call, whole document | insert_after | 5 | 60 | 0.60 | 0.60 | 2 | 2 | 2.7 | 49.9 | 1.0 | 1017 | 0 |
| E1 one call, whole document | ALL | 35 | 57 | 0.87 | 0.76 | 24 | 14 | 2.8 | 50.5 | 1.0 | 964 | 0 |
| E3 deterministic-first → E0 | rename_term | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.5 | 17.2 | 1.0 | 248 | 0 |
| E3 deterministic-first → E0 | rename_trap | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.9 | 2.0 | 1.0 | 240 | 0 |
| E3 deterministic-first → E0 | party_name | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.1 | 2.3 | 1.0 | 258 | 0 |
| E3 deterministic-first → E0 | figure | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 45.0 | 50.4 | 1.0 | 258 | 0 |
| E3 deterministic-first → E0 | scoped_replace | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.2 | 3.0 | 1.0 | 264 | 0 |
| E3 deterministic-first → E0 | delete_clause | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.6 | 2.9 | 1.0 | 222 | 0 |
| E3 deterministic-first → E0 | insert_after | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.0 | 2.9 | 1.0 | 274 | 0 |
| E3 deterministic-first → E0 | ALL | 35 | 100 | 1.00 | 1.00 | 0 | 0 | 2.1 | 46.2 | 1.0 | 252 | 0 |

## Not exact

- E0 · party_name · The party "Aurelia Foods S.A." is now called "Northstar Foods S.A.". Update its  · recall 1.00 unintended 2 missed 0
- E0 · party_name · The party "Aurelia Foods S.A." is now called "Northstar Foods S.A.". Update its  · recall 1.00 unintended 3 missed 0
- E0 · party_name · The party "Aurelia Foods S.A." is now called "Northstar Foods S.A.". Update its  · recall 1.00 unintended 3 missed 0
- E0 · party_name · The party "Kestrel Logistics Inc." is now called "Northstar Logistics Inc.". Upd · recall 1.00 unintended 3 missed 0
- E0 · party_name · The party "Vantage Mining Corporation" is now called "Northstar Mining Corporati · recall 1.00 unintended 2 missed 0
- E1 · rename_term · Rename the defined term "Subscription Shares" to "Subscription Shares Party" thr · recall 1.00 unintended 1 missed 0
- E1 · rename_term · Rename the defined term "Danube Agri" to "Danube Agri Party" throughout the docu · recall 1.00 unintended 1 missed 0
- E1 · rename_trap · Rename the defined term "Company" to "Target" throughout the document. · recall 0.86 unintended 0 missed 2
- E1 · rename_trap · Rename the defined term "Client" to "Client Party" throughout the document. · recall 0.80 unintended 1 missed 1
- E1 · rename_trap · Rename the defined term "Client" to "Client Party" throughout the document. · recall 0.80 unintended 1 missed 1
- E1 · party_name · The party "Aurelia Foods S.A." is now called "Northstar Foods S.A.". Update its  · recall 1.00 unintended 3 missed 0
- E1 · party_name · The party "Aurelia Foods S.A." is now called "Northstar Foods S.A.". Update its  · recall 1.00 unintended 3 missed 0
- E1 · party_name · The party "Aurelia Foods S.A." is now called "Northstar Foods S.A.". Update its  · recall 1.00 unintended 3 missed 0
- E1 · party_name · The party "Kestrel Logistics Inc." is now called "Northstar Logistics Inc.". Upd · recall 1.00 unintended 3 missed 0
- E1 · party_name · The party "Vantage Mining Corporation" is now called "Northstar Mining Corporati · recall 1.00 unintended 3 missed 0
- E1 · scoped_replace · In clause 2 only, replace "described" with "described and agreed". Do not change · recall 1.00 unintended 1 missed 0
- E1 · delete_clause · Delete clause 7.1. · recall 0.00 unintended 1 missed 1
- E1 · delete_clause · Delete clause 3. · recall 0.00 unintended 1 missed 1
- E1 · insert_after · Immediately after clause 7, insert a new paragraph with exactly this text: "The  · recall 0.00 unintended 1 missed 1
- E1 · insert_after · Immediately after clause 6, insert a new paragraph with exactly this text: "The  · recall 0.00 unintended 1 missed 1