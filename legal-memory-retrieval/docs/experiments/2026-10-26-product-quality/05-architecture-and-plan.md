# Architecture, migration plan and review decisions

**Planning only. No phase below has been implemented by this request.** The latest instruction limits work to experiments and Markdown evidence. This plan makes the potential repairs reviewable; it is not authorization to execute them.

## Current architecture and affected boundaries

```mermaid
flowchart TD
    UI[React / Vite workspace] --> AUTH[Session or API identity and firm binding]
    AUTH --> API[FastAPI read and write routers]
    API --> ACCESS[Matter capabilities and compiled ACL]
    ACCESS --> DB[PostgreSQL request role and firm RLS]
    API --> DOMAIN[Clients / matters / people / related edges]
    DOMAIN --> DB
    DOMAIN --> EVENTS[Domain events and audit]
    API --> UPLOAD[Validated per-file upload batch]
    UPLOAD --> STORE[Original and immutable version storage]
    UPLOAD --> EXTRACT[Format extraction and text blocks]
    EXTRACT --> LEX[Lexical index]
    EXTRACT --> EMBED[Embedding stage]
    STORE --> RENDER[Office conversion and cached PDF]
    RENDER --> VIEW[PDF.js page preview]
    LEX --> SEARCH[Permission-scoped search / retrieval]
    EMBED --> SEARCH
    SEARCH --> ASK[Ask the Firm / cited passages]
```

The existing implementation already separates original preview from text extraction. The key gaps are truthful stage state and physical page provenance, not absence of a renderer. The request-role/firm-context/compiled-ACL model should be retained; the tested firm and matter restrictions worked.

Read current code and plans together. Older plan 33 text describes work before the current seed and ingestion changes; its historical counts and incomplete features are not automatically current findings. The main code graph is stale and does not cover this architecture adequately.

## Concrete implementation map

Paths below refer to the audited `mvp-context/legal-memory-retrieval` source tree. Choose the release branch before implementation. New migration filenames must use the actual implementation date and next unused sequence, after inspecting the repository; none is created here.

| Proposed work | Existing files / tables / API seam | Verification |
|---|---|---|
| Associate creation policy | `app/access/catalog.py`; `role_permissions`, `member_roles`; create handler in `app/api/routers/firm.py` | Associate 201, default self lead, no admin elevation; restricted-content refusals unchanged |
| Lead integrity | `app/firm/matters.py` create/set_staff; `matter_members`; `frontend/src/components/matter/MatterEditors.tsx` | Atomic handover, date boundaries, rollback, simultaneous reassignment |
| Canonical practice/type | `app/firm/lookups.py`, `app/firm/matters.py`; `lookup_values`, `matters`; `scripts/seed_dummy_firm.py` | Backfill report, alias/case/spacing tests, retired references preserved |
| Save concurrency | `app/firm/__init__.py` check_version; request models in `app/api/routers/firm.py`; all write callers | Missing/stale revision rejected; atomic compare-and-swap; intentional force operation separately authorized |
| Create retry | `app/firm/matters.py`, router and `frontend/src/api/firm.ts`; proposed operation-result table | Timeout/replay and double-click return one result; conflicting payload hash rejected |
| People workflow | `frontend/src/components/matter/MatterEditors.tsx`; `app/access/team_roles.py`; matter capabilities | Directory default, focused membership dialog, accessible confirmation, real persisted values |
| Relationship direction | `app/firm/matters.py`, `app/api/routers/matters.py`; `matter_links`; Related UI | Appeal/inverse labels, same-client symmetric relations, both-end access and repeated saves |
| Document locations | `app/ingest/extractors/docx.py`, `app/documents/pdf_render.py`, `app/api/routers/documents_router.py`; extraction/version/rendition records | Body-order preservation and versioned physical-page mapping against frozen gold |
| Processing/readiness | `app/ingest/upload_batch.py`, `app/ingest/jobs.py`, `app/workers/ingest.py`, `app/embeddings/pending.py`; upload batch/file/job state | Parser/embedding/converter failures, durable retries, no false fully-ready status |
| Public error messages | Upload catch block, HTTP error mapping and upload UI | Safe error code/message, retained restricted diagnostic trace |
| Seed quality | `scripts/seed_dummy_firm.py`, legal-pack generator invoked by it, `scripts/audit_demo_quality.py` | Story-aware manifest checks, repeat seed gate, representative visual inspection |
| Reliable tests | `tests/conftest.py`, fixed-client/member tests, existing `frontend/e2e/mvp-*` and fixtures | Role-aware actors, two-firm fixtures, no masking of negative assertions |
| Product polish | New-matter status messages, shell breadcrumbs, shared failure components | Pending versus Open copy, recoverable network state, keyboard/focus and mobile screenshots |

## Migration and preservation strategy

1. **Inventory before writes.** Record current role customizations, lookup labels, types, active/future/ended leads, directional links, version hashes and citations. Export a dry-run mapping with counts and unresolved records. No production migration begins from this local snapshot.
2. **Canonical values.** Existing firm-scoped label uniqueness already exists on `(firm_id, list_key, lower(btrim(label)))`. Do not add a redundant global uniqueness constraint. Backfill reviewed canonical keys/aliases, preserve previous labels and references, and retain retired values for historical display. Avoid merging distinct practices merely because words look similar.
3. **Lead consistency.** Select one canonical lead model and apply it consistently. A matter-row lock plus one transaction can make the current membership model safe incrementally. If a canonical lead column is introduced, backfill only unambiguous records, maintain a compatibility view/API and validate effective-date semantics. Do not rely on an index involving `current_date` to enforce a time-varying invariant.
4. **Idempotency.** Add an operation-result record scoped by firm, actor and key, with payload hash, committed result and expiry. Commit it with creation. Preserve matter identifiers and legitimate duplicate titles. Rollback must not leave a falsely reusable committed key.
5. **Relationships.** Add explicit orientation for asymmetric relations. Current sorted pairs cannot always reveal the intended direction; preserve them and flag ambiguous edges for review. Never infer direction from the smaller ID. Symmetric pairs can retain canonical uniqueness.
6. **Document evidence.** Add a versioned source→rendition→page map and extraction provenance. Preserve original bytes, hashes and old citations. Build a new derived index alongside the old one; validate access/recall/anchors before switching. Keep old text-segment citations interpretable even if they cannot be promoted to physical page citations.
7. **Processing stages.** Reuse existing batch/file/job records and workers. Add a small persistent readiness model rather than a second parallel ingest system. Distinguish ready-for-lexical-search from semantic-ready and preview-ready. Use stable file/version/hash job keys, retry counts, leases and recoverable errors. Do not let a failed optional stage silently imply complete processing.
8. **Demo data.** Publish a curated showcase slice with explicit provenance. Update existing IDs only through the approved mapping, add versions where appropriate, and archive deliberate retired exemplars rather than silently deleting them. Keep test fixtures and production data separate.

## Rollout, failure recovery and rollback

Develop and verify on an isolated clone. Take database/object-store backups and rehearse restoration in staging. Prefer additive schema and compatible API transitions; preserve RLS, grants, firm context, security-definer search paths and document-level restrictions. Dry-run backfills must expose ambiguous records for review.

Deploy server support before a UI that requires it. Enable individual policy/UI changes under the firm's configuration where useful. Backfill small batches with counts and consistency checks. Rebuild only affected derived indexes, then compare old/new results under the same actors and questions.

Rollback by disabling the new surface and switching to the prior compatible read/index path while retaining newly stored originals/events. Reverting app code does not safely undo a data merge or permission backfill; restore from the recorded mapping or backup when necessary. Record the precise rollback boundary and rehearse it. Do not drop old fields/indexes until consumers and citations have migrated.

## Dependency-aware phases and measurable gates

| Phase | Scope / dependencies | Pass/fail gate |
|---|---|---|
| 1 — Critical correctness | F01–F05, F13, F15; select baseline and policies; establish role-aware fixtures first | Standard associate creates and becomes sole lead; no elevated firm role; replay returns one matter; stale/missing revision refused; canonical practices selectable; directional links correct; injected embedding outage visibly partial/failed; all targeted confidential/cross-firm denials remain |
| 2 — Matter experience | F08/F09; atomic handover and taxonomy from phase 1 | One progressive creation form; truthful Pending/Open feedback; directory without immediate destructive controls; one saved membership edit; related add/remove succeeds only with proper endpoint authority; created matter has clear document/intake next steps |
| 3 — Document evidence and reliability | F06/F07/F12 plus processing stage work; stable version/rendition contract | Frozen representative files retain critical text/table order; every claimed physical-page anchor reaches its passage; unsupported/conversion/parser/embedding failures truthful; duplicates do not create extra records; original download remains authorized |
| 4 — Demo data | F10/F11; approved manifests and taxonomy; no unapproved deletion | Curated slice passes party/date/type/deadline relevance checks; no unexplained empty showcase or broken current originals; full seed rerun creates zero unintended records/versions; both firms and wall personas usable |
| 5 — Product polish | F16 and focused consistency/accessibility | Existing shortcuts continue working; typing unaffected; focus enters/returns from dialogs; no viewport overflow in required sizes; errors/empty states professional; fonts/assets load in supported deployment |
| 6 — Comprehensive QA | F14 complete; phases 1–5 and staging services | Unmodified role-aware backend suites and selected end-to-end release suite pass; negative access across API/search/preview/download/retrieval/exports passes; visual gold reviewed; queue crash/retry/large-file tests pass; rollback rehearsal recorded |

Do not call all phase gates satisfied because the seven browser tests in this audit passed. Footnote-heavy files, live retrieval and production recovery remain outstanding. The current experiment results are a baseline against which implementation can later be judged.

## Founder decisions to review before implementation

| Decision | Recommended choice | Alternative and tradeoff | Why review is needed |
|---|---|---|---|
| Release source and demo database | Confirm `mvp-context` / reviewed successor as the release baseline; keep evidence tied to a commit | Port selected fixes to main; requires resolving existing branch divergence and repeating the audit | Several local versions exist; this audit does not choose the deployment branch for the founder |
| Lead model | One accountable active lead; delegated Manage grants for collaboration | Multiple co-leads; requires explicit UI semantics, invariant and lifecycle rules | Current APIs allow two while the UI assumes one |
| Associate policy rollout | Enable creation for standard associates, as the supplied requirement already states; preserve restrictive custom-role intent through a reviewed migration | Make firms opt in, but then default product acceptance differs from the brief | The requirement itself needs no renewed approval; migration behavior across existing customized firms needs a choice |
| Canonical vocabulary | Reviewed aliases plus authorized additions; keep stable keys | Closed list only is simpler but restricts legitimate work; free text retains current inconsistency | Determines backfill and future entry UX |
| Concurrency compatibility | Require revision for normal edits; staged client rollout | Preserve optional revision for old integrations temporarily, visibly documented | Old API callers may depend on current optional fields |
| Client-name confidentiality | Separate directory visibility policy, with a stricter option for walled clients | Keep client names firm-wide while hiding matters/content | Current outsider search exposes the client entry; intended barrier scope is unspecified |
| Cross-owner relationships | Link immediately with Edit on both; optional request when target is readable but not editable | Source-only links or universal approval; first risks governance, second burdens ordinary work | Define approver, visibility and inverse direction without granting content access |
| Preview service and fidelity tolerance | Retain current local conversion and PDF viewer; obtain reference PDFs before purchasing another renderer | Commercial/hosted conversion may improve some formats but needs measured quality, data-region and cost review | No evidence here justifies a vendor switch or Word-identical claim |
| Intake documents | Retain firm-configured policy with an explicit Pending state and clearly permitted documents | Always block until clearance or always allow; each changes intake workflow | Avoid an accidental global policy change during UX cleanup |
| Demo replacement extent | Curate a small showcase slice; retain existing scale corpus | Rebuild both full firms; more cost and more opportunity for semantic defects | Existing dataset has improved and must not be overwritten silently |
| Partial index readiness | Expose lexical-ready/semantic-pending separately, with durable retry | Block all search until every stage completes; simpler wording but slower availability | Required to repair F15 without falsely reporting failure of the saved original |

No database migration, data replacement, external provider connection, dependency installation, deployment or source remediation is performed by this package.
