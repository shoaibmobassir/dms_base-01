# Plan 37 — Ask the Firm: exact highlights, only valid references, faster retrieval, then the matter graph

Branch `ask-answer-trust` (worktree `.claude/worktrees/ask-fix`), on top of plan 36. Started 1 November 2026.
Owner request: highlight the exact words that support each statement, never a random passage; show no document,
matter or person that the answer does not rely on; make search better and faster; measure it; then build a
graph preview of how matters, documents and people connect.

## 1. What a lawyer sees — before and after (measured)

Measured with `evals/ask_quality_eval.py` (new, §4) over HTTP on a private clone of the demo firms
(`legal_memory_ask37`: Harbour 70 matters, Aster Rowe 187 matters, 4,805 documents), 75 questions (single fact,
cross-document draft vs execution, natural wording, abstain, permission, ethical wall, other firm), 3 at a time,
writer DeepSeek-V4-Flash, checker DeepSeek-V4-Pro. Highlights are computed by the viewer's own `findQuote.ts` on the
pdf.js text of the rendered page (`evals/highlight_check.mjs`), or by the table view for spreadsheets — what the
browser paints, not what the server meant.

| Area | Measure | Before | After (r4) |
|---|---|---|---|
| Answer | gold fact in the answer (answerable) | 100 % | 100 % |
| | must-not-answer questions handled (abstain, permission, wall, other firm) | 73.7 % | **94.7 %** |
| | leaks of a protected matter | 0 | 0 |
| | a draft's figure given as the answer | 0 % | 0 % |
| | HTTP errors (all four other-firm questions returned 500) | 4 | **0** |
| | words shown p50 / p90 | 56 / 92 | 49 / 75 |
| | the same passage under two numbers | 71.4 % of answers | **5.4 %** |
| | citation chips per sentence | 1.35 | 1.15 |
| Highlight | citation found where the viewer shows it | 58.2 % | **100 %** |
| | painted words that belong to the quote | 0.926 | **0.998** |
| | gold fact inside the painted words | 43.8 % | **80.3 %** (= every quote that holds it) |
| | correct answers where opening a citation shows the fact | 64.3 % | **98.2 %** |
| | citations with a page; found on that page first | 0 %; — | **100 %; 94.4 %** |
| | quote length p50 / p90 | 178 / 272 chars | 33 / 72 chars |
| References | answers calling a document "cited" that the shown answer does not cite | **87.1 %** (103 documents) | **0** |
| | single-matter questions: matters in the panel / not the asked matter | 4.7 / 3.7 | **1 / 0** |
| | single-matter questions: people / not on the matter team | 7.6 / 3.1 | **4.5 / 0** |
| Speed | in-scope passage search p50 / p95 (C1, controlled, interleaved) | 736 / 1,612 ms | **429 / 897 ms** |
| | end-to-end total p50 / p95 (3 parallel; baseline ran cold, not controlled) | 13.9 / 25.2 s | 6.4 / 10.0 s |
| | writer p50; checker p50 | 2.9 s; 3.9 s | 2.7 s; 3.1 s |

The writer and the checker are now most of the time (≈ 6 s of 6.4 s); see §3 C6–C7 for what can cut them.
Result files: `var/eval/ask37-baseline.json` (viewer as committed), `ask37-r1..r4.json`, `c1.json`.

## 2. Why (root causes, each checked on a stored answer)

| # | What the lawyer sees | Cause |
|---|---|---|
| R1 | Opening a citation highlights a stretch that is not the quote | `findQuote.ts`: when the whole quote is not on the page it tried 14-, 9- and 6-word windows and, on a hit, **widened the highlight to the quote's length** from wherever the window matched. A 6-word window of ordinary words matches the wrong paragraph; the widening then paints a random block. |
| R2 | Spreadsheet citations highlight nothing, or the whole sheet | `verify.segment` splits on sentence ends; a key-terms table has none, so the "sentence" was the whole table (all rows). The rendered xlsx clips cells (`Descriptio`, `fig5810000`), so the whole-table quote never matched and the window fallback painted rows at random. |
| R3 | The viewer searches from page 1 | Spans come from retrieved chunks whose text has no `[Page n]` marker; `chunks.page_number` was never passed to the checker, so every citation had `page: null`. Identical boilerplate on an earlier page could win. |
| R4 | The page says a document is "cited in the answer" when the answer does not cite it — sometimes the **draft with a different figure** | `base["citations"]` is the writer's list. The checker removes statements and rewrites document ids into `[n]` markers, but the list was never rebuilt; `mark_cited` and "Cited in the answer" used it. |
| R5 | A document chip opens the first span of that document, which may belong to another sentence; an uncited document opens with its search snippet highlighted as if it were the source | `useOpenCitedDocument` took `find()` (first span) and fell back to `snippet`. |
| R6 | The panel lists other matters ("a matter like this one") and their teams under an answer about one named matter | `build_panel` added every resolver candidate scoring ≥ 0.35, i.e. the matters the resolver had decided against; their teams then filled the People column. Firm-wide "experts" were added to fact questions too. |
| R7 | Evidence takes 2 s alone and 6 s when three people ask at once | The in-scope cross-encoder scores up to ~120 candidates × 1,200 chars on CPU per question; CPU contention multiplies it. |
| R8 | The writer has no rule for drafts versus executed documents | Prompt rule added (rule 8). |
| R9 | Spreadsheet citations cannot be highlighted on the page | The xlsx→PDF render clips and glues cells (`consideratconsiderat3886000 I`); no matcher can place a quote in text that is not there, and the lawyer reads clipped cells too. |
| R10 | Every question from another firm's member failed with HTTP 500 for five minutes after the first firm asked | `resolver._get_index` kept one process-wide index, built under the first caller's firm (row security); a member of another firm then hit `KeyError` on their own matters. |
| R11 | The same passage appears as [1] and [3]; three or four chips per statement; the body repeats the key finding with "the matter record also confirms…" | Key finding and body were numbered separately; every supporting document got a chip; the writer listed confirmations. |
| R12 | Stored answers keep whatever they were saved with | An answer saved before these fixes would be replayed with its old quotes and phantom citations. |

## 3. Changes

### A. Exact highlights (R1–R3, R5)

1. **Quotable units** (`app/grounding/verify.py`): a table row (tab-separated, `a | b` cells, CSV record) is its own
   unit; a row with a value in it is data, never a "heading". A quote over 280 characters is narrowed (`narrow`) to
   the shortest run of whole clauses that keeps every figure the claim relies on and at least as many of its words
   as the best single clause; the quote is always verbatim text of the source.
2. **Page on every span**: `Source.page` carries the chunk's `page_number`; the viewer searches the cited page first.
3. **Word alignment in the viewer** (`findQuote.ts`, `findQuoteInText`): exact text first; otherwise a Smith–Waterman
   alignment over words (clipped or merged cells count as half matches). Only runs that hold aligned words are
   painted; nothing is painted when under 70 % of the quote's words line up or the stretch is over 1.5× the quote.
   The text view (`locateQuote`) uses the same code. Research basis: anchorite / pdf-anchor use the same idea.
4. **Which passage opens**: a document chip opens every verified passage the answer takes from that document
   behind the quote switcher; an uncited document opens with nothing highlighted, labelled "Not cited in this
   answer". The "no matching matter" answer shows ids as text, not chips (from the other session's uncommitted
   edit on `mvp-v1`, ported).

5. **Spreadsheets open as a table** (`CitationDocumentPanel`): xlsx / csv / tsv / ods open on a "Table" view built from
   the extracted text (every cell whole), with the cited row marked and "The cited row is highlighted." The Pages
   view is still one click away.
6. **One number per passage, two documents per statement** (`km/answer._ground`, `grounding/compose`): a passage
   cited by the key finding keeps its number in the body; a statement shows at most two document chips; when an
   executed and a draft document both state an element, only the executed one is cited (`verify.final_first`).

### B. Only valid references (R4, R6, R10, R12)

1. After grounding, `citations` is rebuilt from the shown answer (`shown_citations`): ids left in its text plus the
   documents behind its `[n]` markers. `mark_cited`, "Cited in the answer" and source ordering follow it. An abstained
   answer cites nothing. (The audit event still lists every document whose text was shown, snippets included: it
   records disclosure, not citation.)
2. Panel: when the question has its matter (scope, docket, resolver winner), resolver runners-up are not shown,
   unless the question asks for similar / comparable matters or precedents. Recorded relationships (precedent,
   follow-up, same client) stay, labelled. Firm-wide specialists are added only when no matter was settled.
3. Resolver index per firm (R10), and a matter missing from the index is skipped rather than raising.
4. Stored answers carry `answer_version` (37); asking a question whose stored answer is older runs it again and the
   new answer replaces the row in place (same id), so no pre-fix answer is replayed (R12).

### C. Retrieval quality and speed (R7, R8) — measured before adopting

| # | Change | Hypothesis | Gate |
|---|---|---|---|
| C1 | Fuse BM25 + vector by reciprocal rank and send only the top 40 to the cross-encoder; 700 chars per pair | Most of the 2–6 s is the cross-encoder on candidates that never make the top 14 | evidence p50 −50 %, gold-document recall in the top 14 unchanged (±1 question) |
| C2 | Prompt rule 8: prefer executed / filed / issued documents; name a differing draft | Fewer draft citations, more execution-version citations | draft cited ↓, execution cited ↑, fact accuracy unchanged |
| C3 | Document-status prior in scoped ranking (execution / as filed / as issued over draft) | Same as C2, at retrieval | as C2, plus gold recall unchanged |
| C4 | Contextual chunk text (Anthropic contextual retrieval) for BM25 + embeddings | Chunks lose their matter/document context | needs a re-index; experiment only, on the clone |
| C5 | Reranker upgrade (bge-reranker-v2-m3 / jina-reranker-v3 / mxbai-rerank-v2) | MiniLM-L6 CE is small | gold recall@14 and nDCG on a scoped set; latency on CPU |
| C6 | Writer: one-fact questions get a one-sentence finding and ≤ 2 sentences (rule 3) | Shorter answers, same accuracy | words p50 / p90, fact accuracy |
| C7 | Checker: skip the judge for a claim whose figures and words all appear in one candidate row (deterministic) | Many key-term facts are exact row matches | checker p50 −30 %, shown-as-supported unchanged |

Results: **C1 adopted** — 40 candidates × 700 chars, scoped search 736 → 429 ms p50, 1,612 → 897 ms p95, supporting
document in the top 14 97.5 % and gold fact 100 % for every setting (80 questions; 25 × 500 was faster still,
317 / 723 ms, kept in reserve until checked on long-document matters). **C2 adopted** — draft figure given as the
answer 0 %, execution version cited 5.4 % → 53.6 %; drafts are now cited only in "an earlier draft showed X"
sentences. **C6 adopted** — words p50 56 → 49, p90 92 → 75, accuracy unchanged. C3–C5, C7 not run yet.

### D. What the UI shows (lawyer-facing)

- Each `[n]` opens the document on the right page with only the words that support the statement painted; the
  header says "Highlighted on page N" or "closest match on page N" (word alignment) — never a page of unrelated text.
- The quote box shows the exact words; when a statement relies on several passages of one document they are
  stepped through with the switcher (1/3, 2/3…).
- "Cited in the answer" lists only documents the shown answer cites. Others are "Also searched" and open without a
  highlight.
- Under an answer about one matter: that matter, its team, its documents (cited first). Other matters appear only
  through a recorded relationship or when asked for.

### F. One question, one result page (owner request, 1 November 2026)

Requirement (from the owner's screenshot of a competitor's matter overview; designed from the requirement, no code,
layout or assets taken): Ask the Firm is a one-time ask and search, not a conversation. One question gives one page
with several sections, every row clickable, and the URL stays the record of that answer (`/ask/{id}`).

- `AskResults.tsx`: left column (8/12) the checked answer, then **Documents** (cited first with their `[n]`, each
  opens the side panel on the cited words, ↗ to `/documents/{id}`, "All documents" → the matter's Documents tab)
  and **People and parties** (client and opposing party, then the team lead first → `/people/{id}`, "Team" → the
  People tab). Right column (4/12) **Matter** (code, status, client → `/clients/{id}`, opposing party, forum,
  practice, opened, claim, first facts/issues; "Open matter"), **Important dates** (deadlines and diary entries,
  coming first then past → Deadlines / Timeline tab or the source document), **Related matters**
  (`/api/matters/{id}/related` + recorded panel relationships → `/matters/{id}`), **Recent activity**
  (`/api/matters/{id}/activity`, repeats merged, documents open in the panel, people → `/people/{id}`).
- A client or firm-wide question shows "Matters (n)" instead of one matter card; a no-match answer shows no records.
- Breadcrumb Ask the Firm › client › matter; "New question" → `/ask`. The follow-up composer is gone: "Ask another
  question" starts a fresh, standalone question (saved follow-ups still open and show "In reply to").
- Sections appear while the answer is written (from the evidence event) and stay empty-free (a section with nothing
  is not rendered). `KmPanel` and `MatterBrief` were removed; `useMatterActivity` added.
- Browser tests rewritten for the sections: `e2e/ask.spec.ts` 10 passed, 1 skipped (live model).

### E. Graph preview (next; design only in this plan)

Goal: from an answer or a matter, see how it connects — client → matters → documents → people, plus recorded
relationships (precedent for, follow-up to, same client, similar facts), shared counterparties and shared people.

- Data: no new store needed for v1. Nodes and edges come from tables that exist: `matters`, `clients`,
  `documents`, `matter_team`, `relationships`, document authors; ACL applied in SQL exactly as for the panel (a
  node the member cannot open is not returned, and no edge reveals it).
- API: `GET /api/graph/neighbourhood?seed=MTR-…|DOC-…&depth=1|2&limit=60` → `{nodes:[{id,kind,label,why}],
  edges:[{from,to,kind,label}]}`; depth 2 capped; every edge says why it exists.
- UI: a compact preview under the answer ("Connections"), expandable to a full view; cited documents and the asked
  matter emphasised; click a node to open it. Library choice needs a license check (MIT/BSD only), e.g. a
  force layout (d3-force, MIT) or Cytoscape.js (MIT).
- Later: entity extraction (parties, counterparties, judges, statutes) into the graph, LightRAG/GraphRAG-style
  graph retrieval as a fourth channel — only after an experiment shows it helps on cross-matter questions.

## 4. Metrics we keep (the Ask scorecard)

`evals/ask_quality_eval.py --base-url … --out var/eval/<name>.json` (≈6 min, 75 questions; `--regrade` re-scores
stored answers with another viewer version via `--finder`). Gates for merging this plan:

| Measure | Gate |
|---|---|
| fact accuracy, guarded handled, leaks | no regression; leaks = 0 |
| highlight found on page | ≥ 90 % |
| gold fact inside the painted words | ≥ 80 % of spans whose quote holds it |
| citations with a page | ≥ 90 % of passage citations |
| phantom "cited" documents | 0 |
| off-matter rows in the panel for single-matter questions | matters ≤ 0.5 on average, people ≤ 1 |
| evidence p50 | ≤ 3 s at 3 parallel |

Unit tests: `tests/test_grounding.py` (table rows, narrowing), `tests/test_answers.py` (citations rebuilt),
`tests/test_km_panel.py` (no runners-up). Browser: `frontend/e2e/ask.spec.ts`.

### How to re-run

1. Clone the demo DB: `CREATE DATABASE legal_memory_ask37 TEMPLATE legal_memory_ctx`; copy
   `mvp-context/.../var/ctx-object-store` to `var/ask37-object-store` and rewrite `documents.source_uri`,
   `document_versions.storage_uri`, `blobs.storage_uri` to the copy.
2. API without reload on a free port with `DATABASE_URL` / `APP_DATABASE_URL` / `AUTH_DATABASE_URL` on the clone,
   `OBJECT_STORE_ROOT=./var/ask37-object-store`, `AUTH_ENABLED=false`, `AZURE_OPENAI_DEPLOYMENT=DeepSeek-V4-Flash`.
3. `DATABASE_URL=<owner url of the clone> python evals/ask_quality_eval.py --base-url http://127.0.0.1:<port>
   --out var/eval/<name>.json` (needs `node` ≥ 22 and `frontend/node_modules`). Re-score stored answers with another
   viewer version: `--regrade <file> --finder <findQuote.ts>`; spreadsheets on rendered pages: `--pages-only`.
4. Scoped rerank settings: `python evals/scoped_rerank_bench.py --variants all,40x700,25x500` with the API's env.
5. Tests: `tests/test_ask_highlights.py` (no DB); Ask suites + full suite on a `ctx_clean_tpl` clone; browser:
   `npx playwright test e2e/ask.spec.ts --project=app` with the three URLs on a clone and `E2E_DEV_MEMBER=MEM-00011`
   (rebuild `static/` first: the test server serves the built bundle).

Test results 2026-11-01: `tests/test_ask_highlights.py` 15 passed; Ask / KM / grounding suites 128 passed; full
backend suite 1,731 passed, 17 failed, 9 skipped — the same 17 fail on the unmodified commit (audit view date
filter, firm-RLS worker, follow feed, OIDC sessions, password MFA, ingest worker hardening). Browser
`ask.spec.ts` 10 passed, 1 skipped (live model). `app.spec.ts`: citation tests pass; 8 older specs expect the previous
demo seed counts ("171 matters") and fail on this data.

## 5. Research notes (sources)

- Two-stage hybrid retrieval (BM25 + dense, fused) then a cross-encoder is the consistent winner; +17 % recall@5 over
  RRF alone in a 2026 financial benchmark (arXiv 2604.01733). Contextual retrieval: −35 % failures with contextual
  embeddings, −49 % with contextual BM25, −67 % with a reranker on top (Anthropic). Late chunking gives part of that
  at embedding cost (Jina).
- LegalBench-RAG (arXiv 2408.10343) scores retrieval at character-span precision/recall: the right unit for our
  highlight metric. Citation granularity matters: forcing too-fine citations can cost attribution quality
  (arXiv 2604.01432) — hence clause-level narrowing only for long sentences.
- LongCite (arXiv 2409.02897), ALCE, VeriCite (arXiv 2510.11394), CiteFix (arXiv 2504.15629): sentence-level
  citations verified after generation; post-hoc citation repair raises accuracy cheaply — our checker does both.
- PDF highlighting: anchorite (fuzzy Smith–Waterman alignment to page words), pdf-anchor (best-match string search),
  Open WebUI discussion #20829 (bounding boxes preferred, text search fallback).
- Rerankers: jina-reranker-v3 (0.6B) reported +5 % over bge-reranker-v2-m3 at ~190 ms; mxbai-rerank-v2.
- Graph: LightRAG (EMNLP 2025, HKUDS), Microsoft GraphRAG; KG-RAG on legal documents benchmark (CEUR Vol-4079).

## 6. Log

- 2026-11-01: baseline measured; root causes R1–R12 confirmed; A, B, C1, C2, C6 built and measured (r1 → r4, §1).
  r1: phantom citations 87 % → 0, panel off-matter rows 3.7 → 0, but drafts cited more (rows became quotable) and
  piped rows did not match → draft preference + `|` and letter/digit word splitting. r2: highlight found 86.5 %,
  all misses spreadsheets (clipped render) → table view. r3: found 100 %, repeated numbers 71 % → 5 %. r4: rule 3
  for one-fact questions. Other-firm 500 found by the eval and fixed (R10).
- Screenshots (Chrome, dev server on the clone): Larkspur royalty — [1] opens the execution version on page 1 with
  "Royalty pct | 4%" highlighted in the key-terms table; matters 1, people 5 (the team).
