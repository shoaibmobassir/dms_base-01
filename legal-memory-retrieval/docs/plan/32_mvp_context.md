# 32 — MVP context: multi-firm DMS + agent context layer

Branch `mvp-context` (worktree `.claude/worktrees/mvp-context`), cut from `mvp-v1-impl` d85fed7 on 2026-10-23. Private database `legal_memory_ctx`. The text below is the plan approved on 2026-10-23.


## Context

Precentis is positioned as **legal context infrastructure for AI agents**. A lawyer sees an ordinary DMS. An agent sees an API that answers four questions: which context to use, why it is relevant, whether the agent may use it, and where the evidence came from. The first wedge is institutional memory.

The branches have drifted:
- `mvp-v1` dropped multi-firm on 22 Oct (1c61e2c).
- `mvp-v1-impl` (d85fed7, Azure-only) still has firms, Postgres row-level security, password + TOTP and per-firm SSO. It also has email (mail filing, mailboxes, Nango hub, Outlook/Word add-ins) and SCIM.
- The Plan 27 UX rounds and the Harbour seed are on `plan-27-round5`.
- The second dummy firm, **Aster Rowe Legal LLP**, exists only as uncommitted files in the `dummy-firm-dataset` worktree.

The user wants to ship:
- PDF/DOCX DMS only, with no email for now.
- Separate auth and data isolation per firm (Harbour + Aster Rowe).
- A clean seam where email, iManage and NetDocuments can plug in later as sources.
- Plain-language queries over the index.

Decisions taken (user, 23 Oct 2026):
- **Branch:** `mvp-context`, cut from `mvp-v1-impl` at d85fed7.
- **Firm auth:** password + TOTP **and** per-firm SSO.
- **Assistant, drafting, tabular review, Word editor:** code stays, switches stay off.
- **Agent layer:** build the full Context API + MCP v2 now.

Ground rules (from memory):
- Work in a new worktree `.claude/worktrees/mvp-context`. Never edit the main checkout. Other sessions are live.
- Test on a **private DB** `legal_memory_ctx`, created empty and migrated. Never migrate the shared `legal_memory`.
- Run tests with `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1`.
- Don't run Playwright and pytest at the same time.
- Use a private API port (8040/8043), not :8013.
- Migrations stay additive. Never delete an applied migration file; drop tables in a new migration.
- `docs/` needs `git add -f`.
- No new dependencies are planned. If one becomes necessary, audit its licence first.
- Nothing is taken from Mike (AGPL clean-room).

---

## Phase 0 — Branch and baseline
1. `git worktree add .claude/worktrees/mvp-context -b mvp-context d85fed7`.
2. Merge `plan-27-round5` (Plan 27 UX fixes + Harbour seed). The dry run shows only `static/` build files conflicting: take either side, then `npm run build` regenerates them.
3. Copy the Aster Rowe files from the `dummy-firm-dataset` worktree, uncommitted there: `scripts/{seed_aster_rowe,aster_rowe_content,aster_rowe_docs,aster_rowe_check}.py`, `evals/aster_rowe_gold.jsonl`, plus the `seed_dummy_firm.py` and `28_dummy_firm.md` edits. Commit them as their own commit.
4. Create `legal_memory_ctx`, then run `migrate.py`, `provision_roles.py --dev`, and `create_firm.py` for Harbour and for Aster Rowe. Record the baseline pytest failures before changing anything.
5. Write `docs/plan/32_mvp_context.md`: this plan plus a §Log updated per phase.

## Phase 1 — Remove email, Nango hub, SCIM and add-ins (DMS-only surface)

**Cut the five places where core code imports `app.mail` first.** Without this, deleting `app/mail` breaks upload and document detail:
- `app/ingest/upload_batch.py:34, 349-352, 505-521`: remove the mail-filing branch from `process_upload_batch`.
- `app/api/documents.py:293`: drop `doc["email"]`.
- `app/ingest/extractors/dispatch.py` and `office.py:174-229`: drop `.eml`/`.msg` handling.
- `app/ingest/upload_policy.py:28,40`: refuse `.msg`/`.eml` with a clear message ("email filing is not available yet").
- `app/feed.py:109-171`: remove the `emails`/`mail_inbox` joins.

**Delete:**
- **Backend:** `app/mail/`, `app/connectors/` (Nango hub, mailboxes, catalog), `app/addin.py`, `app/scim.py`; routers `mail.py`, `connectors.py`, `addin.py`, `scim.py`, `word_router.py` handoff parts; matter email endpoints `matters.py:170-198`; the `email` kind in `search.py`; `mailboxes.start()` in `main.py:78-80`; the mail-connection lookups in `auth/public_firm.py`; `ADDIN_PATHS`/`_addin_session` in `auth/deps.py`; the `/handoff` and `/addin/logout` routes in `auth_router.py`; the `nango_*`, `microsoft_*`, `mail_*` and `feature_mail_sync` settings in `config.py`, and the `mail_sync` entry in `surface.py`; the `scim` key scope in `auth/keys.py`.
- **Frontend:** `api/mail.ts`, `api/connectors.ts`, `MatterEmails.tsx` (also remove its `EmailCard` use in `DocumentWorkspace.tsx:23`), `FilingInbox.tsx`, `components/connectors/*`, the Email tab in `MatterDetailPage.tsx`, the email kind in `SearchPage.tsx`, the email bits in `UploadFlow.tsx`/`uploads.ts`, the `FilingInboxNotice` in `DocumentsPage.tsx`, `public/addin/*`, `word-*.html`, `office-addins/`.
- **Tests and scripts:** `test_email_*`, `msg_builder.py`, `test_mail_connectors.py`, `test_connector_hub.py`, `test_outlook_addin.py`, `test_word_addin.py`, `test_word_handoff.py`, `test_scim.py`, the email cases in `test_more_file_types.py`/`test_route_guards.py`, the e2e specs `mvp-email.spec.ts`/`mvp-integrations.spec.ts`, `scripts/{nango_setup,addin_manifest,word_manifest}.py`, the Nango service in docker-compose.
- **Database:** new migration `20261024a_drop_email_connectors.sql`, which runs `DROP TABLE IF EXISTS` on `emails`, `mail_inbox`, `mail_connections`, `mail_folder_links`, `mail_synced_messages`, `integration_consents`, `connector_connections`, `connector_imports` and the SCIM tables, and drops `matters.filing_token`. Old migration files stay because the ledger records them.

**Seeds:** add `--skip-emails` to `seed_aster_rowe.py` and `seed_dummy_firm.py` and default it to on (the `/api/mail/...` routes are gone).

## Phase 2 — Per-firm auth hardening (already on the base; verify and finish)
- Keep the base's design: `firms`, `firm_domains`, row-level security keyed on `app.firm_id` (`20261016d_rls.sql`), `app/db/firm_context.py`, and `connect(scope)` with `APP_DATABASE_URL`/`AUTH_DATABASE_URL`. Also keep password + TOTP (`auth/local.py`, `totp.py`), per-firm SSO (`firm_idp`, `auth/oidc.py`), managed keys (`auth/keys.py`) and the Plan 26 org admin pages.
- Sign-in finds the firm from the email domain (`auth/public_firm.py`), so a Harbour user can never get an Aster Rowe session.
- **Production refuses to start without row-level security:** when `AUTH_ENABLED=true` and more than one firm exists, startup fails unless `APP_DATABASE_URL`/`AUTH_DATABASE_URL` are set. Today this check only logs (`_warn_if_several_firms_without_rls` in `main.py`).
- **Agent keys:** extend the managed keys to a `service`/`agent` kind. Each key is bound to one firm and one acting member (the agent acts *as* someone and inherits that person's matter access and walls) and carries scopes `context:read` and `mcp`.
- **Tests:** `test_firms_rls.py` stays green, plus new cross-firm cases. Each must return a 404 rather than reveal that the item exists:
  - an Aster Rowe key searching for Harbour content;
  - an Aster Rowe member using Context API search, MCP or Ask.

## Phase 3 — Source-agnostic item model (the seam for email / iManage / NetDocuments)
- **One integration seam:** keep `app/sources/connectors/base.py` (`DocumentConnector` protocol, `sync_engine`, `process.py`). It replaces the deleted Nango `Adapter`.
- **Source registry:** add `app/sources/registry.py`, which maps a `source_kind` (`upload`, `editor`, `import`; later `email`, `imanage`, `netdocuments`) to its connector plus its extractor. Uploads register as the built-in source, so the upload path and future connectors share `process.py`.
- **Migration `20261024b_context_items.sql`:**
  - On `documents`: add `source_kind`, `source_system`, `source_ref` and `source_url`. Backfill from `provider`/`document_versions.source`.
  - Add `authority` (`draft|final|executed|superseded|reference`), computed by trigger from `version_status` and the version group. A document is `superseded` when a newer final or executed member of its group exists.
  - On `chunks`: add `source_kind`, so channel filters need no join.
  - Add view `context_items` (firm-scoped, row-level security inherited). It is the single row shape agents read; email threads later add a `UNION` branch with no API change.
  - Add `firm_id` + row-level security to every new table/column per the `test_firms_rls` catalogue.
- **Later extension:** an email source becomes a new `source_kind`, plus an extractor, plus a `context_items` branch. iManage/NetDocuments become a `DocumentConnector` implementation. The API and permission model do not change.

## Phase 4 — Natural-language indexing and query
- **`app/context/nl_filters.py`:** turns plain language into the existing `app/search_query.py` operators (`client:`, `matter:`, `type:`, `after:`/`before:`, `author:`, `status:`). It works in two passes:
  1. Rules: dates and relative dates via `app.clock`; doc types from `documents/profile.py`. Firm lookups match client names, matter names and people by trigram/exact name inside the caller's firm only.
  2. An optional LLM pass through the existing Azure gateway (`app/llm/chat_gateway.py`, JSON mode), used only when the rules leave the query unparsed.

  The output is `{filters, residual_text, explanation}`.
- **Wiring:**
  - The Documents search box and `SearchPage` show the parsed filters as removable chips.
  - `engine_v2.retrieve_async` takes the parsed filters so `_channel_metadata` applies them.
  - **Ask the Firm screen stays exactly as it is** (standing instruction). It can use the filters internally.
- **Indexing:** keep the current pipeline (`process_upload_batch` → `create_version` → hierarchical chunks → `embed_pending_chunks`). Add `source_kind`, `authority` and doc type to the chunk metadata at write time.
- **Evaluation:** use the Harbour and Aster Rowe gold sets (`evals/dummy_firm_gold.jsonl`, `evals/aster_rowe_gold.jsonl`) plus ~40 new plain-language filter queries per firm. A/B the filter parser on vs off, reusing the `km_live_eval` approach (the old `retrieval_eval` dataset is stale). Record the decision in plan 32 §Log.

## Phase 5 — Context API + MCP v2 (agent-facing)
- **`app/context/service.py` → `find_context(member, query, scope, limit)`:**
  - Runs `nl_filters` → `retrieve_async` (hybrid + rerank, already firm- and permission-filtered in SQL via `app/api/acl.py`).
  - Returns `ContextItem`s with:
    - `item_id`, `source_kind`/`source_system`, `matter`, `client`, `title`, `version`, `authority`;
    - `relevance`: score plus the channels that matched (from `Provenance` in `retrieval/contracts.py`);
    - `evidence`: chunk text, page, section, version id;
    - `permitted_because`: one of matter team, named grant, firm-wide, project member or document owner, computed from the `permissions` row in `app/context/permits.py`;
    - `cautions`: superseded, draft, on legal hold, older than N years.
- **Withheld items are never described:** no titles and no counts. Walls must not leak that an item exists.
- **Routes (`app/api/routers/context.py`, flag `FEATURE_CONTEXT_API`):**
  - `POST /api/context/search`;
  - `GET /api/context/items/{id}`, which honours `_require_download` for full text;
  - `GET /api/context/items/{id}/why`.
  - Every call goes to the audit trail as `context.search`/`context.fetch`, with the agent key id.
- **MCP v2 (`app/api/routers/mcp.py`):** replace the `search` tool, which currently wraps the Documents list, with:
  - `search_context`: hybrid search with provenance;
  - `get_item`;
  - `explain_access`;
  - `list_matters`;
  - `get_matter_summary`, reusing the `app/chat/tools/firm_tools.py` functions.

  Keep `fetch`. Results come back as structured JSON content and as text.
- **IP record:** add the feature to `docs/legal/IP_ORIGIN_RECORD.md` as independent design (not Mike-derived).

## Phase 6 — Ship checks
- **Backend:** pytest twice: with `APP_DATABASE_URL`/`AUTH_DATABASE_URL` (row-level security) and without (single firm). Baseline failures only.
- **New test files:**
  - `test_context_api.py`: provenance, authority, `permitted_because`, no leak across walls or firms;
  - `test_nl_filters.py`;
  - `test_sources_registry.py`;
  - `test_mcp_v2.py`;
  - `test_no_email_surface.py`: email routes return 404, `.eml` uploads are refused, and the startup check refuses multi-firm without row-level security.
- **Live HTTP checks** (private server :8040 on `legal_memory_ctx`, both firms seeded):
  - sign in as Helena Voss (Harbour) and as an Aster Rowe partner, with password + TOTP;
  - upload a PDF and confirm it is indexed;
  - run a plain-language search and confirm the filter chips;
  - ask a question in Ask the Firm;
  - query the Context API with an agent key for each firm, and confirm the cross-firm query returns nothing;
  - run MCP `tools/list` and `search_context` with curl.
- **Browser:** `npm run build && npx playwright test --project=mvp` with `E2E_MVP_URL` on :8043. Run `--project=app` for the older suite, with the assistant switches on in its config.
- **Seed checks:** `dummy_firm_check.py`, then `aster_rowe_check.py`.
- **Handover:** update plan 32 §Log and the memory notes (new `mvp-context` memory; mark `mvp-dms-build`/`auth-orgs` as superseded). Ask the user before pointing `mvp-v1` at `mvp-context` or pushing.

## Critical files
- `legal-memory-retrieval/app/ingest/upload_batch.py`, `app/api/documents.py`, `app/ingest/extractors/{dispatch,office}.py`, `app/feed.py`: email cut points.
- `app/api/surface.py`, `app/api/main.py`, `app/config.py`, `app/auth/{deps,public_firm,keys}.py`, `app/api/routers/auth_router.py`.
- `app/sources/connectors/base.py`, new `app/sources/registry.py`.
- `app/retrieval/engine_v2.py`, `app/search_query.py`, `app/api/acl.py`, `app/retrieval/contracts.py`.
- New `app/context/{nl_filters,permits,service}.py`, new `app/api/routers/context.py`, `app/api/routers/mcp.py`.
- New migrations `20261024a_drop_email_connectors.sql`, `20261024b_context_items.sql`.
- `scripts/seed_aster_rowe.py`, `scripts/seed_dummy_firm.py`.
- Frontend: `MatterDetailPage.tsx`, `SearchPage.tsx`, `DocumentsPage.tsx`, `UploadFlow.tsx`, `api/uploads.ts`, `api/surface.ts`.

---

## Log

### 2026-10-23 — Phase 0
- Worktree `mvp-context` cut from d85fed7. Merged `plan-27-round5` (only built `static/` files conflicted; rebuilt later) — 1c3c750.
- Aster Rowe seed files copied from the uncommitted `dummy-firm-dataset` worktree — 8e8b3f0.
- Database `legal_memory_ctx` created, 81 migrations applied, `provision_roles.py --dev` run. Firms: FIRM-00001 Default, FIRM-00002 Harbour (`harbourchambers.int`), FIRM-00003 Aster Rowe (`asterrowe.example`).
- `.env` is a copy of mvp-impl's with `DATABASE_URL` and `OBJECT_STORE_ROOT=./var/ctx-object-store` changed and `APP_DATABASE_URL`/`AUTH_DATABASE_URL` added. Python comes from the mvp-impl venv (imports `app` from the current directory).

### 2026-10-23 — Phase 1 (email, Nango hub, SCIM, add-ins removed) and start of Phase 2
- Backend 61226c3, frontend ea63f37, seeds next. Live check on a private server (:8040): `/api/mail/*`, `/api/connectors/*`, `/api/addin/*`, `/scim/v2/*`, `/api/word/*`, `/api/matters/{id}/emails` all return 404; `/api/matters` still 200.
- `.eml`/`.msg` uploads are refused with "email files cannot be filed yet". `html_to_text` stays (generic helper).
- `app/scim.py` was split: team-to-role sync lives on in `app/access/team_roles.py` (Admin -> Teams uses it); the SCIM protocol, router and key scope are gone. `team_role_grants` table stays.
- Migration `20261024a_drop_email_connectors.sql` drops the email and connector tables and `matters.filing_token`. `20261024c_agent_key_scope.sql` allows the `context` key scope (the `api_keys_scopes_check` constraint listed scopes).
- Phase 2 so far: startup now **refuses to run** (RuntimeError) when sign-in is on, several firms exist and `APP_DATABASE_URL`/`AUTH_DATABASE_URL` are not both set (dev only logs). New key scope `context` = `/api/context/` + `/api/mcp`, acting as the key's holder (so walls and matter access apply unchanged). Personal keys, not a new account type: "a key acts as its holder and never as more".
- **Test databases (read this before running tests).** `legal_memory_ctx` holds the two dummy firms. For tests, `ctx_full_tpl` is a template cloned from the email session's `legal_memory_email` (3,117 documents) and migrated; `legal_memory_ctx_tpl` is a small CI-style one (`seed_ci_minimal.py` + `seed_demo.py`) on which the base code itself fails 86 tests, so it proves little. Runner: scratchpad `runsuite.sh <code-dir> <clone-name> <out>` with `TPL=ctx_full_tpl`; each run is on a fresh clone so leftovers cannot leak between runs.
- **Gate:** on `ctx_full_tpl` the branch has 6 failures, the same 6 as the untouched base code (1,507 passed, 0 new failures).

### 2026-10-23 — Phases 3, 4 and 5 (source model, plain-language filters, context API and MCP)
Commits 650fa07 (phase 3), 0356f01 (phase 4 query) and the phase 5 commit that follows this note.

**Phase 3 — one row shape for any source.** `20261024b_context_items.sql` adds `documents.source_kind/system/ref/url` and the
view `context_items` (`security_invoker`, so row-level security applies). `app/sources/registry.py` lists the kinds: upload,
corpus and connector are live; email, imanage and netdocuments are *planned* (named by the API, refused by `require_live`).
Authority is derived when read, never stored: executed, final, draft, superseded, reference, withdrawn, unspecified. It is read
from the current version's status first (that is what a person changes), then the document's.
Deviations from the plan: no `chunks.source_kind` column — the retrieval queries already join `documents`, so it would only
duplicate; authority is a view column, not a trigger.

**Phase 4 — plain words into filters.** `app/context/nl_filters.py` turns dates, document types, clients, matters, people,
file types and status words into the existing operators; the Documents list takes `natural=true` and the page shows each
reading as a chip with a remove button. Names come only from what the signed-in person may see (a walled client is not
recognised and not echoed). Quoted phrases are never reread. The model pass (`NL_FILTERS_LLM`, off) sees only the words and
the date. Names are read first, then dates, then kinds, so a year inside a matter's title stays part of the title.
Still to do from phase 4: the A/B on the gold sets (parser on vs off) and the same chips on the global Search page.

**Phase 5 — context API.** `POST /api/context/search`, `GET /api/context/items/{id}[?text=true]`, `.../why`, `/matters`,
`/matters/{m}/summary`, `/sources`; flag `FEATURE_CONTEXT_API` (default on). MCP tools `search_context`, `get_item`,
`explain_access`, `list_matters`, `get_matter_summary` return structured data plus a readable summary; `search` and `fetch`
stay because MCP clients expect those names (deviation: the plan said replace `search`). Keys with the `context` scope act as
their holder: matter teams, document privacy, walls and view-only apply unchanged. An unreadable item is a 404 identical to a
missing one; nothing says how many were left out. Audit: `context.search/fetch/explain`, `mcp.*`, each with `via_key`.
Relevance floor `MIN_SCORE = -5`: relevant passages score above 0, unrelated ones about -10 (measured), so a query with no
good answer returns no items.
Known limit: page, section and version are on only 616 of 36,808 legacy chunks (new uploads have them). The API returns them
when present and `null` otherwise; `scripts/migrate_version_chunks.py` is the backfill.

### 2026-10-23 — Phase 6: checks (what passed, what did not, what was not done)
**Backend tests** — `ctx_full_tpl` clone, full suite: 1,582 passed, 6 failed; the same 6 fail on the untouched code (listed in the
runner output `failing`). New tests: `test_context_api` (cross-firm and outsider contract, view-only, agent key, audit, MCP),
`test_nl_filters`, `test_sources_registry`, `test_no_email_surface` (removed routes 404, `.eml` refused, startup refuses several
firms without isolation logins), `test_api_keys` (context scope).

**Live over HTTP** (private servers, `legal_memory_ctx`, Harbour seeded in full: 70 matters, 1,317 documents, and 8 of Aster Rowe's
42 matters, 196 documents; all chunks embedded). Real password + authenticator-code sign-in as a partner in each firm: each lands
as their own person; one firm's password does not open the other's person; neither firm can open the other's matters (404);
an agent key per firm reaches only `/api/context` and `/api/mcp`; no item is ever returned to both firms; the other firm's item
answers exactly like a missing one; revoked keys are refused at once. Script: `live_check.py` (kept in the session scratchpad).
One miss on the way, mine: the first run found `legal_memory_ctx` had not had migrations `20261024b/c` applied (key creation
failed on the scopes constraint). Production is safe from this because the container runs `migrate.py` before the server starts.

**Browser** (`--project=mvp`, private server, shipped MVP defaults): the two new natural-search specs pass in Chrome (chips,
"Read as", removing a chip restores the list). The wider suite is 21 passed, 16 failed on a full-corpus clone. The same spec files
run against the untouched pre-removal code fail 22 of 22, and every one of my 16 is in that set, so none is caused by this work.
The specs also call the API with no named member, which dev sign-in refuses; `E2E_DEV_MEMBER=<admin id>` (new, opt-in in
`playwright.config.ts`) gives them a caller. The remaining failures were not diagnosed; they need a database seeded the way
the specs expect (`seed_demo.py` over the corpus), which I did not build.

**Plain words on/off** (`evals/context_natural_ab.py`, Aster Rowe gold, 9 usable questions of 242 because only 8 of its 42 matters
were seeded). First run: the reader lost the answer on one question. Cause: removing a quoted matter title left `' '?` behind and
the junk broke the keyword query. Fixed (`_clean`), test added. After the fix: supporting document in the top 5, 89% off vs 100%
on; answer in the evidence, 100% both; supporting document first, 56% vs 44% (one question); median 409 ms vs 235 ms.
Nine questions cannot settle it. The full A/B needs all 42 Aster Rowe matters (about 3 GB) and the Harbour set, which names no
member.

**Found, not mine, not fixed**
- `app/playbooks.sync_shipped` inserts rows outside the caller's firm and trips row-level security for any firm but the first
  (assistant playbooks; off in the MVP; the Harbour seed hit it only because the old recipe switched the assistant on).
- `scripts/dummy_firm_check.py` refuses any database not named `legal_memory_dummy` and has no override.
- Seeded Harbour documents are unclassified (`document_type` is "Uploaded" or "Email", status "Draft"), so type and status words
  in a question have nothing to match there; the API reports their authority honestly as `draft`.
- The `dummy-firm-dataset` session has uncommitted edits to `dummy_firm_docs.py` (taken over: `schedule_csv`), `dispatch.py`
  and `DocumentsPage.tsx`; merging that branch into this one will conflict in the last two.

**An error of mine, for the record.** Starting a server on :8070 failed because another session's server (the dummy-firm
worktree, `legal_memory_dummy`) already held the port, and I did not notice before pointing the Harbour seed and one probe
request at it. Effects there: two audit events re-applying Clara Dufour's unchanged roles and profile, and one probe member
(MEM-00110) with its role row. I removed the probe member and role row in one guarded transaction; the audit events remain,
because the trail is append-only. From then on every port was checked free and every listener's working directory confirmed
before sending it anything.

**Not done** (superseded by the follow-up entry below)
- Pushing, merging into `mvp-v1`, or pointing any branch at `mvp-context` (owner's call).
- Full Aster Rowe seed (3 GB); the full on/off comparison.

### 2026-10-23 — Follow-up: the open items

- `mvp-v1` repointed to `mvp-context` by the owner's instruction (local only, not pushed). The old tip 1c61e2c (single-firm
  drop) is kept as `backup/mvp-v1-before-context`.
- **Playbooks (fixed).** Shipped playbook ids were global but their rows per firm, and the sync cache was per process, so every firm
  after the first hit row-level security. Non-default firms now get ids suffixed with their firm number; the default firm keeps
  the plain ids. Test: `test_each_firm_gets_the_shipped_playbooks_without_colliding`. It needs a database whose `firm_id`
  defaults are `current_firm_id()` (any database migrated from scratch); the `ctx_full_tpl` copy of the email session's database
  still has the constant `'FIRM-00001'` default on 124 tables, so there the test fails (alongside the 6 baseline failures).
- **Global Search page.** It is a name match, not the filter pipeline, so it was not rewired. A search of three or more words now
  says "Read as filters in Documents" and the empty state teaches plain-words search there.
- **Legacy chunks.** Checked: only the old research-corpus database has chunks without version/page/section; `legal_memory_ctx`
  and every firm built through upload have them on all 3,208. Nothing to backfill for the MVP.
- **Legal-hold cautions (done).** The context API adds a `legal_hold` caution naming the hold (`app/context/search.py`).
- **Browser suite: 21 -> 34 of 37.** The 16 failures were of my own making in the harness: `E2E_DEV_MEMBER` put an `X-Member-Id` header
  on every browser request and overrode the persona each spec picks. Replaced by a server setting `DEV_DEFAULT_MEMBER` (dev only,
  loopback only, empty by default, listed as a production problem if set). Remaining 3 failures: `mvp-checkout` (send-version
  button enabled where disabled is expected), `mvp-matter-rules` x2 (a reader sees the matter "More" menu; the closed-matter
  read-only line is missing). They sit in screens the Plan 27 rounds reworked; not diagnosed further.
- **Backend suite** on a fresh clone of `ctx_full_tpl`: 1,607 passed, 7 failed, 9 skipped (the 6 baseline failures plus the template
  artefact above).
- Still not done: the full Aster Rowe seed (3 GB) and the full plain-words on/off comparison.

### 2026-10-23 — Consolidation: one MVP branch, the other features merged, tests green, full Aster Rowe comparison

**Branches and PRs.** `mvp-v1` is the one MVP branch (it carries `mvp-context`). The earlier single-firm `mvp-v1` line (1c61e2c) is recorded
as merged with the "ours" strategy (no file changes), so pushing is a fast-forward and nothing was force-pushed or deleted.
- PR #3 (`master` -> `all_feature_base`, 743 files): `master` was already an ancestor of this branch; closed as superseded.
- PR #2 (`dms_base-01` `frontend_2` -> `main`): differs from this code only by merge commits; closed as empty.
- PRs #5-#12 (the email stack): left open and untouched by decision. They are built on the old `mvp-v1`, so they will need a rebase onto
  the source seam (`32a_context_api.md` section 5) when email returns.
- `feature/document-workbench` (the only real unmerged non-email work, 4 commits of UX audit) merged. Conflicts: 25 source files + 39 built
  files. Rule: in the workbench and project screens the MVP side wins whole (projects and library stay switched off); in core
  document screens the MVP side wins too, with the audit's "Automatic" label for scan-made versions and "plain text opens as text"
  re-added. Backend: one `rename_document` that keeps the file extension behind both rename routes. The auto-merge had left
  duplicate definitions (found with an AST scan; no linter in the venv); removed.
- `precentis/new_frontend` (an early rewrite, conflicts in nearly every file): not merged. The other old `origin/*` branches carry only merge commits.

**Tests (clean template).** Backend: 1,624 passed, 0 failed, 4 skipped. Browser (`--project=mvp`): 37 of 37 pass.
- The 7 earlier failures were 5 template artefacts (email-session tables, stale `firm_id` defaults, stored setting overrides), 1 stale test
  (`wall_home_counts` compared a person with themselves), 1 brittle one (`wall_retrieval`: the wall held in every variant; the insider's
  single combined query was outranked by near-duplicate court documents; now three variants, wall asserted on all, insider on at least one).
- Skips unskipped: Acme-based tests find the SPA by matter and title instead of a hardcoded id; `seed_acme.py` now runs as the default
  firm (it failed under the row-level-security logins). Left skipping, correctly: single-admin guard, a picked document with no versions,
  the picture-of-text test (needs `tesseract` and a macOS font), source-sync (needs its own database).
- Browser: the 3 failures were spec problems: settings the spec depends on are now set by the spec; the reader's "More" menu holds
  "Open documents in tabs" for everyone (the spec checks that no changing action is in it); a race opening a second menu before the first closed.
  `test_every_document_has_a_unique_number` now checks per-firm counters (the old global sequence legitimately lags).
- Test template recipe: `ctx_clean_tpl` (a migrated copy with the email-only tables dropped, `firm_id` defaults set to `current_firm_id()`,
  stored setting overrides removed, Acme seeded under this worktree's object store). Clone it per run; never run two suites on one clone.

**Aster Rowe, 180 gold matters.** `seed_aster_rowe.py --gold-matters` seeds only the matters the gold questions ask about. Result in
`legal_memory_ctx`: 187 matters, 4,570 documents, 9,532 passages (all embedded), 0.16 GB uploaded, 0 bugs, no emails. Disk about 0.46 GB
(database 187 MB + object store 276 MB). No AI tokens: content is generated by a seeded script, the upload path has no model call, embeddings
are the local MiniLM on CPU. (Earlier notes said "3 GB": that was the script's budget cap; the generator defines 266 matters, and "42" was its random seed.)

**Plain words versus typed filters, all 181 retrieval questions** (`evals/context_natural_ab.py`, k = 5):

| Ranking of the passages | Supporting document in top 5 | Supporting document first |
|---|---|---|
| Typed filters only (baseline) | 91.7% | 72.4% |
| Plain words read; ranked on the words the filters left (shipped) | 98.9% | 54.1% |
| Plain words read; ranked on the whole question | 91.7% | 72.4% |
| Both readings, scores averaged | 94.5% | 69.1% |

The answer is in the returned evidence for 100% of questions in every variant. Decision: keep the shipped ranking. The context API hands an agent several
items, so recall in the top 5 matters more than the first place; the cost is real (about 18 points on "first"), and a person reading a single
ordered list may prefer the baseline order. Not claimed: any speed gain (the baseline pass runs first and carries the model warm-up).
The averaged ranking is the compromise if the first place matters more; revisit with a larger or human-judged set.
