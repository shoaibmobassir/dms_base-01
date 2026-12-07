# Experiment methods and measured results

## Baseline and isolation

The repository contains a main checkout and several older or newer worktrees. Source discovery, the existing plan 33 and the two-firm data identified `mvp-context` as the appropriate primary target. Its commit was `9f7710b5c2dea153524e900e3622e240ea1caafe`. The code graph was consulted before source exploration; the main graph contains only 38 Python files and was last updated 24 August 2026. The worktree graph was unavailable. Current files and behavior therefore take precedence.

A separate PostgreSQL database, `precentis_quality_exp_20261026`, was made from `legal_memory_ctx`. The source had no active database connections at copy time. All `file://` values in the snapshot's source/storage URI columns were repointed to a copied local store; missing historical input paths were repointed to an explicitly missing path inside that store. Current document files were copied rather than referenced for mutations. App and auth request roles were retained. No migration or seed script was applied to the original database.

**4,943 distinct existing files were copied.** Another 4,805 distinct unavailable paths were historical `ingest_items` inputs, not missing current document originals. All 4,805 current originals in the source existed. Do not conflate those counts. Details: [isolation record](evidence/isolation.json).

The API used port 8150, a request database role with RLS, an auth role, loopback-only development personas, ENV=test, and a separate Redis DB 15. Hosted provider environment keys were cleared; tests used synthetic text and fictional demo files. No Ask answer or live connector call was made. Because models and production services were not exercised, these experiments do not establish their quality, latency or deployment safety.

## Original-data checks

| Check | Harbour | Aster Rowe |
|---|---:|---:|
| Clients | 29 | 45 |
| Matters | 70 | 187 |
| Documents | 741 | 4,064 |
| Empty matters | 0 | 0 |
| Documents without classification | 0 | 0 |
| Missing current original file | 0 | 0 |
| Exact duplicate document titles in one matter | 0 | 0 |
| Noncanonical active lookup-label duplicates found | 0 | 0 |
| Practice-area lookup suggestions | 0 | 0 |
| Matter type General | 70 | 187 |

The practice-label check used trim, lowercasing and whitespace folding; it is not a multilingual Unicode-confusable audit. Orphan document→matter and membership→member counts were both zero. This does not test every schema relationship. See [baseline](evidence/baseline.json) and [follow-up aggregations](evidence/baseline-followups.json).

## Matter, access, taxonomy and concurrency

Raw evidence: [api-experiments.json](evidence/api-experiments.json).

| Experiment | HTTP | Observed result |
|---|---|---|
| anonymous matters | 401 | Name a member with the X-Member-Id header (development sign-in) |
| controlled vocabularies | 200 | Baseline practice_area has zero suggestions; other list values load. |
| accessible clients | 200 | Response recorded; see raw evidence and the associated workflow notes. |
| matter creation MEM-00014 | 403 | Requires the 'matters.create' permission |
| matter creation MEM-00016 | 403 | Requires the 'matters.create' permission |
| matter creation MEM-00020 | 403 | Requires the 'matters.create' permission |
| matter creation MEM-00022 | 403 | Requires the 'matters.create' permission |
| partner creates default-lead matter | 201 | Created; persisted creator Lead; status Pending. |
| created matter persisted default lead | 200 | Response recorded; see raw evidence and the associated workflow notes. |
| outsider cannot manage team | 404 | Matter not found or access denied |
| lead adds member | 200 | Response recorded; see raw evidence and the associated workflow notes. |
| new member cannot promote self | 403 | Requires manage access to this matter |
| self relation rejected | 422 | A matter cannot be related to itself |
| identical create retry | 201 | Defect F04: a distinct matter is created. |
| team entry can introduce second lead | 201 | Defect F02: two Leads are accepted and persisted. |
| persisted two-lead team | 200 | Defect F02: two Leads are accepted and persisted. |
| get row version | 200 | Response recorded; see raw evidence and the associated workflow notes. |
| first concurrent edit | 200 | Response recorded; see raw evidence and the associated workflow notes. |
| stale edit rejected | 409 | The matter changed since you loaded it; reload and try again |
| missing version edit | 200 | Defect F03: update succeeds without concurrency precondition. |
| restricted matter MEM-00004 | 200 | Response recorded; see raw evidence and the associated workflow notes. |
| restricted document MEM-00004 | 200 | Response recorded; see raw evidence and the associated workflow notes. |
| restricted original MEM-00004 | 200 | Response recorded; see raw evidence and the associated workflow notes. |
| restricted preview MEM-00004 | 200 | Response recorded; see raw evidence and the associated workflow notes. |
| restricted command search MEM-00004 | 200 | Search operates; results must be evaluated by accessible matter/document IDs, not HTTP status. |
| related matters MEM-00004 | 200 | Response recorded; see raw evidence and the associated workflow notes. |
| restricted matter MEM-00017 | 404 | Matter not found or access denied |
| restricted document MEM-00017 | 404 | Document not found or access denied |
| restricted original MEM-00017 | 404 | Document not found or access denied |
| restricted preview MEM-00017 | 404 | Document not found or access denied |
| restricted command search MEM-00017 | 200 | Inspect hit identities: outsider sees client identity only; restricted matter/document absent. Client-name confidentiality is a policy question. |
| related matters MEM-00017 | 404 | Matter not found or access denied |
| restricted matter MEM-00002 | 404 | Matter not found or access denied |
| restricted document MEM-00002 | 404 | Document not found or access denied |
| restricted original MEM-00002 | 404 | Document not found or access denied |
| restricted preview MEM-00002 | 404 | Document not found or access denied |
| restricted command search MEM-00002 | 200 | Search operates; results must be evaluated by accessible matter/document IDs, not HTTP status. |
| related matters MEM-00002 | 404 | Matter not found or access denied |
| cross-firm matter denied | 404 | Matter not found or access denied |
| cross-firm document denied | 404 | Document not found or access denied |
| cross-firm download denied | 404 | Document not found |
| cross-firm render denied | 404 | Document not found |
| cross-firm related creation denied | 404 | You need edit access to both matters to link them |
| lookup normalization qa_litigation | 201 | Canonical addition succeeds. |
| lookup normalization qa_litigation_duplicate | 409 | Expected duplicate rejection; case/outer whitespace normalized. |
| lookup normalization qa_litigation_upper | 409 | Expected duplicate rejection; case/outer whitespace normalized. |
| unauthorized lookup change | 403 | Requires the 'settings.manage' permission |

## Upload validation and successful indexing

Raw evidence: [upload-experiments.json](evidence/upload-experiments.json).

| Experiment | HTTP | Observed result |
|---|---|---|
| clean text plus corrupt Word batch | 400 | QA-corrupt.docx: content does not match its .docx extension |
| duplicate same content upload | 200 | status=pending |
| duplicate processing | 200 | status=completed / indexed=1 / skipped=0 / failed=0 |
| unsupported executable upload | 400 | QA-test.exe: file type .exe is not accepted |
| zero byte upload | 400 | QA-empty.txt: file is empty |
| read-only user upload | 403 | You can read this matter but not add documents to it. Ask its lead to add you to the team. |
| zip parent path upload | 400 | The zip holds no files that can be uploaded |
| indexed identifier search | 200 | Exact synthetic identifier returned the newly uploaded document. |

## Duplicate upload, parser failure and canonical values

Raw evidence: [followup-experiments.json](evidence/followup-experiments.json).

| Experiment | HTTP | Observed result |
|---|---|---|
| repeat successful upload same bytes | 200 | status=pending |
| repeat upload processing | 200 | status=completed / indexed=0 / skipped=1 / failed=0 |
| malformed OOXML batch | 200 | status=pending |
| malformed OOXML processing | 200 | status=failed / indexed=0 / skipped=0 / failed=1 |
| malformed OOXML final status | 200 | Response recorded; see raw evidence and the associated workflow notes. |
| practice value Corporate | 201 | Defect F05: distinct input spellings persist rather than resolving one canonical practice. |
| practice value corporate | 201 | Defect F05: distinct input spellings persist rather than resolving one canonical practice. |

## Relationships and independent negative auth checks

Raw evidence: [related-and-auth.json](evidence/related-and-auth.json).

| Experiment | HTTP | Observed result |
|---|---|---|
| higher-ID matter is appeal of lower-ID matter | 201 | Stored sorted endpoints lose the asserted subject/object direction (F13). |
| repeat related request | 201 | Upsert succeeds; no second edge, but omitted note is overwritten with blank. |
| related list original perspective | 200 | Defect F13: both perspectives use appeal_of; direction is not inverted. |
| related list appeal perspective | 200 | Defect F13: both perspectives use appeal_of; direction is not inverted. |
| associate password invite denied | 403 | Requires the 'users.manage' permission |
| associate MFA reset denied | 403 | Requires the 'users.manage' permission |

## Embedding-stage fault injection

[Raw result](evidence/embedding-failure-experiment.json). The experiment patched only `embed_pending_chunks` in a disposable Python process to raise a controlled exception, then used the existing HTTP upload/run handlers and the snapshot database.

| Observation | Result |
|---|---|
| Injected embedding function called | 1 time |
| Upload batch run | HTTP 200, status completed |
| Reported failed files | 0 |
| Persisted chunks | 2 |
| Persisted chunks without embeddings | 2 |

This is **F15**, a reproducible processing-status defect under an embedding outage. It does not mean the original file or lexical index was lost. A completed lexical stage must not stand in for a completed semantic stage without an explicit product distinction.

## Database isolation, independent of API checks

Using the non-owner `precentis_app` database role, the sequence of firm contexts was empty → Harbour → Aster → Harbour → empty. Document counts were respectively 0 → 741 → 4,064 → 741 → 0, with no other firm's rows returned. [Raw RLS results](evidence/rls-experiments.json).

Separate targeted API requests from Harbour to an Aster matter/document/download/render returned 404. The tests establish those paths and the selected database role; they are not proof for every export, connector, public share, retrieval channel or future endpoint.

## Browser checks and visual review

The custom browser pass made 11 assertions: partner creation form visible, ? opens help, Cmd+K opens search, Ctrl+K opens search, typing ? remains in the field, matter tabs render, document canvas exists, reload recovers after network failure, mobile root width fits 390 pixels, associate creation action absent, and restricted title absent for the outsider. Absence of the associate action confirms the current policy defect; it is not desired acceptance behavior. Tab rendering alone is not complete tab functionality.

[Browser results](evidence/browser-experiments.json). The script also saved diagnostic records such as control inventory and canvas count. Those records are not extra passing assertions.

The network experiment was repeated after waiting twelve seconds for retries. A visible error with Try again appeared and reload recovered. The breadcrumb incorrectly said Not found (F16). The initial two-second screenshot was merely loading and is not the failure evidence. A simulated 415 preview response produced an explicit page-accurate-preview-unavailable message, a download path and optional Text choice, with zero PDF canvases. [Failure states](evidence/failure-ui-experiments.json).

A real browser create saved a new matter and navigated to its URL. Its status was Pending, while the success toast said Matter opened (F09). Later screenshot [18](images/18-created-pending-detail.png) waits for persisted details rather than capturing the transition.

Initial Vite screenshots had fallback fonts and clipped icon words. Font requests returned 403 because this worktree shares dependencies through a symlink outside Vite's allowed directory. A temporary `/tmp` server configuration allowed the existing local dependency directory. Fonts then loaded; the usable screenshots were recaptured on port 8153. No application source changed. The original failure is retained in [font diagnostics](evidence/font-experiment.json), the [corrected environment](evidence/font-corrected-environment.json) and [the diagnostic screenshot](images/diagnostic-font-403-people.png). This environment artifact is not counted as a deployed product defect.

## Existing automated tests

| Run | Result | Interpretation |
|---|---|---|
| test_firm_config, test_roles_and_access, test_matter_lifecycle, test_password_mfa, test_org_signin | 36 passed / 10 failed / 16 errors | One failing practice-suggestions assertion is genuine. Other failures/setup errors expose fixed older client/member/firm assumptions. |
| Same role/auth test files with temporary runtime constant bindings ADMIN=MEM-00002 and CLIENT=CLI-00002 | 23 passed / 2 failed | Positive password, MFA, expiry/recovery and role behavior exercised. Two negative tests still hard-code MEM-00002, now the real admin; no app policy was relaxed. |
| Independent associate invitation and MFA-reset requests | 403 / 403 | Correct negative actor verifies the intended boundary separately. |
| mvp-documents, mvp-matters, mvp-roles | 7 passed | Real browser profile save, bulk class, add/remove tags, matter upload, rendition failure, conflict clearance/opening, role create/change/delete. |

[Unmodified backend log](evidence/pytest-baseline.log), [context-adapted follow-up log](evidence/pytest-context-adapted.log), [existing browser log](evidence/playwright-existing-suite.log). Test output is redacted where temporary password-reset links appeared. Existing browser teardown ran only against the snapshot and removed five E2E matters; experiment matters named EXP-QA remain for traceability. No broad all-green claim is made.

## Document experiments

The final read-only source recheck confirmed the original 70/187 matter counts, 741/4,064 document counts and zero missing current originals. [Original-data verification](evidence/original-data-verification.json). No changed, missing or new application source file was found among **1,628 compared files** across the main and audited worktrees. [Source-integrity verification](evidence/source-integrity.json).

Eight DOCX files were chosen deterministically: the first two accessible Harbour DOCX IDs per practice (Arbitration, Corporate, Disputes, Regulatory). This samples both structured legal work product and short notes. Each was inspected as OOXML, extracted through the current extractor, converted through the existing render endpoint, and measured with pypdf. Four first pages were rasterized with Poppler and visually inspected. Original-document preview and retrieval extraction were assessed separately.

| Document | Practice | Extracted pages | Rendered pages | Table before later body text |
|---|---|---:|---:|---|
| DOC-02B0BBFC58 — Witness statement of Priyanka Rao.docx | Arbitration | 1 | 2 | No |
| DOC-0746B33682 — Letter to client — advice.docx | Arbitration | 1 | 1 | No |
| DOC-02E9D806EA — Signing and closing checklist — offtake agreement negotiation.docx | Corporate | 1 | 1 | No |
| DOC-0404906D99 — Attendance note — instructions — Horizon Seed.docx | Corporate | 1 | 1 | Yes |
| DOC-03C44BCF89 — Attendance note — strategy call — Evergreen Climate.docx | Disputes | 1 | 1 | Yes |
| DOC-0E53796CC8 — Letter before claim — Crownstone Infrastructure v Halden Construction.docx | Disputes | 1 | 1 | No |
| DOC-028FC9AB85 — Engagement letter — Indigo Ports.docx | Regulatory | 1 | 3 | Yes |
| DOC-042574C1C4 — Application to the regulator — imbalance settlement challenge.docx | Regulatory | 1 | 1 | Yes |

All eight rendered PDFs use approximately A4 pages (595.3×841.9 pt). Source headers and footers were present in all eight. None had a footnote part; all eight had zero explicit OOXML numPr elements, although visible clause numbers can be typed into paragraph text. Do not mistake that count for absence of visible numbering. Four source documents had a table followed by later body paragraphs; the extractor moves all those tables to the end. [Raw document metrics](evidence/document-experiments.json).

The representative rendered witness statement and table checklist are readable and have coherent page furniture. This does not establish Word-identical pagination, legal sufficiency, or corpus-wide layout quality. The checklist's equity-financing entries within an offtake matter expose a content mismatch even when the renderer works.

## Coverage still outstanding

| Area | This run's limit / next evidence |
|---|---|
| Full seed rerun idempotency | Did not rerun either complete 4,805-document seed. Lookup and upload duplicate behavior were measured; full repeated seed counts remain a separate gate. |
| AI answer and relevance quality | Exact lexical search tested; no hosted-model answer evaluation, full hybrid-retrieval recall benchmark or multilingual/OCR benchmark. |
| Native PDF / scanned PDF / PPTX / XLSX fidelity | Existing PDFs/types counted; eight DOCX files converted. Need representative source-specific visual comparisons. |
| Crash and partial-stage recovery | Embedding outage and parser failure tested; worker kill, restart, lease expiry and interrupted resumable upload not exercised. |
| Every permission route | Targeted matter/document/search/related paths and firm RLS tested. Public sharing, every export variant, knowledge endpoints and connector retrieval require a dedicated matrix. |
| Browser accessibility | Contextual shortcuts and one mobile width tested. No screen-reader audit, contrast tool run, full keyboard-only form submission or multi-browser certification. |
| External integrations | No real Microsoft/Google/SMTP account, provider consent or remote sync tested. |
| Production performance | Local timings are diagnostic only; no throughput, p95 or cost claim. |
