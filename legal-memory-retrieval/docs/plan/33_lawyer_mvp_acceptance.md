# Plan 33 — Lawyer MVP acceptance: test every feature, fix the data, durable ingestion

Started 2026-10-24 on worktree `mvp-context` (branch `mvp-context` = `mvp-v1` a0f55e9 + uncommitted work below).
Supersedes the loose `MVP_ACCEPTANCE_PLAN.md` Codex left at the package root (its content is folded in here).

Goal: a lawyer at either demo firm signs in, finds real-looking matters full of properly drafted documents, and can do
every everyday DMS task — file, profile, tag, version, preview, search, share, audit, hold — without hitting a dead end.
Then: a firm can be onboarded and its documents ingested from SharePoint by cloud workers that keep running when the
browser is closed.

## 1. How to test (isolated — never the demo DB)

- Clone: `CREATE DATABASE lawyer_audit_33 TEMPLATE legal_memory_ctx`; object store copied (APFS clone) to
  `var/audit33-object-store` and every `file://` URI in the clone repointed there, so nothing touches demo files.
- Dev server (browser specs, personas): port 8133, `AUTH_ENABLED=false DEV_DEFAULT_MEMBER=MEM-00011 FIRM_SETTING_DEFAULTS=""`
  plus the three database URLs for the clone.
- Sign-in server: port 8134, `AUTH_ENABLED=true PUBLIC_BASE_URL=http://127.0.0.1:8134`.
- Browser: export the three database URLs too (the teardown cleans the database it is given), then
  `E2E_MVP_URL=http://127.0.0.1:8133 E2E_DEV_MEMBER=<a firm administrator, e.g. MEM-00002> npx playwright test --project=mvp`.
  `E2E_DEV_MEMBER` must be an administrator: every spec's setup reads `/api/admin/users`.
- Rebuild the bundle (`npm run build`) before any browser run; specs test what `static/` serves, not `src/`.

## 2. Review of the Codex changes (2026-10-24)

What Codex changed, all uncommitted in this worktree: a Tags section with Add/Manage on document Details; Word/PDF
previews no longer fall back silently to extracted text when conversion fails (an explicit error says the page-accurate
preview is unavailable and how to proceed); an MVP Playwright fixture that names the API caller without overriding each
browser persona; specs made firm-aware (template ids looked up, not hard-coded); three new specs (tags, filing from
inside a matter, Word rendition + failure); `scripts/write_demo_firm_logins.py` (verified private logins sheet) and
`scripts/audit_demo_quality.py` (read-only data gate).

Verdict: sound direction, but it did not pass as left.
- The served bundle did not contain the two UI changes (the "rebuilt, 40/40" claim was not reproducible: `static/`
  matched the committed bundle). Rebuilt → tag spec passes.
- The Word spec picked "the first single-role partner" and "a .docx in the latest 100": both are polluted by earlier
  runs (spec-created partners sit only on test matters; test uploads sort first). Fixed: oldest numbers first, and the
  first seeded partner who can actually open a Word file.
- `scripts/e2e_cleanup.py` (Playwright global teardown) ran only in `settings.default_firm_id` = the empty placeholder
  `FIRM-00001`, so on a two-firm database row-level security hid every test row and it reported "0 matters" while 54
  were left behind; the next run's conflict check then matched old `E2E-TMP Otherside … Ltd` names and failed. Fixed:
  cleans each firm in its own context.
- Codex's summary lists `docs/plan/33_lawyer_mvp_acceptance.md` and `33_lawyer_mvp_release_audit.md`; neither existed.
- Result after fixes: **MVP browser project 40/40**, teardown removes what the run created.
- Tags now appear twice on a document (Codex's Details section and the older "Tags" button under "Where it lives") — F6.

## 3. Findings — lawyer's walkthrough (Helena Voss, Harbour partner; screenshots in the session scratchpad)

Severity: **S1** blocks a demo or misleads a lawyer · **S2** a lawyer works around it · **S3** polish.

| # | Sev | Finding | Fix |
|---|---|---|---|
| F1 | S1 | Seed documents are not legal documents. A "Statement of claim" is one page of note lines ("Opposing party: the opposing party.", "Claim amount: 3200000 USD."): no court heading, parties, numbered paragraphs, prayer, statement of truth or signature. `docx_bytes()` writes a heading plus loose paragraphs; no page setup, styles, numbering, headers/footers, tables. The preview renders these faithfully — the files themselves are the problem. | New generator (§5) |
| F2 | S1 | Documents do not fit their matter: statements of claim on a Series B financing, a clinical trial agreement and "teaching materials"; employment agreements and board resolutions inside an SIAC arbitration. `matter_document_pack` cycles one list of kinds for every matter. | Per-matter-type packs (§5) |
| F3 | S1 | Every document is listed twice in a matter (Opinion letter ×2, Board resolution ×2, "Affidavit of J. Novak" and "… (14)"). | Generator; dedupe gate |
| F4 | S1 | All 6,083 documents are `Draft`, v1, authored by the lead; most are "Not classified yet"; a letter to opposing counsel is classed "Email". No PDFs; Harbour is DOCX-only. | Statuses, versions, classes, authors, PDFs (§5) |
| F5 | S1 | 10 matters are empty (8 Harbour, 2 Aster, all Pending intake). The product refuses documents until a matter is Open. | Decision D1 |
| F6 | S2 | Tags: two controls on one document (Details "Add tags" and the "Tags" button below "Where it lives"). | Keep one (Details) |
| F7 | S1 | The Harbour demo login (`test.manager@…`) sits on no matter team: it signs in to 2 matters / 73 documents. Harbour has no firm-open matters (68 team-only, 2 restricted), so any partner sees only matters they are staffed on. | Demo personas + access mix (§5, D3) |
| F8 | S2 | Dispute matters with no opposing party; generic "Facts" ("Matter opened for X concerning Y"); deadlines named "Case management conference (5)/(10)/(15)". | Matter specs (§5) |
| F9 | S3 | Harbour member email `nina.sørensen@harbourchambers.int` is not deliverable (non-ASCII local part). | ASCII emails in seed |
| F10 | S2 | First view of a Word file waits for conversion; renditions are cached on the API host's disk only. | Pre-render at ingest (§6) |

Verified working (no change needed): password + authenticator sign-in for both firms; a request with only an
`X-Member-Id` header is refused (401) when sign-in is on; another member's header inside a session gives nothing; each
firm sees only its own data; TOTP codes cannot be replayed within their window; page-accurate Word preview via
Gotenberg; filing from inside a matter; adding/removing a tag; profile edit; bulk class; conflict check → open; walls;
holds and two-person disposal; share links; templates; roles; natural-language search chips (all in the 40 specs).

## 4. Feature test matrix (every feature, as a lawyer)

For each row: the persona(s), where it is in the UI, which fields exist, how to add a missing field, and the check
(UI result, API value, audit event, cleanup). Status: ✅ verified · ⏳ to test · ❌ broken.

| Area | Feature / question a lawyer asks | Where | Status |
|---|---|---|---|
| Sign-in | Password + code, wrong code, lock-out, sign out, other firm's account refused | /ui/login | ✅ (API) ⏳ (UI) |
| Clients | Create (name, aliases, industry, HQ, contacts, group, custom fields), conflict check first, near-duplicate warning, merge | Clients → New | ⏳ |
| Matters | New matter: client, lead/team, practice, type, parties, forum, template folders, access, custom fields; Pending → conflict → Open; close/reopen; hold | Matters → New | ✅ partly |
| Matter fields | Which fields exist; how an admin adds one (Admin → Fields) and the lawyer fills it | Matter → Details | ✅ (spec) |
| Filing | Add documents from the matter (button + folder), drag-drop, zip with folders, duplicate detection, failure/retry, large file resume, closed tab | Matter → Add documents | ✅ single file ⏳ rest |
| Document profile | Class, status, date, author, firm fields; bulk edit; missing lookup value → Admin adds it | Document → Details | ✅ |
| Tags | Add, remove, search by tag, reader cannot tag | Document → Details | ✅ add/remove ⏳ search, reader |
| Preview | Page-accurate Word/PDF/PowerPoint/Excel; numbering, headers/footers, tables, footnotes, page breaks; failure message + download | Document → Pages | ✅ mechanism ❌ content (F1) |
| Versions | Check out/in, new version with note, compare, restore, history | Document → History | ⏳ |
| Related | Link documents, "show elsewhere", copy | Document → Details | ⏳ |
| Search | Keyword, filters, natural words → chips, number lookup, saved searches | Documents / ⌘K | ✅ |
| Ask the Firm | Grounded answer with citations to the right version/page; abstains outside access | Ask | ⏳ (needs Azure key) |
| Sharing | Link with expiry, revoke, outside upload request | Document / Matter → Access | ✅ |
| Access | Team/open/restricted, view-only readers, walls, screens (two-person lift), access report | Matter → Access | ✅ |
| Records | Legal hold, retention, two-person disposal | Admin / Matter | ✅ |
| Audit | Who opened/downloaded/changed what; export; tamper check | Admin → Audit | ⏳ |
| Deadlines | Add, missed, calendar | Matter → Deadlines | ⏳ |
| Notes / Timeline / Related | Add a note, timeline of events, related matters | Matter tabs | ⏳ |
| Updates | Follow a matter, bell | Updates | ✅ |
| Admin | Fields, pick-lists, templates, roles, settings, import CSV | Admin | ✅ partly |
| Roles | Partner / associate / paralegal / read-only / risk / records: each sees and can do the right things | all | ⏳ |

The ⏳ rows are run as one scripted pass per persona after the data rebuild (§7 step 4), so they test realistic data.

## 5. Demo dataset specification (both firms; rebuilt, no empty matters)

Principles: every file reads like something a lawyer would recognise from practice; every matter has a coherent story;
no test-named records; idempotent seed; never delete existing records silently.

- **Documents per matter type.**
  Litigation/arbitration: engagement letter, claim/request for arbitration, defence, reply, witness statements, expert
  report, procedural orders, hearing bundle index, chronology, correspondence, attendance notes.
  Financing/M&A: engagement letter, term sheet, SPA/subscription agreement (v1–v3, redlines), disclosure letter, board
  minutes and resolutions, cap table (.xlsx), closing checklist, CP satisfaction letter, executed PDF.
  Employment: contract, handbook extract, settlement agreement, grievance notes. Regulatory: application, regulator
  correspondence, compliance memo. Advisory: opinion memo, research note. Investigations: interview notes, document
  index (.csv), report.
- **Real structure.** A4 with firm margins; firm styles (body serif 12pt, numbered headings); multi-level clause
  numbering; defined terms in bold quotes; tables (parties, schedules, payments); header with matter reference and
  privilege marking; footer with page X of Y and document number; court/tribunal title blocks; recitals, operative
  clauses, schedules, execution/signature blocks; statements of truth; footnotes where natural. 2–10 pages each.
- **Life cycle.** Statuses Draft / For review / Final / Executed / Filed / Superseded in proportions a real matter
  shows; agreements with 2–3 versions and version notes; executed and filed documents also as PDF; authors from the
  matter team; dates spread along the matter timeline; classes and firm fields filled; a few tags.
- **Matters.** Opposing party, forum and claim for every dispute; specific facts and issues; deadlines named for real
  steps ("Statement of defence due", "Hearing on jurisdiction").
- **Access.** A realistic mix: most matters open to the firm, sensitive ones team-only, a few restricted, one wall.
- **Demo personas.** Per firm: a managing partner (administrator) staffed on ~15 matters, an associate, a paralegal, a
  risk/records person, a read-only member. All with ASCII emails, password + authenticator, recorded in the private
  logins file (`var/demo-firm-logins.md`, mode 0600, git-ignored; regenerated by `scripts/write_demo_firm_logins.py`).
- **Gate.** `scripts/audit_demo_quality.py --strict` extended: no empty matters (per D1), no duplicate titles in a
  matter, document kind allowed for matter type, status/version/type variety, every file renders to PDF, no test names.

## 6. Firm onboarding and ingestion (production design)

What exists: an upload queue in Postgres (`upload_batches`, claimed `FOR UPDATE SKIP LOCKED`, heartbeat, a stale batch
reclaimed after `INGEST_STALE_MINUTES`) and `python -m app.workers.ingest`; resumable upload sessions; per-firm sign-in
(password + MFA, per-firm OIDC); a source seam (`app/sources/`) with only a fake connector and a Redis-list queue with an
in-process fallback. Gaps: the default is `INGEST_MODE=inline` (work dies with the request); one worker owns a whole
batch (no parallelism inside a big import); no attempt count, backoff or dead letter; no SharePoint connector; renditions
are made on first view.

**Onboarding a firm.** (1) Firm created with its email domains; an administrator invited. (2) Sign-in: the firm's
Entra ID / Google via OIDC, password + authenticator as governed fallback; sessions, roles and audit bound to firm +
member. (3) Setup: practice areas, pick-lists, matter templates, roles; import clients and matters (CSV now, practice
management later). (4) Connect sources — separate from sign-in: an administrator grants Microsoft 365 access with
`Sites.Selected` (each site approved explicitly), chooses sites/libraries/folders and maps each to a client/matter;
anything ambiguous goes to a review queue. (5) First crawl, then delta sync; the admin watches progress on a page that
reads from the database.

**Pipeline.** Each file moves through stages, each a row in an `ingest_tasks` table: discovered → fetched (original
stored by SHA-256, immutable) → scanned (malware) → rendered (PDF rendition stored next to the original) → extracted
(text, OCR for scans) → profiled (matter, class, date, author, from source metadata and mapping) → versioned →
chunked + embedded → ACL applied → searchable. Idempotency key: source item id + source revision (or content hash), so
a retry or a re-sync never makes a second document.

**Workers.** Containers in the cloud (ECS/Fargate or Azure Container Apps), separate from the API, scaled on queue
depth. A worker claims one task with `FOR UPDATE SKIP LOCKED`, takes a lease (`lease_until`, renewed by heartbeat),
and on failure sets `next_attempt_at` with exponential backoff; after N attempts the task is dead-lettered with its
error for an administrator to replay. Fair share: claims rotate across firms, with a per-firm concurrency cap, so one
firm's 500,000-file migration does not stall another firm's single upload; per-provider rate budgets honour Graph's
`Retry-After`. Stage pools scale separately (conversion and OCR are CPU-heavy; embedding batches 64 chunks per call).
Postgres is the queue for the MVP (simple, transactional with the data); move to SQS/Service Bus only if throughput
demands it.

**Closing the tab changes nothing.** Browser uploads go in resumable chunks straight to object storage (pre-signed
URLs), then the API only records the batch. Everything after is worker-owned; the browser polls a status endpoint (or
receives server-sent events) built from the task rows, so any tab, or none, can show progress.

**Fast.** A single uploaded file is searchable in seconds: its tasks jump the bulk queue (priority lane). Renditions
made at ingest mean the first viewer sees pages immediately. Delta sync means only changed files are fetched.

**SharePoint specifics.** Graph `driveItem delta` per mapped drive, storing the delta link per drive; permission changes
re-checked on each sync and applied before results can show; deletes become a soft removal awaiting review; tokens
encrypted, rotated, revocable; consent, revocation and every sync audited.

**Go-live dependencies.** Object storage, managed Postgres with RLS roles and backups, worker deployment, Gotenberg
and OCR capacity, malware scanner, secrets manager, HTTPS, mail delivery, Microsoft app registration with admin
consent, monitoring (queue age, time-to-searchable, retries, dead letters, conversion failures), a replay runbook.

## 7. Order of work

1. ✅ Review Codex's changes; fix bundle, spec data-dependence and multi-firm teardown; 40/40.
2. ✅ Lawyer walkthrough, sign-in check, data audit (§3).
3. Product fixes that need no data: one Tags control (F6); then the ⏳ matrix rows that do not depend on data.
4. New document generator + per-type packs + statuses/versions/PDFs (F1–F4, F8); demo personas, ASCII emails, access
   mix (F7, F9); decision D1 for intake matters. Rebuild on a fresh clone, gate it, then (owner's go-ahead) replace
   `legal_memory_ctx`; regenerate the logins file.
5. Full matrix pass per persona on the rebuilt data; fix what fails, one item at a time, each with a spec.
6. Ingestion: `ingest_tasks` with leases/backoff/dead letter, per-firm fair claim, priority lane, pre-rendered PDFs,
   `INGEST_MODE=queue` by default outside tests; then the SharePoint connector against a Microsoft 365 developer tenant.

## 8. Decisions for the owner

- **D1 — intake matters.** Pending matters cannot hold documents today. Either allow intake documents (engagement
  letter, conflict memo) on a Pending matter, visible to the intake team only — what firms actually do — or seed no
  Pending matters in the demo.
- **D2 — replace the demo database.** Rebuild `legal_memory_ctx` from the new seed (old copy kept as a template) once
  the gate passes.
- **D3 — firm-open matters.** Make most Harbour matters open to the firm (sensitive ones team-only/restricted), as most
  firms run, so a partner sees the firm's work.

## Log

- 2026-10-24: Codex review (§2) — 3 fixes, 40/40. Walkthrough and data audit (§3). Plan written.
- 2026-10-24: Owner decisions — D1 allow intake documents on Pending matters (intake team only); D2 replace
  `legal_memory_ctx` after the gate, keeping the old one as a template; D3 most matters firm-open.
- 2026-10-24: F6 fixed (one Tags control, in Details). D1 needs no new product code: the firm setting
  `matters.pending_accepts_documents` already existed; the seeds switch it on and the Pending banner now says what the
  setting allows (it always said "after it opens").
- 2026-10-24: Document engine `scripts/legal_docs.py` (A4, firm styles, hanging-indent numbering, defined terms, tables,
  privilege header, "Page X of Y" footer, court/tribunal captions chosen by forum, cover + contents, execution blocks,
  statements of truth) and per-type packs `scripts/legal_packs.py` (Transaction / Litigation / Arbitration / Advisory by
  stage; class, status, author, date; versions with notes; PDF copies of executed/filed papers; tags). Rendered every
  builder through Gotenberg and reviewed the pages; fixed theme-font headings, footer/header tabs (the template's US
  Letter stops), fake contents page numbers, court captions on arbitral matters.
- 2026-10-24: Harbour seed on the packs; every dispute names an opponent; status suffixes removed from matter titles
  ("(closed)", "(on hold)" …); `nina.sørensen` → `nina.sorensen`; a closed/archived matter is reopened for filing using
  its current status (the stale created-as-Open status skipped it). Aster: fact pairs keep their exact values (gold) but
  are issued as the document that holds the fact ("Indemnity letter — … (execution version)"); gold titles come from the
  same `fact_document_name`; the "Working paper (n)" filler is gone. `audit_demo_quality.py --strict` now also fails on
  duplicate titles in a matter, unclassified documents, fewer than four statuses, no spreadsheet, undeliverable emails.
- 2026-10-24: Rebuild `lawyer_build_33` (fresh: migrate, roles, create_firm ×2, seeds through the API). Harbour: 70
  matters, 750 documents, 0 empty, statuses Final 385 / Draft 181 / Executed 131 / Filed 46 / Superseded 7, 110 PDF,
  31 xlsx, 71 documents with versions, 187 tags, access open 44 / team 24 / restricted 2, 0 seed errors.
- 2026-10-24: Ingestion (§6, first slice): migration `20261024d_ingest_resilience.sql` (`attempts`, `priority`);
  worker claims interactive uploads (≤ `INGEST_INTERACTIVE_FILES`) first, then the firm with the fewest running
  batches; heartbeat thread every `INGEST_HEARTBEAT_SECONDS` while a batch runs (a long file is no longer reclaimed
  mid-read); after `INGEST_MAX_ATTEMPTS` a batch that keeps killing its worker is held as failed with a reason (dead
  letter); `--concurrency N`; previews made at ingest (`INGEST_PRERENDER`) and the render cache moved into the object
  store (shared by every host; same folder on the local store); a version purge drops its cached previews through the
  store. Tests: 3 new (dead letter, priority, heartbeat); hardening, firm isolation, render, records, purge, checkout
  suites 97 passed.
- 2026-10-24: Final rebuild after a review of the first: a litigation-template matter before an arbitral forum gets the
  arbitration pack; a dispute with no opponent (investigation, advice) gets the advisory pack; invented opponents
  match the subject (word-bounded patterns; "support" no longer matches "port"). Aster: Pending matters get their
  intake documents (the loop still skipped `doc_count == 0`). `aster_rowe_check.py` / `dummy_firm_check.py` take
  `--force-db`; the Aster check no longer counts CSV registers as plain text; Harbour's floor is 600 (real papers,
  not padding). Results on the build: strict gate pass (both firms, 0 empty, 0 duplicates, 0 missing originals);
  Harbour check pass; Aster check pass (walls, restricted, cross-firm 404 both ways, no wall leak in search, 242 gold
  tasks); MVP browser project 40/40 on a clone of it; backend 1,626 passed / 1 failed / 4 skipped — the failure
  (`test_find_precedents_…`) fails identically on committed HEAD with the same template, so it predates this work.
  Final data: Harbour 70 matters / 741 documents; Aster Rowe 187 matters / 4,094 documents (Final 2,248, Superseded
  925, Executed 549, Draft 251, Filed 117; 313 PDF, 281 xlsx, 185 csv).
- 2026-10-24: D2 done. `legal_memory_ctx` → `legal_memory_ctx_pre33` (template), build → `legal_memory_ctx`; object
  stores swapped the same way (`var/ctx-object-store-pre33`) and file URIs rewritten in both. `var/demo-firm-logins.md`
  regenerated: 12 personas verified, and all 12 signed in over HTTP with password + code (Harbour 44–57 matters each,
  Aster 126–141). Seed account files from before are in `var/backup-20261024/`.
- 2026-10-25: Branch. This worktree was on `mvp-context`, the same commit (`a0f55e9`) as `mvp-v1`, the shippable MVP
  line of plan 32 (not the older single-firm `mvp-v1-impl`, not `email-workflows-phase1` in the main checkout). Moved
  onto `mvp-v1` itself; `mvp-context` is left where it was.
- 2026-10-25: Aster titles. Matter titles are descriptive and unique (`Atlas — bolt-on acquisition`), from per-kind
  subject lists (`SUBJECTS`) and real issues (`ISSUES`), not `(033)` counters; a second matter for the same client
  takes the next subject. Gold questions and the gold file come from the same titles. `--gold-matters` now derives its
  matters from `gold_tasks()`, not from the possibly stale gold file (a stale file seeded 2 of 187 matters).
- 2026-10-25: Version state. The product never moved a version's status: Executed documents held "draft" versions
  (and `context_items`, which reads the version's status first, called them drafts to agents), and every later
  version stayed "being worked on". New `app/documents/version_state.py`: the current version takes the state the
  document's status calls for (Final/Filed → final, Executed → executed, Superseded → superseded, Draft stays
  drafting), earlier drafts/finals become "replaced by a later version", an official mark is kept. Called when a
  status is saved, when an upload carries a status, and when a version is created. Migration
  `20261025a_version_state_follows_document.sql` fixes existing rows (applied to `legal_memory_ctx`). History screen
  shows the readable word; "executed" added. Tests: 2 new.
- 2026-10-25: Sign-in. Real login page driven in Chrome and in WebKit (Safari's engine): Chrome signed in, WebKit
  accepted the code and then said "Not signed in" — the session cookie carried `Secure` and Safari drops that on plain
  `http://localhost`. `SESSION_COOKIE_SECURE` is now automatic when unset (Secure unless the site's own address is
  plain-http localhost; true/false still force it; production checks the effective value). WebKit then signed in.
  Other causes of "login doesn't work": `.env` has `AUTH_ENABLED=false`, so plain `uvicorn` shows a person picker.
  New `scripts/run_demo.sh [port]` (sign-in on, refuses a busy port) and `scripts/demo_code.py "Clara Dufour"`
  (current 6-digit code); the logins file now says so. Origin check accepts `localhost` and `127.0.0.1` as typed.
  A code works once (replay protection): a second sign-in inside the same 30 seconds fails by design.
- 2026-10-25: Tags. `tag:closing` is a documents-search operator (case and `#` ignored, combines with the others,
  `-tag:` excludes); tag chips on Details link to it. Before, tags could only be filtered inside one matter.
- 2026-10-25: Role-by-role pass, `scripts/lawyer_acceptance_pass.py`, real sessions as partner, associate, paralegal,
  Risk, read-only and administrator at Harbour, partner and read-only at Aster: 50 checks over clients (conflict check,
  Risk decides, create, contact, note, edit, near-duplicate), matters (open, template folders, team-only), documents
  (file, profile, tag, search, PDF preview), versions (status follows document, one editor at a time, check-in,
  compare, restore), deadlines, audit (Risk reads and verifies; partner and read-only are refused), cross-firm
  access and Ask the Firm (answers with citations; another firm gets none of this firm's figures). All pass after
  fixing script slips; findings from it: a new client is *prospective* until Risk records a clear decision, and the
  matter's conflict check must name the opposing party too (both by design, both surprising through the API).
- 2026-10-25: Final rebuild and swap (second). Fresh `lawyer_build_33b` (Aster seeded twice because of the stale-gold
  issue above), gates: quality pass (Harbour 70 matters / 741 documents, Aster Rowe 187 / 4,064; 0 empty, 0
  duplicates, 0 missing originals), Harbour and Aster firm checks pass, backend 1,626 passed / 0 failed / 9 skipped,
  browser 40/40, role pass 50/50. Swapped in as `legal_memory_ctx`; the first rebuild is `legal_memory_ctx_build1`
  (+ `var/ctx-object-store-build1`, safe to drop), the original pre-plan-33 demo DB is still `legal_memory_ctx_pre33`.
  Logins regenerated (12 verified) and all signed in at `http://localhost:8140` through `scripts/run_demo.sh` in
  Chrome and WebKit. Rebuild recipe: fresh DB, `migrate.py`, `provision_roles.py --dev`, `create_firm.py` per firm,
  the two seeds through a server started with that firm as `DEFAULT_FIRM_ID` (Aster: `--gold-matters`).
- Open (2026-10-25): `test_find_precedents_…` depends on embedded matter data other suites leave behind (failed in one full run and on committed HEAD alone, passed in the next full run: 1,626 passed, 0 failed, 9 skipped; the clean
  template lacks it); `text_origin.py` / `page_words.py` read the render cache from the local folder (fine on the local
  store, not on S3); per-file ingest tasks (one row per file and stage), the SharePoint connector and the cloud worker
  deployment are the next ingestion slices; the role pass covers the API, not every screen per role (the 40 browser
  journeys cover the screens); Ask answers are not graded for correctness beyond the citation check.
