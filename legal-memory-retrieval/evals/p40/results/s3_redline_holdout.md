# S3 redline fidelity — holdout (seeds [1001, 1002])

| arm | kind | cases | supported | accept_ok % | reject_ok % | word-level % | tabs as tabs % | noise (1=lightest) | format kept % | pPr kept % | others byte-same % | marks ok % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| T0 today | plain_word | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | plain_word | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | defined_term_para | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | defined_term_para | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | complex_para | 10 | 10 | 100 | 100 | 0 | 0 | 51.8 | 0 | 100 | 100 | 100 |
| T1 tabs+ids | complex_para | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | delete_para | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | delete_para | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | insert_after | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T1 tabs+ids | insert_after | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | multi_edit | 10 | 10 | 100 | 100 | 0 | 0 | 49.4 | 0 | 100 | 100 | 100 |
| T1 tabs+ids | multi_edit | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | numbered_clause | 10 | 10 | 100 | 100 | 0 | 0 | 55.5 | 0 | 100 | 100 | 100 |
| T1 tabs+ids | numbered_clause | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | stacked_edit | 10 | 10 | 100 | 100 | 20 | 20 | 42.1 | 20 | 100 | 100 | 0 |
| T1 tabs+ids | stacked_edit | 10 | 10 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |
| T0 today | table_cell | 10 | 0 | - | - | - | - | - | - | - | - | - |
| T1 tabs+ids | table_cell | 10 | 0 | - | - | - | - | - | - | - | - | - |
| T0 today | ALL | 90 | 80 | 100 | 100 | 52 | 52 | 25.4 | 52 | 100 | 100 | 88 |
| T1 tabs+ids | ALL | 90 | 80 | 100 | 100 | 100 | 100 | 1.0 | 100 | 100 | 100 | 100 |

## Failures

- T0 today · complex_para · Share subscription agreement — Halcyon Biotech.doc · word_level, layout_kept, format_kept · noise 8.8
- T0 today · complex_para · Board minutes — approval of Halcyon Biotech.docx · word_level, layout_kept, format_kept · noise 36.8
- T0 today · complex_para · Conflict clearance memo — Sapphire Telecom.docx · word_level, layout_kept, format_kept · noise 72.8
- T0 today · complex_para · Share subscription agreement — Meridian Renewables · word_level, layout_kept, format_kept · noise 44.8
- T0 today · complex_para · Conflict clearance memo — Halcyon Biotech.docx · word_level, layout_kept, format_kept · noise 85.8
- T0 today · multi_edit · Share subscription agreement — Meridian Renewables · word_level, layout_kept, format_kept · noise 28.9
- T0 today · multi_edit · Board minutes — approval of Halcyon Biotech.docx · word_level, layout_kept, format_kept · noise 39.8
- T0 today · multi_edit · Defence — Sapphire Telecom v Quanta Network.docx · word_level, layout_kept, format_kept · noise 43.1
- T0 today · multi_edit · Engagement letter — Halcyon Biotech.docx · word_level, layout_kept, format_kept · noise 57.4
- T0 today · multi_edit · Share subscription agreement — Halcyon Biotech.doc · word_level, layout_kept, format_kept · noise 22.5
- T0 today · numbered_clause · Share subscription agreement — Meridian Renewables · word_level, layout_kept, format_kept · noise 32.8
- T0 today · numbered_clause · Conflict clearance memo — Halcyon Biotech.docx · word_level, layout_kept, format_kept · noise 45.8
- T0 today · numbered_clause · Engagement letter — Halcyon Biotech.docx · word_level, layout_kept, format_kept · noise 47.2
- T0 today · numbered_clause · Advice memorandum — Halcyon Biotech.docx · word_level, layout_kept, format_kept · noise 87.2
- T0 today · numbered_clause · Letter to client — case update.docx · word_level, layout_kept, format_kept · noise 21.2
- T0 today · stacked_edit · Due diligence report — Halcyon Biotech.docx · word_level, layout_kept, format_kept, marks_ok · noise 23.8
- T0 today · stacked_edit · Witness statement of Martin Okafor.docx · word_level, layout_kept, format_kept, marks_ok · noise 63.8
- T0 today · stacked_edit · Request for arbitration — Northgate Freight v Kest · marks_ok · noise 1.0
- T0 today · stacked_edit · Request for arbitration — Northgate Freight v Kest · marks_ok · noise 1.0
- T0 today · stacked_edit · Engagement letter — Vantage Mining.docx · word_level, layout_kept, format_kept, marks_ok · noise 73.8
- T0 today · complex_para · Letter to the Tribunal — document production.docx · word_level, layout_kept, format_kept · noise 83.2
- T0 today · complex_para · Engagement letter — Halcyon Biotech.docx · word_level, layout_kept, format_kept · noise 36.8
- T0 today · complex_para · Share subscription agreement — Vantage Mining.docx · word_level, layout_kept, format_kept · noise 47.8
- T0 today · complex_para · Engagement letter — Vantage Mining.docx · word_level, layout_kept, format_kept · noise 37.2
- T0 today · complex_para · Witness statement of Lucia Ferreira.docx · word_level, layout_kept, format_kept · noise 64.2
- T0 today · multi_edit · Witness statement of David Mensah.docx · word_level, layout_kept, format_kept · noise 46.5
- T0 today · multi_edit · Engagement letter — Vantage Mining.docx · word_level, layout_kept, format_kept · noise 93.8
- T0 today · multi_edit · Defence — Vantage Mining v Ironbridge Engineering. · word_level, layout_kept, format_kept · noise 63.1
- T0 today · multi_edit · Request for arbitration — Bluewater Ventures v Tar · word_level, layout_kept, format_kept · noise 54.4
- T0 today · multi_edit · Attendance note — strategy call — Meridian Renewab · word_level, layout_kept, format_kept · noise 44.4
- T0 today · numbered_clause · Share subscription agreement — Vantage Mining.docx · word_level, layout_kept, format_kept · noise 56.2
- T0 today · numbered_clause · Witness statement of David Mensah.docx · word_level, layout_kept, format_kept · noise 105.8
- T0 today · numbered_clause · Statement of claim — Bluewater Ventures v Tarragon · word_level, layout_kept, format_kept · noise 42.2
- T0 today · numbered_clause · Engagement letter — Halcyon Biotech.docx · word_level, layout_kept, format_kept · noise 95.8
- T0 today · numbered_clause · Letter to the Tribunal — document production.docx · word_level, layout_kept, format_kept · noise 21.2
- T0 today · stacked_edit · Conflict clearance memo — Tarragon Software.docx · word_level, layout_kept, format_kept, marks_ok · noise 45.8
- T0 today · stacked_edit · Share subscription agreement — Halcyon Biotech.doc · word_level, layout_kept, format_kept, marks_ok · noise 56.2
- T0 today · stacked_edit · Witness statement of David Mensah.docx · word_level, layout_kept, format_kept, marks_ok · noise 64.2
- T0 today · stacked_edit · Conflict clearance memo — Halcyon Biotech.docx · word_level, layout_kept, format_kept, marks_ok · noise 46.8
- T0 today · stacked_edit · Engagement letter — Vantage Mining.docx · word_level, layout_kept, format_kept, marks_ok · noise 44.8

## Unsupported

- table_cell · Conflict clearance memo — Kestrel Logistics.docx · 12 table-cell paragraphs have no paragraph id
- table_cell · Attendance note — kick-off call — Meridian Renewab · 12 table-cell paragraphs have no paragraph id
- table_cell · Share subscription agreement — Halcyon Biotech.doc · 36 table-cell paragraphs have no paragraph id
- table_cell · Engagement letter — Halcyon Biotech.docx · 18 table-cell paragraphs have no paragraph id
- table_cell · Attendance note — strategy call — Sapphire Telecom · 12 table-cell paragraphs have no paragraph id
- table_cell · Particulars of claim — Meridian Renewables v Solar · 10 table-cell paragraphs have no paragraph id
- table_cell · Particulars of claim — Vantage Mining v Ironbridge · 10 table-cell paragraphs have no paragraph id
- table_cell · Engagement letter — Tarragon Software.docx · 18 table-cell paragraphs have no paragraph id
- table_cell · Engagement letter — Meridian Renewables.docx · 18 table-cell paragraphs have no paragraph id
- table_cell · Attendance note — strategy call — Tarragon Softwar · 12 table-cell paragraphs have no paragraph id