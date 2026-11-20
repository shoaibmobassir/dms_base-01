# S4 editing — holdout (seeds [1001], model DeepSeek-V4-Flash, 35 tasks)

| arm | kind | n | exact % | recall | precision | unintended | tasks w/ unintended | s p50 | s p95 | calls/task | tokens/task | errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E0 today (plan/verify engine) | ALL | 35 | 86 | 0.97 | 0.95 | 4 | 4 | 6.3 | 58.5 | 2.4 | 1139 | 0 |
| E1 one call, whole document | ALL | 35 | 54 | 0.83 | 0.80 | 14 | 14 | 3.2 | 48.7 | 1.0 | 875 | 0 |
| E3 deterministic-first → E0 | ALL | 35 | 86 | 0.93 | 1.00 | 0 | 0 | 2.6 | 46.9 | 1.0 | 288 | 0 |

## By kind

| arm | kind | n | exact % | recall | precision | unintended | tasks w/ unintended | s p50 | s p95 | calls/task | tokens/task | errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E0 today (plan/verify engine) | rename_term | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 5.1 | 6.8 | 2.0 | 1261 | 0 |
| E0 today (plan/verify engine) | rename_trap | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 4.7 | 5.0 | 2.2 | 1342 | 0 |
| E0 today (plan/verify engine) | party_name | 5 | 20 | 1.00 | 0.84 | 4 | 4 | 53.9 | 58.5 | 3.2 | 1497 | 0 |
| E0 today (plan/verify engine) | figure | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 4.7 | 49.1 | 2.0 | 805 | 0 |
| E0 today (plan/verify engine) | scoped_replace | 5 | 80 | 0.80 | 0.80 | 0 | 0 | 54.5 | 59.1 | 3.6 | 1363 | 0 |
| E0 today (plan/verify engine) | delete_clause | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 5.8 | 49.1 | 2.0 | 922 | 0 |
| E0 today (plan/verify engine) | insert_after | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 6.5 | 50.2 | 2.0 | 786 | 0 |
| E0 today (plan/verify engine) | ALL | 35 | 86 | 0.97 | 0.95 | 4 | 4 | 6.3 | 58.5 | 2.4 | 1139 | 0 |
| E1 one call, whole document | rename_term | 5 | 80 | 1.00 | 0.97 | 1 | 1 | 2.3 | 5.0 | 1.0 | 1218 | 0 |
| E1 one call, whole document | rename_trap | 5 | 0 | 0.83 | 0.84 | 4 | 4 | 3.4 | 47.8 | 1.0 | 1121 | 0 |
| E1 one call, whole document | party_name | 5 | 0 | 1.00 | 0.80 | 5 | 5 | 44.6 | 48.7 | 1.0 | 923 | 0 |
| E1 one call, whole document | figure | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 3.2 | 3.3 | 1.0 | 739 | 0 |
| E1 one call, whole document | scoped_replace | 5 | 80 | 0.80 | 0.80 | 0 | 0 | 3.0 | 6.3 | 1.0 | 636 | 0 |
| E1 one call, whole document | delete_clause | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.5 | 3.9 | 1.0 | 856 | 0 |
| E1 one call, whole document | insert_after | 5 | 20 | 0.20 | 0.20 | 4 | 4 | 47.1 | 50.8 | 1.0 | 632 | 0 |
| E1 one call, whole document | ALL | 35 | 54 | 0.83 | 0.80 | 14 | 14 | 3.2 | 48.7 | 1.0 | 875 | 0 |
| E3 deterministic-first → E0 | rename_term | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.2 | 3.2 | 1.0 | 284 | 0 |
| E3 deterministic-first → E0 | rename_trap | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.8 | 3.7 | 1.0 | 280 | 0 |
| E3 deterministic-first → E0 | party_name | 5 | 0 | 0.50 | 1.00 | 0 | 0 | 2.5 | 3.8 | 1.0 | 296 | 0 |
| E3 deterministic-first → E0 | figure | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.7 | 3.0 | 1.0 | 291 | 0 |
| E3 deterministic-first → E0 | scoped_replace | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 46.8 | 48.9 | 1.0 | 299 | 0 |
| E3 deterministic-first → E0 | delete_clause | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 2.6 | 4.8 | 1.0 | 259 | 0 |
| E3 deterministic-first → E0 | insert_after | 5 | 100 | 1.00 | 1.00 | 0 | 0 | 1.9 | 3.8 | 1.0 | 311 | 0 |
| E3 deterministic-first → E0 | ALL | 35 | 86 | 0.93 | 1.00 | 0 | 0 | 2.6 | 46.9 | 1.0 | 288 | 0 |

## Not exact

- E0 · party_name · The party "Kestrel Logistics Inc." is now called "Northstar Logistics Inc.". Upd · recall 1.00 unintended 1 missed 0
- E0 · party_name · The party "Halcyon Biotech Limited" is now called "Northstar Biotech Limited". U · recall 1.00 unintended 1 missed 0
- E0 · party_name · The party "Sapphire Telecom Limited" is now called "Northstar Telecom Limited".  · recall 1.00 unintended 1 missed 0
- E0 · party_name · The party "Halcyon Biotech Limited" is now called "Northstar Biotech Limited". U · recall 1.00 unintended 1 missed 0
- E0 · scoped_replace · In clause 3 only, replace "client" with "client and agreed". Do not change it an · recall 0.00 unintended 0 missed 1
- E1 · rename_term · Rename the defined term "Subscription Shares" to "Subscription Shares Party" thr · recall 1.00 unintended 1 missed 0
- E1 · rename_trap · Rename the defined term "Client" to "Client Party" throughout the document. · recall 0.80 unintended 1 missed 1
- E1 · rename_trap · Rename the defined term "Client" to "Client Party" throughout the document. · recall 0.80 unintended 1 missed 1
- E1 · rename_trap · Rename the defined term "Client" to "Client Party" throughout the document. · recall 0.80 unintended 1 missed 1
- E1 · rename_trap · Rename the defined term "Company" to "Target" throughout the document. · recall 0.93 unintended 0 missed 1
- E1 · rename_trap · Rename the defined term "Client" to "Client Party" throughout the document. · recall 0.80 unintended 1 missed 1
- E1 · party_name · The party "Vantage Mining Corporation" is now called "Northstar Mining Corporati · recall 1.00 unintended 1 missed 0
- E1 · party_name · The party "Kestrel Logistics Inc." is now called "Northstar Logistics Inc.". Upd · recall 1.00 unintended 1 missed 0
- E1 · party_name · The party "Halcyon Biotech Limited" is now called "Northstar Biotech Limited". U · recall 1.00 unintended 1 missed 0
- E1 · party_name · The party "Sapphire Telecom Limited" is now called "Northstar Telecom Limited".  · recall 1.00 unintended 1 missed 0
- E1 · party_name · The party "Halcyon Biotech Limited" is now called "Northstar Biotech Limited". U · recall 1.00 unintended 1 missed 0
- E1 · scoped_replace · In clause 3 only, replace "client" with "client and agreed". Do not change it an · recall 0.00 unintended 0 missed 1
- E1 · insert_after · Immediately after clause 7, insert a new paragraph with exactly this text: "The  · recall 0.00 unintended 1 missed 1
- E1 · insert_after · Immediately after clause 3, insert a new paragraph with exactly this text: "The  · recall 0.00 unintended 1 missed 1
- E1 · insert_after · Immediately after clause 8, insert a new paragraph with exactly this text: "The  · recall 0.00 unintended 1 missed 1
- E1 · insert_after · Immediately after clause 7, insert a new paragraph with exactly this text: "The  · recall 0.00 unintended 1 missed 1
- E3 · party_name · The party "Vantage Mining Corporation" is now called "Northstar Mining Corporati · recall 0.50 unintended 0 missed 2
- E3 · party_name · The party "Kestrel Logistics Inc." is now called "Northstar Logistics Inc.". Upd · recall 0.50 unintended 0 missed 2
- E3 · party_name · The party "Halcyon Biotech Limited" is now called "Northstar Biotech Limited". U · recall 0.50 unintended 0 missed 2
- E3 · party_name · The party "Sapphire Telecom Limited" is now called "Northstar Telecom Limited".  · recall 0.50 unintended 0 missed 2
- E3 · party_name · The party "Halcyon Biotech Limited" is now called "Northstar Biotech Limited". U · recall 0.50 unintended 0 missed 2