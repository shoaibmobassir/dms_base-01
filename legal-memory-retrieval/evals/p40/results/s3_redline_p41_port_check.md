# S3 redline fidelity — p41_port_check (seeds [7, 8, 9])

| arm | kind | cases | supported | accept_ok % | reject_ok % | word-level % | tabs as tabs % | noise (1=lightest) | format kept % | pPr kept % | others byte-same % | marks ok % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| T0 today | plain_word | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | plain_word | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | defined_term_para | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | defined_term_para | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | complex_para | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | complex_para | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | delete_para | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | delete_para | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | insert_after | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | insert_after | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | multi_edit | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | multi_edit | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | numbered_clause | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | numbered_clause | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | stacked_edit | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | stacked_edit | 15 | 15 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | table_cell | 15 | 0 | - | - | - | - | - | - | - | - | - |
| T1 tabs+ids | table_cell | 15 | 0 | - | - | - | - | - | - | - | - | - |
| T0 today | ALL | 135 | 120 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | ALL | 135 | 120 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |

## Failures



## Unsupported

- table_cell · Conflict clearance memo — Aurelia Foods.docx · 12 table-cell paragraphs have no paragraph id
- table_cell · Term sheet — Kestrel Logistics.docx · 26 table-cell paragraphs have no paragraph id
- table_cell · Engagement letter — Kestrel Logistics.docx · 18 table-cell paragraphs have no paragraph id
- table_cell · Attendance note — strategy call — Meridian Renewab · 12 table-cell paragraphs have no paragraph id
- table_cell · Research note — the construction of the operative  · 18 table-cell paragraphs have no paragraph id
- table_cell · Engagement letter — Halcyon Biotech.docx · 18 table-cell paragraphs have no paragraph id
- table_cell · Request for arbitration — Quanta Network v Sapphir · 8 table-cell paragraphs have no paragraph id
- table_cell · Attendance note — instructions — Tarragon Software · 12 table-cell paragraphs have no paragraph id
- table_cell · Board minutes — approval of Aurelia Foods.docx · 8 table-cell paragraphs have no paragraph id
- table_cell · Research note — the construction of the operative  · 18 table-cell paragraphs have no paragraph id
- table_cell · Share subscription agreement — Meridian Renewables · 36 table-cell paragraphs have no paragraph id
- table_cell · Share subscription agreement — Sapphire Telecom.do · 36 table-cell paragraphs have no paragraph id
- table_cell · Engagement letter — Sapphire Telecom.docx · 18 table-cell paragraphs have no paragraph id
- table_cell · Term sheet — Sapphire Telecom.docx · 26 table-cell paragraphs have no paragraph id
- table_cell · Due diligence report — Sapphire Telecom.docx · 8 table-cell paragraphs have no paragraph id