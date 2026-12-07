# Demo data and document-quality findings

## Current dataset is materially better than older notes

| Measure | Harbour International Chambers | Aster Rowe Legal LLP |
|---|---:|---:|
| Clients | 29 | 45 |
| Matters | 70 | 187 |
| Documents | 741 | 4,064 |
| Draft | 176 | 240 |
| Final | 385 | 2,233 |
| Executed | 131 | 549 |
| Filed | 42 | 117 |
| Superseded | 7 | 925 |
| DOCX | 601 | 3,285 |
| PDF | 110 | 313 |
| XLSX | 30 | 281 |
| Text | 0 | 185 |

These are pre-experiment database counts, not target values. Neither firm had an empty matter, unclassified current document, missing current original or exact duplicate document title within a matter. Public/archive and production databases were not cleaned or reseeded.

The remaining quality problem is semantic consistency. All 257 matters are General, the practice-area suggestion lists are empty, financing screens show hearing deadlines, and an offtake checklist includes share-financing steps. Source documents now have headers, footers, tables and recognizable legal structure; the old assertion that all documents are one-page notes is no longer accurate.

## Recommended showcase design

Keep the existing fictional firm identities and use a **small curated showcase slice**, not another firm or wholesale replacement. The following is a proposed target manifest; none of it was seeded during this request. Keep the larger existing corpus as a separate scale/retrieval fixture.

Proposed active people: Helena Voss (partner), Priya Menon (senior associate), Amina El-Sayed and Arjun Nair (associates), Fatima Hassan (paralegal), Clara Dufour (firm administrator), Sofia Alvarez (Risk), Nina Sørensen (records), Elena Petrov (read-only observer). Use a distinct Aster persona to exercise firm isolation. Keep system/tour accounts out of the public people directory and professional titles out of the matter-responsibility vocabulary.

| Matter story | Client | Type / lead | Meaningful document pack | Relationship / permission scenario |
|---|---|---|---|---|
| Series A closing | Acme Technologies Private Limited | Venture financing / Priya | Executed subscription agreement, term sheet, cap table, closing checklist, board resolutions | Predecessor to Series B; closed readable file |
| Series B financing | Acme | Venture financing / Helena | Engagement, negotiated subscription agreement v1–v3, diligence report, disclosure letter, cap table, CP checklist, executed PDF | Follow-on to Series A; restricted named team |
| ESOP expansion | Acme | Corporate advisory / Amina | Plan rules, board/shareholder resolutions, tax note, grant register | Related to Series B; associate creator becomes lead |
| Fund formation | Northbridge Growth Fund II | Funds / another partner | LPA, subscription booklet, side-letter matrix, investment committee memo | Opposing-team wall against Acme work; Arjun inside, Helena outside |
| Power purchase renegotiation | Cascade Utilities Ltd | Commercial contract / Priya | PPA amendments, pricing schedule, negotiation table, approval memo | Team access; transaction-specific deadlines |
| Imbalance settlement challenge | Helios Power Markets AG | Regulatory dispute / assigned lead | Petition, regulator order, chronology, evidence index, submissions | Linked to prior tariff matter; preserve cited page/version |
| EPC warranty dispute | Fjordline Energy AS | Commercial dispute / assigned lead | Claim notice, contract extracts, expert report, witness statement, procedural order | Normal team workflow, contested deadline, read-only observer |
| Employment settlement | Fictional approved employer client | Employment / associate lead | Settlement draft/final, advice memo, payment schedule, authority record | Restricted interview/advice material; no unrelated admin access |

Aim for approximately 6–10 substantive files per showcased matter, with explicit exceptions for intake-only stories. A standalone short note may legitimately be one page; a transaction agreement should not be replaced by a 100-word generic note merely to populate a list. This is a demo-content quality requirement, not legal drafting advice.

Store manifest-level client, parties, IDs, dates, amounts, responsible people, classification and expected related edges. Write work product specifically for each story. Keep a provenance/license field for every public source; do not present public filings as confidential firm work. Existing records must only be changed through a reviewed mapping and reversible update, not silent deletion.

## Demo validation contract

- Each showcased matter has a meaningful description, canonical type/practice, one eligible active lead, relevant team and coherent status.
- Every relevant party, figure, date, document title and deadline agrees with the matter manifest. Dates describe an intended lifecycle rather than a seed-day artifact.
- No duplicate normalized vocabulary entries, duplicate stable fixture keys, broken references, or unexplained repeated titles. Repeated human titles can be legitimate across different matters.
- Current originals exist, hashes match versions, and previews are available or show a truthful explicit error.
- Every successful search example reaches the intended version and location. Footnotes, table rows, defined terms and negation receive specific checks.
- A real associate can complete the creation demo; an unstaffed admin cannot open restricted client content; a screened user cannot infer hidden matter titles through search/relationships.
- Run a full seed twice in a fresh throwaway database: no new business records or unintended versions on the second run. **This full-seed experiment remains unrun in this audit.** Existing per-firm IDs, file hashes and operation keys should make it measurable.
- Never mix test mutations and presentation data. The experiment snapshot contains EXP-QA records by design; it is not a presentation database.

## What the rendering experiment establishes

The existing architecture already preserves originals and converts supported Office documents to PDF for preview. Eight sampled DOCX files all returned PDFs. Their first-page layout, tables and page furniture looked plausible in the inspected images. The conversion-failure UI explicitly offered original download and a separate Text choice. Those are strengths to retain.

The document pipeline has **two different representations**: the original/rendition shown to the reader, and extracted text used for retrieval. Current extraction uses 3,000-character pseudo-pages and appends tables after body paragraphs. In two of eight samples physical page count differs from extraction count. These are retrieval/grounding defects and risks; they do not mean the PDF preview arbitrarily positioned text.

The eight samples contain no footnote parts. This audit does not validate footnote fidelity, tracked-change interpretation, long schedules, multi-column pleadings, Indic fonts, real scanned bundles, scanned signatures, PPTX or spreadsheet print areas. Do not infer quality from a successful HTTP 200 or an attractive first page.

## Proposed fidelity experiment before any renderer switch

Freeze a small gold set of 12 representative, permission-cleared legal files: three agreements with schedules, two pleadings, two table-heavy checklists/registers, one footnote-heavy opinion, one tracked-change agreement, one scanned bundle, one XLSX print layout and one PPTX. Export reference PDFs from the actual authoring environment with approved fonts. Keep originals, authoring version, font inventory, expected page count and hashes.

Compare current conversion against those references at the same resolution. Review every page for missing/extra text, numbering, header/footer loss, table/cell clipping, footnote/reference mismatch, signature placement and page anchors. Automated pixel/layout differences are triage, not a legal-content verdict. A reviewer must adjudicate deviations that change meaning.

Suggested gates: zero missing critical content/identifiers; zero clipped table cells or altered numbering in showcased files; every citation reaches the right version and physical page; unsupported files provide truthful fallback; reproducible source/rendition hashes; approved tolerance for benign font/line-wrap differences. Report per-format results instead of one blended “fidelity score.”

Use Gotenberg/LibreOffice plus PDF.js as the incumbent to beat. A browser DOCX-to-HTML library can be a reading-copy option, but should not silently become the layout reference. Provider/data-residency approvals and Word-reference acquisition are prerequisites to any hosted conversion comparison. [Rendering research and license sources](06-research.md).
