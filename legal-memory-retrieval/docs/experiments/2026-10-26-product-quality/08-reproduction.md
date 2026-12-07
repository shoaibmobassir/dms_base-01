# Reproduction, provenance and operational notes

## Source and environment

- Report directory: main checkout `legal-memory-retrieval/docs/experiments/2026-10-26-product-quality/`.
- Product source actually exercised: existing `DMS knowledge_base/.claude/worktrees/mvp-context/legal-memory-retrieval`, branch mvp-context, commit `9f7710b5c2dea153524e900e3622e240ea1caafe`.
- Snapshot database: `precentis_quality_exp_20261026`, taken from `legal_memory_ctx` before mutations.
- Isolated file store and temporary harnesses: `/tmp/precentis-quality-20261026/`.
- API: loopback 8150. Initial Vite: 8151. Corrected isolated Vite: 8153.
- Existing 8000, 8041, 5173 and 5174 services were not replaced or reconfigured.
- Chrome browser via the repository's installed Playwright; Poppler `pdftoppm`; existing project Python packages for parsing and metrics.
- No application build was run because the prebuild script deletes/replaces tracked static assets. Vite served current source directly.

The last cleanup record is [environment disposition](evidence/environment-disposition.json). Source integrity is [source-integrity.json](evidence/source-integrity.json). The temporary filesystem can be cleared by the OS later; result files, screenshots and the Markdown harness archive live in the report directory.

## Repeat the backend baseline

Use an isolated snapshot and define the three DSNs outside the report. Never substitute the original demo/production DSN. The request DSN must use the RLS-constrained application role, not the owner login. Credentials are intentionally omitted here.

```bash
export DATABASE_URL="$AUDIT_OWNER_DSN"
export APP_DATABASE_URL="$AUDIT_APP_DSN"
export AUTH_DATABASE_URL="$AUDIT_AUTH_DSN"
export DEFAULT_FIRM_ID=FIRM-00002
export TEST_FIRM=FIRM-00002
export TEST_DEFAULT_MEMBER=MEM-00002
export ENV=test AUTH_ENABLED=false DEV_DEFAULT_MEMBER=
export WARM_MODELS=0 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export OBJECT_STORE_ROOT=/tmp/precentis-quality-20261026/object-store
export REDIS_URL=redis://127.0.0.1:6380/15
export DB_POOL_MIN_SIZE=1 DB_POOL_MAX_SIZE=6
export AZURE_OPENAI_API_KEY= GEMINI_API_KEY= GROQ_API_KEY= OPENAI_API_KEY=
.venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/test_firm_config.py tests/test_roles_and_access.py \
  tests/test_matter_lifecycle.py tests/test_password_mfa.py tests/test_org_signin.py
```

The original result was 36 passed, 10 failed, 16 errors. Do not “repair” it by making admin APIs public or editing production roles to fit old IDs.

The follow-up used a temporary pytest plugin outside the repository. It rebound only the module constant ADMIN in test_password_mfa to MEM-00002 and CLIENT in test_roles_and_access to CLI-00002. It ran those two files with `-p fixture_context` and `PYTHONPATH` including the temporary directory. Result: 23 passed, 2 failed. The two remaining negative assertions still hard-code the actual administrator as the forbidden user. Their expected policy was separately tested with MEM-00016 and returned 403. This is disclosed fixture adaptation, not a clean baseline or a test-source fix.

## Repeat the existing browser suites

Use the same three isolated database DSNs and object-store environment for the shell launching Playwright: its teardown uses that environment. Start the isolated API and Vite beforehand. `E2E_MVP_URL` prevents Playwright from starting the default shared stacks.

```bash
export E2E_MVP_URL=http://127.0.0.1:8153
export E2E_DEV_MEMBER=MEM-00002
./node_modules/.bin/playwright test --project=mvp \
  e2e/mvp-matters.spec.ts e2e/mvp-documents.spec.ts e2e/mvp-roles.spec.ts \
  --output=/tmp/precentis-quality-20261026/playwright-results
```

Result: 7 passed in 32.8 seconds. No new application test file was added. Test records were cleaned from the snapshot only. No full-suite result is implied.

## Reproduce high-value defects independently

| Finding | Minimum experiment |
|---|---|
| F01 | Associate/senior-associate POST matter with valid active client → 403; partner same request → 201 |
| F02 | Partner creates with one extra team entry whose role is Lead; query persisted membership rows → two active leads |
| F03 | Get row_version; successful versioned PATCH; stale PATCH → 409; omit version → successful overwrite |
| F04 | Replay identical create payload → a second matter ID; production behavior should use an operation key |
| F05 | GET practice lookup before mutations → no values; create Corporate and corporate metadata variants → both stored |
| F06/F07 | Run existing DOCX extractor on the recorded sample IDs; compare XML body order and PDF physical page count |
| F09 | Submit New matter in browser; toast says opened but saved status is Pending; expand form to inspect lead selector absence |
| F12 | Create ZIP-signature DOCX with malformed OOXML, upload/run, inspect failed state and returned parser error |
| F13 | From higher-ID B, set appeal_of A; inspect both related lists and stored sorted edge |
| F15 | Patch only `embed_pending_chunks` in a disposable process to throw; process a valid new file; inspect completed status and two null chunk embeddings |

The full temporary experiment harnesses are archived as Markdown in [09-experiment-harnesses.md](09-experiment-harnesses.md). Their credential placeholders must be supplied explicitly for replay. They must only target disposable local data.

## Evidence interpretation

The 68 direct HTTP records are a sequence of experiments, not independent random samples or 68 passing assertions. The embedding fault-injection calls and document render calls are additional experiments. Duplicate/negative cases deliberately return errors. Local elapsed timings are not performance benchmarks.

Baseline SQL used read-only transactions against the snapshot; a later file-availability check used the original local source read-only. Repeated fixture/test changes happen only in the snapshot. RLS was tested with the application role; inspecting via the owner role was used only to measure actual persisted results.

The custom browser's “all matter tabs render” label covers Overview plus Documents, Timeline, Deadlines, People, Notes, Related and Access. It did not exercise an Arguments editing workflow. Its first network-failure check merely confirmed reload recovery; the separate twelve-second experiment establishes the actual error screen.

Unperformed work is explicitly listed in 01-experiments.md. Provider credentials were not needed or requested. Existing product code and tests are unchanged; do not mistake the proposed phases for completed remediation.
