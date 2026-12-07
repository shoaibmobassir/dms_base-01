# Confirmed issue inventory

Severity: **P0** immediate confidentiality/data-loss emergency; **P1** release-blocking correctness or high-impact evidence risk; **P2** important workflow, quality or testability defect; **P3** polish. No P0 was confirmed in this local sample. A P1 citation risk is not a claim that an AI answer was observed to cite the wrong page.

All fixes below are proposals. None was implemented. Before/after comparisons use the stored baseline, not older audit counts.

| ID | Severity | Confirmed issue |
|---|---|---|
| F01 | P1 | Associates cannot create matters |
| F02 | P1 | The API permits two active matter leads |
| F03 | P1 | Omitting a row version bypasses conflict protection |
| F04 | P2 | An identical matter-creation retry creates a second matter |
| F05 | P2 | Practice suggestions are empty and metadata accepts noncanonical case variants |
| F06 | P1 | DOCX extraction pages do not identify physical preview pages |
| F07 | P2 | DOCX extraction moves tables after later paragraphs |
| F08 | P2 | People view exposes immediate editing and destructive controls |
| F09 | P2 | Creation copy promises a lead choice and reports pending intake as opened |
| F10 | P2 | Showcase content still mixes transaction and dispute templates |
| F11 | P2 | Every seeded matter has type General |
| F12 | P2 | Parser internals are returned as user-facing processing errors |
| F13 | P2 | Directional related-matter edges lose their direction |
| F14 | P2 | Legacy fixtures prevent the backend suite acting as a release gate |
| F15 | P1 | Embedding failure can be hidden behind completed upload status |
| F16 | P3 | A network error is also labeled Not found in navigation |

## F01 — Associates cannot create matters (P1)

- **Workflow:** Matter creation / authorization.
- **Reproduce:** Use senior associate MEM-00014 or associate MEM-00016; POST /api/matters with an active client, title and practice area. Both return 403. The associate browser has no New matter action.
- **Evidence:** [api-experiments.json](evidence/api-experiments.json), [images/10-associate-matters.png](images/10-associate-matters.png).
- **Cause / source:** The fee_earner role carries content.edit but not matters.create. This conflicts with the supplied requirement, although it matches an older product decision. [app/access/catalog.py:60](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/app/access/catalog.py:60>).
- **Proposed fix:** Add matters.create to the approved associate policy through the existing role system. Preserve per-firm customizations and matter access. Do not grant firm administration.
- **Dependencies:** Founder policy confirmation; a narrowly scoped role migration.
- **Verification:** A standard associate creates a matter, becomes its initial lead, gains no firm-admin capability, and remains unable to read unrelated restricted content.

## F02 — The API permits two active matter leads (P1)

- **Workflow:** Matter creation / team handover.
- **Reproduce:** Create as a partner with team=[{member_id: MEM-00016, role: Lead}]. HTTP 201 persists creator Lead and the team entry Lead.
- **Evidence:** [api-experiments.json](evidence/api-experiments.json), [api-persistence.json](evidence/api-persistence.json).
- **Cause / source:** The service prepends the selected lead but accepts another Lead in team. The UI handover separately promotes and demotes using two requests, so a partial failure can leave the same state. [app/firm/matters.py:214](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/app/firm/matters.py:214>); [frontend/src/components/matter/MatterEditors.tsx:374](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/frontend/src/components/matter/MatterEditors.tsx:374>).
- **Proposed fix:** Make lead assignment a single authorized transaction; reserve Lead for that operation, lock the matter, enforce one active lead and audit the handover once.
- **Dependencies:** Clarify sole-lead versus co-lead product policy; date-aware membership invariant.
- **Verification:** Creation with a second Lead is rejected or normalized; handover commits both changes or neither; concurrent handovers cannot produce zero or two active leads.

## F03 — Omitting a row version bypasses conflict protection (P1)

- **Workflow:** Concurrent metadata editing.
- **Reproduce:** Read a matter version; PATCH with that version succeeds; repeat with the stale version returns 409. PATCH again without row_version succeeds and overwrites the title.
- **Evidence:** [api-experiments.json](evidence/api-experiments.json), [api-persistence.json](evidence/api-persistence.json).
- **Cause / source:** check_version only compares when the caller supplies a value; the request schema makes the value optional. [app/firm/__init__.py:75](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/app/firm/__init__.py:75>); [app/api/routers/firm.py:75](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/app/api/routers/firm.py:75>).
- **Proposed fix:** Require a revision or If-Match for ordinary updates; use compare-and-swap in SQL. Treat any deliberate force overwrite as a separately authorized, audited action.
- **Dependencies:** API compatibility review and current caller inventory.
- **Verification:** Two stale editors cannot overwrite silently; missing revision is refused; explicit force behavior is documented and does not weaken ordinary saves.

## F04 — An identical matter-creation retry creates a second matter (P2)

- **Workflow:** Save/retry and duplicate submissions.
- **Reproduce:** Submit the exact same valid creation payload twice. Both return 201 with different matter IDs.
- **Evidence:** [api-experiments.json](evidence/api-experiments.json), [api-persistence.json](evidence/api-persistence.json).
- **Cause / source:** No request idempotency contract is visible in create_matter. This is a resilience gap under the brief, not a claim that matter titles must be globally unique. [app/firm/matters.py:130](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/app/firm/matters.py:130>).
- **Proposed fix:** Use a client-generated idempotency key scoped to firm, actor and operation, with payload hash and recorded result; show a nonblocking similar-matter warning separately.
- **Dependencies:** Durable idempotency table and retention decision.
- **Verification:** Replaying one operation key returns the original result; same key with different payload is rejected; legitimate same-title matters remain possible.

## F05 — Practice suggestions are empty and metadata accepts noncanonical case variants (P2)

- **Workflow:** Controlled vocabularies / matter form.
- **Reproduce:** Baseline GET /api/lookups shows practice_area with no values in either firm despite four distinct existing practice areas. On the snapshot, create one matter with Corporate and another with corporate; both persist their spelling.
- **Evidence:** [baseline.json](evidence/baseline.json), [followup-experiments.json](evidence/followup-experiments.json).
- **Cause / source:** The form uses the lookup list as suggestions but allows arbitrary input; the matter service trims strings without resolving a canonical value. Existing label uniqueness is not the missing protection. [frontend/src/components/matter/MatterEditors.tsx:175](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/frontend/src/components/matter/MatterEditors.tsx:175>); [app/firm/matters.py:138](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/app/firm/matters.py:138>).
- **Proposed fix:** Backfill firm-specific canonical values and aliases from observed data; resolve typed values to canonical keys. Preserve display labels and an approved add-new path.
- **Dependencies:** Reviewed alias map; safe backfill; handling retired values.
- **Verification:** All existing practice areas are selectable; case/spacing variants resolve to one value; per-firm label duplicates remain rejected.

## F06 — DOCX extraction pages do not identify physical preview pages (P1)

- **Workflow:** Document retrieval / citation grounding.
- **Reproduce:** Extract and render DOC-02B0BBFC58: extractor gives 1 page and PDF has 2. DOC-028FC9AB85 gives 1 versus 3.
- **Evidence:** [document-experiments.json](evidence/document-experiments.json), [images/12-document-sample-1.png](images/12-document-sample-1.png).
- **Cause / source:** The extractor slices text every 3,000 characters, independent of Word layout. The mismatch is confirmed; a wrong AI citation in a live answer was not reproduced. [app/ingest/extractors/docx.py:83](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/app/ingest/extractors/docx.py:83>).
- **Proposed fix:** Keep source blocks and physical rendition page anchors distinct. Map extraction to a versioned rendition before presenting physical page citations; otherwise label location as a section or text segment.
- **Dependencies:** Rendition/version provenance; focused reindex and citation compatibility plan.
- **Verification:** Every displayed physical page citation resolves to the cited passage in the same version; diagnostic documents agree on page anchoring or clearly avoid a physical-page claim.

## F07 — DOCX extraction moves tables after later paragraphs (P2)

- **Workflow:** Document search / extraction order.
- **Reproduce:** Inspect DOC-0404906D99, DOC-03C44BCF89, DOC-028FC9AB85 and DOC-042574C1C4. In source OOXML a table precedes later body text; extraction reads all paragraphs, then appends all tables.
- **Evidence:** [document-experiments.json](evidence/document-experiments.json).
- **Cause / source:** Paragraphs and tables are traversed separately. Original-document PDF preview does not share this ordering defect. [app/ingest/extractors/docx.py:65](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/app/ingest/extractors/docx.py:65>).
- **Proposed fix:** Walk body elements in document order, preserving typed table blocks and nearby headings; review nested tables and note references separately.
- **Dependencies:** Stable block identifiers and targeted reindex.
- **Verification:** A paragraph-table-paragraph fixture retains that sequence, with every table cell represented; preview and extraction are labeled as different representations.

## F08 — People view exposes immediate editing and destructive controls (P2)

- **Workflow:** Matter People / professional UX.
- **Reproduce:** As Helena, open Acme Series B → People. Each row contains role/date editors, Make lead and an X removal action. Firm title and effective access are not differentiated in the directory.
- **Evidence:** [images/06-matter-people.png](images/06-matter-people.png).
- **Cause / source:** TeamEditor renders inline editors and write-on-change controls. Removal already has confirmation; do not report confirmation as missing. [frontend/src/components/matter/MatterEditors.tsx:366](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/frontend/src/components/matter/MatterEditors.tsx:366>).
- **Proposed fix:** Show a calm directory with title, responsibility and status. Move edits to an Edit membership dialog; show effective access only to authorized viewers. Keep deliberate removal confirmation.
- **Dependencies:** Atomic lead operation from F02; approved role vocabulary.
- **Verification:** Default rows have no editable fields or exposed removal button; one membership dialog validates and persists permitted changes; reader controls remain absent.

## F09 — Creation copy promises a lead choice and reports pending intake as opened (P2)

- **Workflow:** New-matter form and save feedback.
- **Reproduce:** Expand every field of New matter: copy says the user can name another lead, but no lead selector exists. Create via the browser: toast says Matter opened while the new record is Pending.
- **Evidence:** [images/19-new-matter-expanded.png](images/19-new-matter-expanded.png), [ui-create-experiment.json](evidence/ui-create-experiment.json), [images/17-ui-created-pending-matter.png](images/17-ui-created-pending-matter.png), [images/18-created-pending-detail.png](images/18-created-pending-detail.png).
- **Cause / source:** Description and fixed success toast do not reflect available controls or the returned lifecycle status. [frontend/src/components/matter/MatterEditors.tsx:149](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/frontend/src/components/matter/MatterEditors.tsx:149>); [frontend/src/components/matter/MatterEditors.tsx:166](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/frontend/src/components/matter/MatterEditors.tsx:166>).
- **Proposed fix:** Show current user as default lead; expose an authorized Change action if supported. Use Created—pending conflict clearance versus Opened according to persisted status.
- **Dependencies:** Lead eligibility policy and conflict/intake settings.
- **Verification:** Visible wording matches available actions and stored status; the created matter opens with a clear permitted next step.

## F10 — Showcase content still mixes transaction and dispute templates (P2)

- **Workflow:** Demo data / substantive relevance.
- **Reproduce:** Open Acme Series B Overview: deadlines are Hearing of the application, including numbered repetitions. Open the offtake closing checklist sample: it lists share subscription, share certificates and investor counsel.
- **Evidence:** [images/09-mobile-matter.png](images/09-mobile-matter.png), [images/12-document-sample-3.png](images/12-document-sample-3.png), [document-experiments.json](evidence/document-experiments.json).
- **Cause / source:** Generic deadline and document-pack reuse is not sufficiently constrained by the matter story. Typography has improved; substantive coherence still needs review. [scripts/seed_dummy_firm.py:294](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/scripts/seed_dummy_firm.py:294>).
- **Proposed fix:** Use matter-specific manifests and type-specific document/deadline packs, with lawyer review of the selected showcase set.
- **Dependencies:** Approved showcase stories and ownership of substantive review.
- **Verification:** Every showcase deadline, party, document kind, amount and date is consistent with its matter; intentional exceptions have a documented reason.

## F11 — Every seeded matter has type General (P2)

- **Workflow:** Demo classification / templates and filters.
- **Reproduce:** Read the baseline matter_type aggregation: all 70 Harbour and all 187 Aster matters are General, despite four practices and diverse transaction/dispute titles.
- **Evidence:** [baseline-followups.json](evidence/baseline-followups.json).
- **Cause / source:** The dummy-firm creation payload supplies practice and template but omits matter_type; create_matter defaults it to General. [scripts/seed_dummy_firm.py:316](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/scripts/seed_dummy_firm.py:316>); [app/firm/matters.py:193](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/app/firm/matters.py:193>).
- **Proposed fix:** Specify matter type in manifests and seed payloads; preview a reviewed backfill keyed by immutable matter IDs, preserving legitimate General matters.
- **Dependencies:** Canonical taxonomy from F05; approval for any existing-data backfill.
- **Verification:** Showcase matters have meaningful types that drive appropriate folders and fields; unmapped records are reported instead of guessed.

## F12 — Parser internals are returned as user-facing processing errors (P2)

- **Workflow:** Document upload / recovery.
- **Reproduce:** Upload a ZIP-signature .docx with malformed OOXML; run its batch. It persists failed with indexed=0, but errors include a python-docx relationship exception string.
- **Evidence:** [followup-experiments.json](evidence/followup-experiments.json).
- **Cause / source:** The batch catch block persists str(exc) directly and returns it through the upload API. [app/ingest/upload_batch.py:500](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/app/ingest/upload_batch.py:500>).
- **Proposed fix:** Return a stable public error code, professional explanation and retry/download guidance; keep internal exception details in correlated restricted logs.
- **Dependencies:** Error taxonomy and UI mapping.
- **Verification:** A corrupt file clearly fails without a document being represented as indexed; API/UI contain no parser implementation details; support can correlate the failure.

## F13 — Directional related-matter edges lose their direction (P2)

- **Workflow:** Related Matters.
- **Reproduce:** POST from higher-ID B to A with relation appeal_of. The stored pair is sorted A,B, and GET /related on both A and B reports appeal_of for the other side.
- **Evidence:** [related-and-auth.json](evidence/related-and-auth.json).
- **Cause / source:** The link service sorts endpoints for pair uniqueness without preserving subject/object orientation or an inverse relation. [app/firm/matters.py:738](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/app/firm/matters.py:738>); [app/api/routers/matters.py:277](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/app/api/routers/matters.py:277>).
- **Proposed fix:** Store direction explicitly for asymmetric relation types; retain canonical undirected pairs only for symmetric types. Render inverse labels when viewing the target.
- **Dependencies:** Migration review of existing directional edges; mark ambiguous old links for review.
- **Verification:** B shows Appeal of A and A shows Appealed in B; ordering of IDs never changes the meaning; ACL checks still apply to both ends.

## F14 — Legacy fixtures prevent the backend suite acting as a release gate (P2)

- **Workflow:** Test infrastructure / multi-firm regression.
- **Reproduce:** Run the five recorded backend files against the correct firm context. Fixed CLI-00901 is absent; MEM-00011 is a records manager rather than admin; a firm lookup test expects FIRM-00001.
- **Evidence:** [pytest-baseline.log](evidence/pytest-baseline.log), [pytest-context-adapted.log](evidence/pytest-context-adapted.log).
- **Cause / source:** Tests encode an obsolete single-firm seed. Rebinding two constants outside the source removes many setup failures, but two negative assertions still use a now-authorized administrator. [tests/test_password_mfa.py:16](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/tests/test_password_mfa.py:16>); [tests/test_roles_and_access.py:17](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/tests/test_roles_and_access.py:17>).
- **Proposed fix:** Discover fixtures by role/capability and firm, create isolated records, and use independent actors for negative tests. Preserve the failing baseline until reviewed.
- **Dependencies:** Selected release branch and frozen fixture version.
- **Verification:** Original suites pass unchanged in execution after fixture remediation; no security test silently changes the intended authorization assertion.

## F15 — Embedding failure can be hidden behind completed upload status (P1)

- **Workflow:** Document processing / semantic retrieval.
- **Reproduce:** In a disposable process, inject an exception only into embed_pending_chunks while processing a valid new text file. Inspect run response and persisted chunk embeddings.
- **Evidence:** [embedding-failure-experiment.json](evidence/embedding-failure-experiment.json).
- **Cause / source:** Embedding errors are caught and logged after indexed_docs is populated; batch completion counts parsing/index writes but not the failed semantic stage. [app/ingest/upload_batch.py:518](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/app/ingest/upload_batch.py:518>).
- **Proposed fix:** Represent extraction, lexical indexing, embedding and preview as distinct persisted stages. Expose partial search readiness, retry failures durably and avoid promising complete processing.
- **Dependencies:** Job state model; worker retry policy; product definition of searchable.
- **Verification:** Injected embedding outage reports semantic indexing pending/failed, preserves original and lexical search, and retries successfully without duplicating documents.

## F16 — A network error is also labeled Not found in navigation (P3)

- **Workflow:** Matter failure state / navigation.
- **Reproduce:** Abort the matter-detail request and wait through query retries. Main content offers Could not load this view / Try again, while the breadcrumb says Not found.
- **Evidence:** [images/15-network-error-after-retries.png](images/15-network-error-after-retries.png), [failure-ui-experiments.json](evidence/failure-ui-experiments.json).
- **Cause / source:** Navigation fallback conflates unavailable detail data with a missing resource. Retry itself is available and reload recovery succeeded. [frontend/src/pages/MatterDetailPage.tsx:62](</Users/shoaibmobassir/Desktop/Experiments/Legal_Maal /DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval/frontend/src/pages/MatterDetailPage.tsx:62>).
- **Proposed fix:** Keep a neutral Matter breadcrumb during transport failures; reserve not-found wording for the actual inaccessible/not-found response.
- **Dependencies:** Shared breadcrumb error-state review.
- **Verification:** Network outage shows temporary-unavailability wording throughout; 404 remains nondisclosing; Try again recovers the actual record.

## Hypotheses and enhancements, not confirmed defects

| Item | Evidence needed before treating it as a defect |
|---|---|
| Restricted client identity leakage | Outsider search returned the Acme client entry but no restricted matter or document. Establish whether client identity itself is confidential under the firm's wall policy. |
| DOCX footnote/header omissions in retrieval | The extractor does not explicitly traverse notes or headers; the eight samples had no footnote parts. A representative footnote corpus must be exercised. |
| Converter fidelity against Microsoft Word | Eight PDFs looked structurally plausible and preserved source tables/headers. There were no Word-exported gold PDFs, so no pixel-fidelity claim is justified. |
| Missing historical ingestion paths | 4,805 historical ingest_items paths were unavailable, while all 4,805 current document originals existed. Establish retention/retry semantics before calling this lost originals. |
| Production queue recovery, concurrent uploads, very large files | Not load-tested or crash-tested in this run. Existing code and earlier plans are not operational proof. |
| Onboarding, live email/Drive/SharePoint integrations | No external accounts were connected. Availability and scope need a separate integration environment. |
| Four-step creation wizard | A design option, not a measured improvement. Recommend a short progressive form and compare task completion before adding steps. |
| More prominent shortcut help | Existing contextual dialog, ?, Cmd+K and Ctrl+K worked in tested contexts. A shortcut rewrite is not supported by these results. |

## Explicit non-defects / improvements verified

Duplicate lookup labels were rejected after case/space normalization. There were no empty matters or exact duplicate document titles in the baseline. Current originals were available. Original DOCX preview is already paginated through conversion, and a conversion error does not silently substitute extracted text. Removal already has a confirmation. Firm administration alone did not open the tested restricted matter.
