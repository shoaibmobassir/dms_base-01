# Dependency decisions

What a package scan cannot see: infrastructure images, system programs, datasets and tools, and the owner's decisions.
The package inventory itself is generated (`scripts/dependency_audit.py` → `DEPENDENCY_AUDIT.md`, `sbom.json`). Decisions
that let a strong-copyleft or unknown package pass the check go in `license_decisions.json` (key `pypi:name` or
`npm:name`, value: who decided, when, and why). An engineering record, not legal advice.

Carried over from the hand-kept audit last tracked in `ef46765` (2026-10-08), and updated 2026-11-07.

## Review rule for new dependencies

1. Add the package, then run `scripts/dependency_audit.py`: the check fails on a shipped strong-copyleft or unknown
   licence until a decision is recorded.
2. AGPL, GPL, SSPL, RSAL, Elastic, BUSL or Commons Clause: no production use without the owner's written approval and,
   where the code is linked or distributed, legal review. Weak copyleft (LGPL, MPL): unmodified, as a library, with its
   notice kept.
3. Unclear: mark it pending here and ask.

## Owner decisions

| Item | Licence | Decision |
|---|---|---|
| psycopg, psycopg-binary, psycopg-pool | LGPL-3.0 | ✅ owner, 2026-08-27: used unmodified as a library (dynamic link) |
| `@stll/folio-*` Word editor packages | Apache-2.0, with a NOTICE file (fork of Eigenpal docx-editor) | Removed 2026-11-13: the Word editor is GenOffice's (below) |
| GenOffice Docs editor and packages (git submodule `frontend/vendor/genoffice`, fork `Precentis/genoffice`) | Apache-2.0 with NOTICE; `ee/` (another licence) is never imported; the Genspark/GenOffice names and marks are not ours to show (fork patches put the Precentis name on the AI entry points and prompts) | ✅ 2026-11-13; listed as `vendored:genoffice` in the SBOM and notices (`scripts/dependency_audit.py`) |
| dompurify | MPL-2.0 OR Apache-2.0 | Apache-2.0 taken |
| jszip | MIT OR GPL-3.0-or-later | MIT taken |
| axe-core | MPL-2.0 | ✅ owner, 2026-10-08: external accessibility audit only (`evals/a11y_audit.cjs`, loaded from outside the repo); never imported, bundled or installed |

## Infrastructure images (`deploy/docker-compose.prod.yml`; development `docker-compose.yml`)

| Image | Licence | Use | Status |
|---|---|---|---|
| pgvector/pgvector:0.8.7-pg16 (pinned 2026-11-08) | PostgreSQL Licence + pgvector MIT | database | ✅ permissive |
| valkey/valkey:9.1.3-alpine3.24 (was `redis:7-alpine`) | BSD-3-Clause | cache and rate-limit store (Redis protocol) | ✅ 2026-11-08, owner's brief ("Valkey is a sensible default, subject to compatibility and migration tests"). Tests and rollback: `deploy/VALKEY_MIGRATION.md`. Why: `redis:7-alpine` follows the newest Redis 7.x, and Redis's terms depend on the exact version — ≤ 7.2 BSD-3-Clause; 7.4–7.8 RSALv2/SSPLv1 (source-available); 8.x RSALv2/SSPLv1 or AGPLv3. Any Redis kept or rolled back to must be pinned and its licence checked for that version and our use. Not yet switched on any server. |
| gotenberg/gotenberg:8.40.0 (pinned 2026-11-08) | Apache-2.0; bundles LibreOffice (MPL-2.0) and Chromium (BSD-3) | PDF renditions, separate container over HTTP, bound to localhost | ✅ owner, 2026-09-28 (plan 16) |
| clamav/clamav:1.5.4 (pinned 2026-11-08; was `stable`) | GPL-2.0 | virus scanning, separate container over its socket; nothing linked or bundled into our image | ✅ Owner authorised GPL programs where they are the best fit, obligations recorded, **legal review before release** (2026-11-08). Obligations: run the upstream image unmodified; if we ever distribute it (for example an on-premises bundle), pass on its licence and the corresponding source offer; changes to ClamAV itself would be GPL. |
| caddy:2.11.9 (pinned 2026-11-08) | Apache-2.0 | TLS proxy | ✅ permissive |
| minio/minio:latest (development only) | AGPL-3.0 | local S3 stand-in, reached over the S3 API; not in the production compose file | Development only: keep it out of production and out of anything given to customers |

## System programs (in the API image or on the server)

| Program | Licence | Use | Status |
|---|---|---|---|
| Tesseract OCR (`tesseract-ocr`, `-eng`, `-hin` in the API image since 2026-11-08) | Apache-2.0 (Leptonica BSD-2-Clause) | OCR, separate process | ✅ Before 2026-11-08 the production image installed no OCR at all, so scanned PDFs had no text there |
| Poppler `pdftoppm` | GPL-2.0/3.0 | **no longer used** (2026-11-08): pages are rendered by PDFium through pypdfium2 (Apache-2.0 OR BSD-3-Clause) | — Owner authorised GPL programs where they are the best fit (2026-11-08); here a permissive library is the better fit |
| LibreOffice (optional fallback) | MPL-2.0 | separate process when Gotenberg is unreachable | ✅ owner, 2026-09-28 |

## Services

Called over HTTP; their terms, data processing and retention need review per deployment. Listed in `DEPENDENCY_AUDIT.md`
(Firecrawl, LangSearch, CourtListener, Azure OpenAI and other approved model providers, Microsoft Office.js).

## Models downloaded at run time

Embedding and reranking models (sentence-transformers / cross-encoder from Hugging Face) are not packages: check each
model card's licence for the exact model ids configured in the deployment. ⏳ Not yet recorded.

## Evaluation datasets (not shipped, not loaded into firm databases)

| Dataset | Used by | Licence | Status |
|---|---|---|---|
| LegalBench-RAG (queries, spans) | `evals/legalbench_rag_eval.py` | none stated; defers to its sources | ⏳ verify |
| CUAD | same | CC BY 4.0 (verify) | ⏳ |
| MAUD, ContractNLI, PrivacyQA | same | verify | ⏳ |
| Harvey LAB | planned | MIT (repo page, 2026-09-27) | ⏳ |
