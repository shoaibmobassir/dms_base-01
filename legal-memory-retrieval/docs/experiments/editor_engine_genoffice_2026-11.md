# Word editor engine: GenOffice docx-engine against Folio (11 November 2026)

**Decision (updated 11 November, owner):** adopt GenOffice's Docs editor **entirely**, replacing Folio behind the switch
`FEATURE_GENOFFICE_EDITOR`; Folio is removed once the editor gates pass (plan: `frontend/vendor/GENOFFICE_PATCHES.md`).
The bake-off below found fidelity equal, so the gates rather than this table decide the switch-over. The first
recommendation, from the measurements alone, was to keep Folio.

## Question

The owner asked to use GenOffice (github.com/genspark-ai/genoffice, Apache-2.0 except `ee/`) for the Word editor.
GenOffice is an Electron desktop suite. Its `packages/docx-engine` is plain TypeScript, not published to npm, and
depends on `zip-gate` and parts of `pptx-engine` and `agent-core`. Agreed rule: run a bake-off against Folio
(`@stll/folio-core` 0.25.0, our editor since plan 22) and adopt GenOffice only where it closes a measured gap.

## Method

- **Harnesses:** `evals/editor_engine/genoffice_bench.ts` is GenOffice's twin of `bench.mjs` (Folio). Both open each
  file, save it unedited, and make two tracked edits as "Bench Editor": one paragraph word and one table-cell word.
  GenOffice edits go through its document model (`parseDocx` → runs marked `del`/`ins` → `saveDocx`; tables through
  `generateTableModelXml`, the path its editor uses).
- **Judging:** both outputs are judged by the same `evals/editor_engine/validate.py`.
- **Corpora:**
  - Our 9 documents: two real filings (one already carrying tracked changes), two e2e fixtures, generated documents
    of 10, 100 and 400 pages, and two object-store files.
  - GenOffice's 201 test fixtures, two of them password-protected. These are GenOffice's own fixtures, which may
    favour it.
- **Pinned versions:** GenOffice commit `1738aecb`. GenOffice's own `docx-engine` suite passed 2,206 of 2,207 tests (1
  skipped) here.

## Results (`evals/editor_engine/last_genoffice_bakeoff.json`)

| | Folio | GenOffice |
|---|---|---|
| Our 9: text, counts, reject, accept, others' revisions, tables | all 9/9 | all 9/9 |
| 199 openable fixtures: text, counts, others' revisions, tables | 199/199 | 199/199 |
| 199 fixtures: reject | 198/199 | 198/199 |
| 199 fixtures: edit present after accepting | 177/199* | 199/199 |
| Unedited save returns the identical file | 0/9 | **9/9** |
| Other package parts byte-identical after an edit | 180/192 | **184/192** |
| Body paragraph XML byte-identical after an edit | **98.4%** | 96.4% |
| 400 pages: open, unedited save, edit and save (ms) | 376, 114, 662 | **290, 1, 116** |

\* All 22 misses are Folio **refusing** the edit (`ambiguousFind`: the bench's word occurs more than once in the
block); none was lost silently. The Assistant's edit path already requires a unique match.

Not measured: rendering, because the check needs Gotenberg and Docker was unavailable. That affects both engines alike.

## Why not adopt

- Fidelity is equal on every check we have, and both pass all our editor gates. The plan 22 gate is a p95 save of
  3 s on 400 pages; Folio takes 0.66 s.
- GenOffice's wins (identical bytes on an unedited save, faster saves, a few more untouched parts) do not close any
  failing gate. Adopting it would mean vendoring about 41,000 lines plus parts of two other packages, and maintaining
  them.
- **Where it would be worth adopting:** if a legal-document corpus with content controls, fields, equations or
  SmartArt shows Folio losing them, or if unedited saves creating new bytes ever matters (version noise). Then
  vendor `docx-engine` at a pinned commit with its LICENSE and NOTICE, record it in `DEPENDENCY_DECISIONS.md`, and
  do not use the GenOffice or Genspark marks.

## Re-run

```bash
git clone --depth 1 https://github.com/genspark-ai/genoffice && cd genoffice
npm install --ignore-scripts --workspace packages/docx-engine --include-workspace-root=false
mkdir packages/docx-engine/bakeoff && cp <repo>/evals/editor_engine/genoffice_bench.ts packages/docx-engine/bakeoff/
cd packages/docx-engine && ../../node_modules/.bin/tsx bakeoff/genoffice_bench.ts <dir>/in <dir>/out
python evals/editor_engine/validate.py <dir>        # from legal-memory-retrieval, with the backend venv
```
