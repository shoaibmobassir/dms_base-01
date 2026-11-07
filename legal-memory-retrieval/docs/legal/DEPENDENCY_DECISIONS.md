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
| `@stll/folio-*` Word editor packages | Apache-2.0, with a NOTICE file (fork of Eigenpal docx-editor) | ✅ 2026-10-07; **the NOTICE must ship with the frontend's third-party notices** |
| dompurify | MPL-2.0 OR Apache-2.0 | Apache-2.0 taken |
| jszip | MIT OR GPL-3.0-or-later | MIT taken |
| axe-core | MPL-2.0 | ✅ owner, 2026-10-08: external accessibility audit only (`evals/a11y_audit.cjs`, loaded from outside the repo); never imported, bundled or installed |

## Infrastructure images (`deploy/docker-compose.prod.yml`; development `docker-compose.yml`)

| Image | Licence | Use | Status |
|---|---|---|---|
| pgvector/pgvector:pg16 | PostgreSQL Licence + pgvector MIT | database | ✅ permissive |
| **redis:7-alpine** | Redis ≤ 7.2: BSD-3-Clause. **Redis 7.4 and later: RSALv2 / SSPLv1 (source-available, not open source)**; the `7-alpine` tag follows the newest 7.x | cache, rate limits | ⏳ **Owner decision.** Running it unmodified inside our own service is the use RSALv2 allows; offering Redis itself to others is not. To stay on an open-source licence, pin `redis:7.2-alpine` (BSD-3, but end of life) or move to Valkey (BSD-3-Clause, the Linux Foundation fork, protocol-compatible). Recommendation: Valkey. |
| gotenberg/gotenberg:8 | Apache-2.0; bundles LibreOffice (MPL-2.0) and Chromium (BSD-3) | PDF renditions, separate container over HTTP, bound to localhost | ✅ owner, 2026-09-28 (plan 16) |
| clamav/clamav:stable | GPL-2.0 | virus scanning, separate container over its socket; nothing linked | ⏳ Owner approval: GPL program behind a process boundary (same footing as Poppler below) |
| caddy:2 | Apache-2.0 | TLS proxy | ✅ permissive |
| minio/minio:latest (development only) | AGPL-3.0 | local S3 stand-in, reached over the S3 API; not in the production compose file | Development only: keep it out of production and out of anything given to customers |

## System programs (in the API image or on the server)

| Program | Licence | Use | Status |
|---|---|---|---|
| Tesseract OCR | Apache-2.0 | OCR, separate process | ✅ |
| Poppler `pdftoppm` | GPL-2.0/3.0 | page images for OCR, separate process; not bundled or linked | ⏳ Pending owner approval (since 2026-09-25) |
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
