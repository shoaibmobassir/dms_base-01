# Plan 38 — running record

What is done, what remains, the evidence, and material risks. Newest first. Branch `p38/3-assistant-flow` (worktree
`.claude/worktrees/beyond-mike`); nothing pushed or deployed. Private test database `legal_memory_p38`.

## 2026-11-11 — technical similarity follow-up; independent gate still open

- A source comparison found **2,334 exactly matching characters across four consecutive safety-prompt sections**, in
  the production prompt and evaluation baseline. Earlier 82% was a shingle score for a larger literal. The 11 tool
  hits are fragments across five descriptions and one parameter description; exact details and source hashes are in
  [the technical review](legal/MIKE_SIMILARITY_TECHNICAL_REVIEW_2026-11-11.md).
- The comparison also identifies structural review leads in citation parsing, quote verification and nonce-fencing.
  The fresh mechanical screen is [here](legal/similarity_scan_2026-11-11.md). It is not a comprehensive clearance.
- The technical reviewer had previously inspected Mike source, so this work is **not the required independent review**
  and the reviewer is not eligible to be the unexposed writer. A separate [writer brief](legal/CLEAN_ROOM_WRITER_BRIEF_2026-11-11.md)
  prepares the prompt/tool-text handoff without exposing matched wording. Independent review, actual unexposed writing,
  counsel and the user's no-release gate all remain outstanding. No application source was rewritten in this follow-up.
- New review, brief and scan files are local and ignored by the existing `docs/` rule. If the owner later chooses to
  commit them, add these three explicit paths with `git add -f`; otherwise a commit of this running record would link
  to files that are not included. They have not been staged, committed, pushed or deployed.

## 2026-11-07 — owner brief (broad authority; no push/deploy)

### 1. The six remaining test failures — proven environmental

- Isolated environment: a native PostgreSQL 17.11 cluster in session scratch (port 55499, the Mac's clock: database and
  app clocks agree to the second), restored from `legal_memory_p38`; the worktree's `.venv` linked to the project
  environment (git-ignored). Docker could not be used: its CLI stopped responding, and its VM clock is ~2 days slow.
- Result: **2,297 passed, 0 failed, 11 skipped** (full suite, 11 min). The 5 clock tests (audit view ×2, follow feed
  ×2, records disposal) pass when the clocks agree; the demo guard passes when the checkout has its own `.venv`.
- Fixed on the way (`deb30c9`, earlier): two-clock faults in sessions and the desktop sign-in door, the dev persona
  list's firm, the Word ticket route's public-route record. Remaining risk: the shared Docker VM clock is still slow
  (owner: restart Docker Desktop when no session needs the shared database).

### 2. Redis → Valkey — decided and prepared, not switched on any server

- Valkey 9.1.3 pinned (`valkey/valkey:9.1.3-alpine3.24`) in both compose files; production on a new `valkeydata`
  volume, `redisdata` kept for rollback. Plan, evidence and rollback: `deploy/VALKEY_MIGRATION.md`.
- Evidence (native Valkey 9.1.3 built from source, native Redis 8.4.0): `scripts/kv_compat_check.py` (Precentis's own
  throttle, caches, invalidation, queue; each checked on the server) 10/10 on both; persistence across restart (1,002
  keys, queue order, TTLs) kept; throughput and latency the same within noise; rollback rehearsal kept Redis's data.
- Found: the dev `docker-compose.yml` had not parsed since `61226c3` (a pasted second copy of the services, including
  the removed Nango ones); repaired, and `tests/test_compose_files.py` now guards both files (MinIO out of production,
  no `latest` tags, Valkey pinned with its own volume). The app's deprecated `setex` calls now use `set(..., ex=)`.
- Not done: the container image itself and a production-architecture soak (Docker unavailable here).

### 3. Dependency audit and the production image

- Found: the production image installed **no OCR programs**, so scanned PDFs got no text in production (logged at
  info level only). Fixed: pages render with PDFium (`app/ingest/page_image.py`, pypdfium2, Apache-2.0 OR
  BSD-3-Clause) instead of GPL Poppler, and the image installs Tesseract (Apache-2.0) with `eng` and `hin` (the firm
  default); PDF OCR now uses the firm's languages like picture OCR. `tests/test_scanned_pdf_ocr.py` (3) reads a
  scanned two-page filing and locates words for highlights.
- Found: `requirements.lock` lacked python-pptx, Pillow and XlsxWriter (decks would fail in production). The lock is
  regenerated with the recorded `uv pip compile` command: only these and pypdfium2 were added; no pin moved.
- Audit regenerated: 98 Python + 269 shipped frontend packages, 0 strong-copyleft or unknown; weak copyleft psycopg
  (LGPL, owner-approved) and certifi/tqdm (MPL). ClamAV recorded under the owner's 2026-11-08 authorisation with its
  obligations; legal review before release. No legal clearance is claimed.
- Not done: running the audit and generating `THIRD_PARTY_NOTICES.txt` **inside the built production image** (Docker
  unavailable; 24 packages lack licence texts here).
- Images pinned to exact versions, each the version its floating tag pointed to on 2026-11-08 (Docker Hub digests):
  `caddy:2.11.9`, `gotenberg/gotenberg:8.40.0`, `clamav/clamav:1.5.4`, `pgvector/pgvector:0.8.7-pg16`; the compose
  test now requires an exact version for every production image. Before the next deploy, check the server's running
  pgvector (`SELECT extversion FROM pg_extension WHERE extname = 'vector'`): if older than 0.8.7, the pull upgrades the
  extension (`ALTER EXTENSION vector UPDATE` after a backup).

### 4. MinIO and the Mike similarity review

- MinIO: development only; `tests/test_compose_files.py` fails if it appears in the production compose file.
- `scripts/similarity_scan.py`: a mechanical screen for the independent reviewer (prose literals by 8-word sequences,
  shared multi-word identifiers). Its report shows only Precentis text and reference file paths.
- **Material finding, stopped for human review** (details in `docs/legal/IP_ORIGIN_RECORD.md`): the screen flagged 11
  string fragments in `app/chat/tools/schema.py` and a system-prompt block at 82%; all from `1e346f44` (2026-09-21).
  *Corrected 2026-11-11:* the 11 are fragments across five tool descriptions and one parameter description, not 11 whole
  descriptions; the prompt overlap is four sections exactly equal (2,334 characters), also in the evaluation baseline.
  See the 2026-11-11 entry above. The person who rewrites them must not
  have seen the matching text (the author of this record has). Needs: an independent reviewer, a separate writer, and
  counsel. 670 shared multi-word identifiers are listed for the reviewer; most are ordinary programming names.

### 5. Product work and evaluation gates

- Playbook lawyer review (plan 38, 5.6): `playbook_reviews` (migration `20261108a`, RLS); a lawyer who did not save the
  version approves it or requests changes (with a note); an edit shows "changed since review"; the Assistant is told
  whether the version it follows was approved and says so when relying on unreviewed positions; `playbook_used`
  carries `lawyer_approved`; review panel and list badge in the workbench. Tests `test_playbook_reviews.py` (3) and 42
  related pass; schema drift clean; checked in Chrome as a lawyer (unreviewed → Approve → "Approved · Helena Voss
  (version 1)", list badge). **Not done:** the lawyer-written playbook content itself.
- Model capacity, measured: the DeepSeek-V4-Flash deployment allows **125,000 tokens and 125 requests per minute**
  (response headers). A web-research question uses about 90,000–170,000 tokens over ~100 s (5.5M tokens over 64
  requests by the eval member), with single rounds of 40–60k, and the quote checker shares the quota. The 12-question
  web gate needs **≥ 250,000 tokens/minute** (or a separate verifier deployment), or questions spaced a minute apart.

### 6. Exposed web-research keys

- Done: the only file copy (session scratch `webkeys.env`) and the script that read it are deleted. A search of the
  repository, every worktree, shell history and shell snapshots found no other copy (file names checked, contents not
  printed). The keys remain in two Claude Code session logs (this session and the platform session), which are not
  edited; rotation makes them worthless.
- Rotate (owner, needs the accounts): Firecrawl dashboard → API Keys → revoke the exposed key, create a new one;
  LangSearch dashboard → API Keys → same.
- Install the replacements only through the secret store: on the server, `deploy/secrets/firecrawl_api_key` and
  `deploy/secrets/langsearch_api_key` (one value per file, chmod 600; mounted read-only at `SECRETS_DIR`; `secrets/` is
  git-ignored). `deploy/env.production.example` documents this by name only. For local evaluation, export them in the
  shell for that run only; do not write them to files.
