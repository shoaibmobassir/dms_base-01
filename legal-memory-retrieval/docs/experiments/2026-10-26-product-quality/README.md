# Precentis product-quality experiments

**26 October 2026, Asia/Kolkata. Investigation and experiments only. No application-code changes.**

## Executive assessment

Precentis has a substantial working DMS foundation, including server-side matter access, firm isolation, paginated original-document preview, upload validation, profiles, tags, and conflict-controlled opening. It is not ready to be described as a fully verified professional legal workspace. The strongest remaining risks are associate creation permissions, lead consistency, optional concurrency checks, document grounding, and misleading processing status. Details below distinguish observations from recommendations.

The brief describes several problems that have already improved in the selected version. The baseline contains **257 nonempty matters and 4,805 documents** across two fictional firms. All current originals exist locally; documents have classes and varied statuses; exact duplicate document titles within a matter were absent. Do not rebuild or delete this dataset on the assumption that the older audit still describes it.

**Inventory:** 16 confirmed findings: 5 P1, 10 P2 and 1 P3. The package includes 30 screenshots/rendered-page images and 10 Markdown files, including the archived experiment harnesses.

## Results at a glance

| Experiment | Measured result |
|---|---|
| Direct API experiments | 68 recorded HTTP requests, with expected refusals and confirmed defects; these are not 68 passing tests |
| Existing Playwright suites | **7 passed** in 32.8 seconds |
| Additional browser smoke checks | **11 checks passed**; some check visibility/absence rather than correctness of the whole workflow |
| Existing backend suites, unmodified | **36 passed, 10 failed, 16 errors**; 4.36 seconds |
| Backend follow-up with two legacy fixture constants rebound in a temporary plugin | **23 passed, 2 failed**; 13.32 seconds; remaining two assertions still hard-code an administrator as the supposedly unauthorized user |
| DOCX conversion samples | **8/8** returned PDF; **2/8** had different extraction and physical preview page counts |
| DOCX table order | **4/8** sampled sources have tables before later body paragraphs; the extractor appends those tables after body text |
| Cross-firm database checks | Request role saw only its selected firm's documents; empty firm context saw zero; repeated switching did not retain previous context |
| Restricted content | Outsider and unstaffed administrator received 404 for targeted matter/document/preview/download paths |
| Duplicate upload | Repeated bytes were skipped: indexed 0, skipped 1 |
| Failed parsing | Malformed Word file persisted failed, not indexed; its error text is too technical |
| Injected embedding outage | Batch said completed / failed 0, while 2 of 2 chunks lacked embeddings (F15) |

The original backend run exposed **one genuine missing-taxonomy assertion plus nine other failures and sixteen setup errors attributable to legacy fixture assumptions**. They are not evidence of 26 application vulnerabilities. The follow-up did not change test files or authorization policy. Independent negative requests using a real associate returned 403 for password invitations and MFA reset.

## Read the package

| Document | Contents |
|---|---|
| [Experiment results](01-experiments.md) | Every recorded API experiment, database checks, test results, scope and limitations |
| [Issue inventory](02-issues.md) | Severity, reproduction, evidence, root cause, proposed fix, dependencies and acceptance |
| [UX and permissions](03-ux-and-permissions.md) | End-to-end workflows and proposed permission matrix |
| [Demo data and document quality](04-demo-and-document-quality.md) | Current-data findings, proposed showcase slice, rendering findings and validation rules |
| [Architecture and phased plan](05-architecture-and-plan.md) | Concrete integration points, migrations, rollout, rollback, phase gates and founder decisions |
| [External research](06-research.md) | Google EGM, legal-workspace patterns, Harvey verification, rendering approaches and licensing |
| [Screenshot gallery](07-images.md) | Screenshots and rendered document pages, with captions |
| [Reproduction notes](08-reproduction.md) | Isolation, exact suite commands, temporary harnesses and evidence interpretation |

## Exact scope

Primary source: branch `mvp-context`, commit `9f7710b5c2dea153524e900e3622e240ea1caafe`, in the existing `mvp-context` worktree. Its working tree was clean at the baseline. The main checkout and the already-running servers use older variants. This choice follows the existing lawyer-MVP acceptance documentation; it does **not** establish that the founder has selected this branch for release.

The new Markdown and evidence are stored under the main repository's existing `docs/experiments/` convention so they are easy to find. Running product source, seeds, migrations, dependencies and existing test files were not edited. No production data was accessed or changed. The original local demo database was read to take a snapshot and to verify file availability; mutations were confined to `precentis_quality_exp_20261026` and a copied object store under `/tmp/precentis-quality-20261026/`.

A source hash comparison and final environment disposition are in [source-integrity evidence](evidence/source-integrity.json). The independent scripts ran outside the repository. No hosted model or external integration was exercised with local documents.

## Interpretation limits

These are local experiments, not release certification. The browser used Chrome at 1440×1000 and 390×844. Eight deterministic DOCX samples are a diagnostic set, not a statistically representative fidelity benchmark. Word-exported reference PDFs, footnote-heavy pleadings, scans, large uploads, worker crashes, real Microsoft/Google consent and live AI answer quality remain unverified. A specific denied object and a firm-isolation test do not prove all possible access paths safe.

**Implementation stops here.** The plan records future choices for review; this request authorized experiments and Markdown evidence, not remediation.
