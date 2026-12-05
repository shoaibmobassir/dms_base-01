# S3 redline fidelity — dev (seeds [1, 2])

| arm | kind | cases | supported | accept_ok % | reject_ok % | word-level % | tabs as tabs % | noise (1=lightest) | format kept % | pPr kept % | others byte-same % | marks ok % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| T0 today | plain_word | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | plain_word | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | defined_term_para | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | defined_term_para | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | complex_para | 10 | 10 | 100 | 100 | 0 | 0 | 51.0 | 0 | 100 | 100 | 100 |
| T1 tabs+ids | complex_para | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | delete_para | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | delete_para | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | insert_after | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | insert_after | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | multi_edit | 10 | 10 | 100 | 100 | 0 | 0 | 43.7 | 0 | 100 | 100 | 100 |
| T1 tabs+ids | multi_edit | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | numbered_clause | 10 | 10 | 100 | 100 | 0 | 0 | 64.3 | 0 | 100 | 100 | 100 |
| T1 tabs+ids | numbered_clause | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | stacked_edit | 10 | 10 | 100 | 100 | 10 | 10 | 48.2 | 20 | 100 | 100 | 0 |
| T1 tabs+ids | stacked_edit | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | table_cell | 10 | 0 | - | - | - | - | - | - | - | - | - |
| T1 tabs+ids | table_cell | 10 | 0 | - | - | - | - | - | - | - | - | - |
| T0 today | ALL | 90 | 80 | 100 | 100 | 51 | 51 | 26.4 | 52 | 100 | 100 | 88 |
| T1 tabs+ids | ALL | 90 | 80 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |

## Failures

- T0 today · complex_para · Share subscription agreement — Aurelia Foods.docx · word_level, layout_kept, format_kept · noise 56.2
- T0 today · complex_para · Advice memorandum — Aurelia Foods.docx · word_level, layout_kept, format_kept · noise 34.2
- T0 today · complex_para · Share subscription agreement — Aurelia Foods.docx · word_level, layout_kept, format_kept · noise 47.2
- T0 today · complex_para · Engagement letter — Aurelia Foods.docx · word_level, layout_kept, format_kept · noise 47.2
- T0 today · complex_para · Attendance note — strategy call — Vantage Mining.d · word_level, layout_kept, format_kept · noise 24.2
- T0 today · multi_edit · Conflict clearance memo — Vantage Mining.docx · word_level, layout_kept, format_kept · noise 62.9
- T0 today · multi_edit · Attendance note — strategy call — Aurelia Foods.do · word_level, layout_kept, format_kept · noise 46.9
- T0 today · multi_edit · Engagement letter — Aurelia Foods.docx · word_level, layout_kept, format_kept · noise 56.1
- T0 today · multi_edit · Share subscription agreement — Aurelia Foods.docx · word_level, layout_kept, format_kept · noise 47.9
- T0 today · multi_edit · Research note — the construction of the operative  · word_level, layout_kept, format_kept · noise 36.3
- T0 today · numbered_clause · Statement of defence — Tarragon Software v Bluewat · word_level, layout_kept, format_kept · noise 46.2
- T0 today · numbered_clause · Statement of defence — Tarragon Software v Bluewat · word_level, layout_kept, format_kept · noise 71.8
- T0 today · numbered_clause · Statement of defence — Aurelia Foods v Danube Agri · word_level, layout_kept, format_kept · noise 89.2
- T0 today · numbered_clause · Disclosure letter — Kestrel Logistics.docx · word_level, layout_kept, format_kept · noise 35.2
- T0 today · numbered_clause · Defence — Vantage Mining v Ironbridge Engineering. · word_level, layout_kept, format_kept · noise 43.2
- T0 today · stacked_edit · Share subscription agreement — Kestrel Logistics.d · word_level, layout_kept, format_kept, marks_ok · noise 47.2
- T0 today · stacked_edit · Share subscription agreement — Aurelia Foods.docx · marks_ok · noise 1.0
- T0 today · stacked_edit · Request for arbitration — Aurelia Foods v Danube A · word_level, layout_kept, marks_ok · noise 6.0
- T0 today · stacked_edit · Defence — Vantage Mining v Ironbridge Engineering. · word_level, layout_kept, format_kept, marks_ok · noise 89.2
- T0 today · stacked_edit · Letter to the Tribunal — document production.docx · word_level, layout_kept, format_kept, marks_ok · noise 92.8
- T0 today · complex_para · Share subscription agreement — Orchid Hospitality. · word_level, layout_kept, format_kept · noise 56.2
- T0 today · complex_para · Engagement letter — Meridian Renewables.docx · word_level, layout_kept, format_kept · noise 111.2
- T0 today · complex_para · Statement of defence — Orchid Hospitality v Cedar  · word_level, layout_kept, format_kept · noise 72.2
- T0 today · complex_para · Engagement letter — Aurelia Foods.docx · word_level, layout_kept, format_kept · noise 36.8
- T0 today · complex_para · Attendance note — strategy call — Aurelia Foods.do · word_level, layout_kept, format_kept · noise 24.2
- T0 today · multi_edit · Without prejudice letter — Danube Agri v Aurelia F · word_level, layout_kept, format_kept · noise 41.2
- T0 today · multi_edit · Engagement letter — Meridian Renewables.docx · word_level, layout_kept, format_kept · noise 46.0
- T0 today · multi_edit · Witness statement of Priyanka Rao.docx · word_level, layout_kept, format_kept · noise 39.5
- T0 today · multi_edit · Witness statement of Martin Okafor.docx · word_level, layout_kept, format_kept · noise 23.6
- T0 today · multi_edit · Statement of defence — Northgate Freight v Kestrel · word_level, layout_kept, format_kept · noise 36.9
- T0 today · numbered_clause · Board minutes — approval of Meridian Renewables.do · word_level, layout_kept, format_kept · noise 61.2
- T0 today · numbered_clause · Conflict clearance memo — Meridian Renewables.docx · word_level, layout_kept, format_kept · noise 92.8
- T0 today · numbered_clause · Board minutes — approval of Orchid Hospitality.doc · word_level, layout_kept, format_kept · noise 61.2
- T0 today · numbered_clause · Engagement letter — Kestrel Logistics.docx · word_level, layout_kept, format_kept · noise 95.2
- T0 today · numbered_clause · Engagement letter — Orchid Hospitality.docx · word_level, layout_kept, format_kept · noise 47.2
- T0 today · stacked_edit · Share subscription agreement — Orchid Hospitality. · word_level, layout_kept, format_kept, marks_ok · noise 47.8
- T0 today · stacked_edit · Letter to client — case update.docx · word_level, layout_kept, format_kept, marks_ok · noise 24.8
- T0 today · stacked_edit · Share subscription agreement — Meridian Renewables · word_level, layout_kept, format_kept, marks_ok · noise 39.8
- T0 today · stacked_edit · Statement of claim — Orchid Hospitality v Cedar Po · word_level, layout_kept, format_kept, marks_ok · noise 76.8
- T0 today · stacked_edit · Share subscription agreement — Meridian Renewables · word_level, layout_kept, format_kept, marks_ok · noise 56.2

## Unsupported

- table_cell · Disclosure letter — Kestrel Logistics.docx · 8 table-cell paragraphs have no paragraph id
- table_cell · Board minutes — approval of Kestrel Logistics.docx · 8 table-cell paragraphs have no paragraph id
- table_cell · Chronology — Vantage Mining v Ironbridge Engineeri · 21 table-cell paragraphs have no paragraph id
- table_cell · Conflict clearance memo — Aurelia Foods.docx · 12 table-cell paragraphs have no paragraph id
- table_cell · Conflict clearance memo — Vantage Mining.docx · 12 table-cell paragraphs have no paragraph id
- table_cell · Advice memorandum — Meridian Renewables.docx · 8 table-cell paragraphs have no paragraph id
- table_cell · Research note — the construction of the operative  · 18 table-cell paragraphs have no paragraph id
- table_cell · Engagement letter — Orchid Hospitality.docx · 18 table-cell paragraphs have no paragraph id
- table_cell · Conflict clearance memo — Aurelia Foods.docx · 12 table-cell paragraphs have no paragraph id
- table_cell · Conflict clearance memo — Kestrel Logistics.docx · 12 table-cell paragraphs have no paragraph id