# 29c — Product-quality findings: status and plans (26 October 2026)

Source: `docs/experiments/2026-10-26-product-quality/` (16 findings, F01–F16) and the owner's report that duplicate fields still
showed in the UI. Status is for branch `plan-29-professional`.

## N1 — one firm sees another's data on the owner login (new, P1)

**Seen by the owner:** every profile field twice on a matter, an "Isolation Test LLP" admin shown under the "Harbour International
Chambers" name. **Measured** (Isolation-firm admin, shared database, main checkout code, owner login) vs the firm's own rows:

| Endpoint | Returned | Firm's own |
|---|---|---|
| matters | 176 | 8 |
| users / people | 183 / 59 | 7 |
| documents | 200 | 0 |
| clients | 30 | 7 |
| lookups / profile fields | 24 / 42 | 12 / 21 |

**Cause:** the app connected as the table owner (`DATABASE_URL`), which bypasses row-level security; the isolation rests on
filters in the code, and a scan finds 1,347 SQL statements with no explicit firm filter. **Fix applied:** the main app's `.env` now
sets `APP_DATABASE_URL` / `AUTH_DATABASE_URL` (the `precentis_app` / `precentis_auth` logins, which RLS binds); the same main code then
returns exactly the firm's rows on every endpoint above. The branch's start-up check refuses the owner login when more than one firm exists.
**Not enough on its own:** explicit filters on the branch cover profile fields, lookups, settings, people, users, retrieval and the
access clauses, but under the owner login clients (30), roles (22), teams (8) and templates (10) still leak — so the owner login must
not serve requests. **Plan:** (1) keep the fail-closed check; (2) a test that runs the main read endpoints as the app login for a
second firm and compares counts with the database; (3) work down the scan (`var/lab/sql_scan.json`, by file) adding the filter where a
statement reads by something other than a globally unique id.

## Status of F01–F16

| ID | Status | Note |
|---|---|---|
| F01 associates open matters | **Done** (earlier) | role default + shared DB grant, audited |
| F02 two leads | **Done** | a second "Lead" in the team is refused; one-step handover (earlier) |
| F03 save without a version | **Done** | 428 without `row_version`; screens and seed send it; test client sends it unless a test says otherwise |
| F04 double submit | **Done (light)** | same person, client, title, practice within 2 minutes returns the matter already made; a durable idempotency key stays a plan |
| F05 practice spelling | **Done (code)** | resolves to the firm's own spelling, else a lookup label; backfilling the list from data is a reviewed step (below) |
| F06 Word pages vs preview pages | **Plan** | see below |
| F07 tables out of order | **Done** | extractor walks the body in order; test added; existing documents change only when re-indexed |
| F08 People controls | **Done** (earlier) | read-only table, one edit form |
| F09 creation copy and toast | **Done** | "created … opens once its conflict check is cleared"; no promised lead choice |
| F10 mixed demo stories | **Plan** | the lab firm (Calderwood & Harkness) has coherent matters; Harbour needs per-matter manifests |
| F11 every matter "General" | **Plan** | see below |
| F12 parser text shown to users | **Done** | plain words, what to do, a reference; the exception stays in the log |
| F13 related-matter direction | **Plan** | see below |
| F14 legacy fixtures | **Plan** | see below |
| F15 embedding failure hidden | **Partly done** | upload result carries `semantic_pending`; per-stage status and retry is a plan |
| F16 "Not found" on a network error | **Done** | only a real 404 says Not found |

## Plans

**F06 — pages.** Keep two things apart: *source blocks* (the extractor's 3,000-character slices) and *rendition pages* (the PDF the
preview shows). Step 1: stop calling slices "pages" in citations; say "section n" unless a rendition exists. Step 2: when a PDF
rendition is made, map each block to the page it lands on (text search of the block's first words in the PDF text layer), store it
with the version, and cite that page. Step 3: backfill on re-index. Gate: every displayed page citation opens the page holding the
quoted words, on 8/8 diagnostic documents.

**F11 / F05 — types and areas.** Take the distinct (practice, title-keyword) pairs from each firm's matters, produce a reviewed
mapping to `matter_type` and canonical practice labels, preview it as a table keyed by matter id, apply on a clone first, then
the shared database only with the owner's go-ahead. Unmapped matters are listed, not guessed. The lab seed sets `matter_type` at creation.

**F13 — direction.** Add `from_matter_id`/`to_matter_id` (or `direction`) beside the sorted pair for asymmetric relations (appeal of,
supersedes, consolidated with); symmetric ones keep the undirected pair. Render the inverse label on the target ("Appealed in B").
Mark existing asymmetric links "direction unknown — review". Both ends keep their ACL checks.

**F14 — tests as a gate.** Fixtures found by role and firm (not fixed ids), records created per test and removed, independent
actors for negative tests; run once on a clean clone (`ctx_clean_tpl`) in CI so a green run means something. The shared database's
drift (dropped `emails`, missing `filing_token`) is fixed by migrating a clone, not by editing tests.

**F15 — stages.** Persist extraction, lexical index, embedding and preview as separate statuses per document; the upload dialog says
"filed; search by meaning is catching up" while the embedding stage is pending; a retry job picks up un-embedded chunks.

## Not done
Durable idempotency keys (F04); stage model (F15); F06, F10, F11, F13, F14 as above; the 1,347-statement scan beyond the files already fixed.
