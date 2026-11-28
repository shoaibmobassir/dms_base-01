# Plan 39 — Per-firm embedding models and a client stack on Supabase

Branch `feat/firm-embedding-profiles` (worktree `.claude/worktrees/firm-embeddings`), from the deployed release line
`7691d7f7`.

## Goal

1. Firms in one deployment can use different embedding models. Firm A stays on MiniLM (384), Firm B uses BGE-M3
   (1024). Questions are always compared with vectors made by the same model.
2. A new client gets its own stack:
   - its data (Postgres) lives in its own Supabase project;
   - it embeds with BGE-M3 through OpenRouter;
   - it reads PDFs and scans with NVIDIA's document parsing model.
   The stack runs on the existing production server, beside the main one.

## Decisions (owner, 2026-11-13)

- Client deployment: its own stack (not per-firm DB routing inside one app).
- Models: hosted APIs. OpenRouter serves `baai/bge-m3`, and NVIDIA build serves the parse model. The owner has keys
  for both.
- Database: a new Supabase project for the client.
- Host: the same EC2 server, as a second Compose stack.

## Design

| Piece | What |
|---|---|
| `firms.embedding_profile` | `minilm-384` (default) or `bge-m3-1024`; CHECK-constrained |
| Vector columns | 384: `chunks.embedding`, `matter_profiles.embedding` (unchanged). 1024: `chunks.embedding_1024`, `matter_profiles.embedding_1024` + partial HNSW |
| `app/embeddings/profiles.py` | registry; `current_profile()` from the firm context (30 s cache); `embedder_for()`; `column()` (whitelisted names only) |
| `app/embeddings/remote.py` | OpenAI-style `/embeddings` client (OpenRouter / NVIDIA / NIM by base URL): batching, retries on 429/5xx, length check, model-keyed cache |
| Embedding cache | key now includes the model (two firms, same words, different vectors) |
| Write paths | upload worker (`pending.embed_pending_chunks`, per chunk firm), editor saves (vector reuse by text, per firm's column), JSON ingest API, matter profiles, `scripts/embed.py` |
| Read paths | engine v2 vector + similar-matter channels, semantic search, Ask passages, context/MCP search, research local provider, matter resolver, precedents tool, batch review |
| Switch a firm | `scripts/firm_embedding_profile.py set`: fill new column → rebuild matter profiles → flip → wait out cache → sweep late uploads. Old vectors kept (instant switch back) |
| New firms | `create_firm` uses `DEFAULT_EMBEDDING_PROFILE` |
| PDF parsing | `PDF_PARSER=nvidia`: each page rendered (PDFium, 150 dpi), sent to `nvidia/nemotron-parse` (`markdown_no_bbox`), 4 pages in flight. Failed page keeps its text layer; OCR only for pages still empty. PNG/JPEG uploads too |
| Production check | refuses a hosted default profile without `EMBEDDING_API_KEY`, `PDF_PARSER=nvidia` without `NVIDIA_API_KEY` |
| Client stack | `deploy/client/`: compose with `client-*` service names (no DNS clash on the shared network), Supabase session pooler, shares Gotenberg/ClamAV; Caddy imports `deploy/sites/*.caddy`; `release_client.sh` builds `precentis-api:<slug>-<rev>` in its own src dir |

Not changed: keyword search, the cross-encoder reranker (works on text, not vectors), and the experimental
`embedding_ctx` evidence channel (eval-only, no app callers).

## Checklist

- [x] Migration `20261113a_firm_embedding_profiles.sql`
- [x] Profiles registry, remote embedder, model-keyed cache
- [x] All read and write paths per firm
- [x] Switch script, per-firm `embed.py` and `build_matter_profiles.py`
- [x] NVIDIA page parser + fallback
- [x] Tests `tests/test_firm_embedding_profiles.py` (18)
- [x] Full suite vs baseline (no regressions; 2 known environment failures)
- [x] Live check with real keys: OpenRouter bge-m3 = 1024; nemotron-3.5-parse 53/53 pages in 15 s (3 keys)
- [x] Live HTTP check: two firms, two models (local, then production)
- [~] Supabase project: not needed — owner chose a firm inside app.precentis.com (2026-11-13)
- [x] Vinvere Legal = FIRM-00003 on app.precentis.com (bge-m3-1024, pdf_parser nvidia); admin MEM-00085; smoke test passed
- [x] Shipped e0881abc to production 2026-11-13 (e2e 20/20); main Caddy/compose unchanged
- [ ] Rest of the client's Drive (Google refuses anonymous downloads after ~1,000 files): owner downloads in a browser
- [ ] Calibrate BGE-M3 thresholds on Vinvere's real questions

## Log

- 2026-11-13: Analysis done; owner decisions recorded above. Built the feature on the release line. Private test
  cluster: PG17 `var/pg-emb` :55511, template `emb_tpl_base` (a copy of `ctx_clean_tpl`). Baseline =
  release code on the same template. Waiting on keys (`seceret_pre/client-ai.env`) and the Supabase project.
- 2026-11-13 (later): Owner chose Vinvere Legal as a firm inside app.precentis.com (not a separate stack), the parse
  model nemotron-3.5-parse (NVIDIA retrieval API, multipart; tagged blocks → text) with three keys taking turns.
  Added firms.pdf_parser (only a firm that chose NVIDIA sends pages there) and SIGN_IN_FALLBACK_FIRM=FIRM-00002 (a
  second active firm would otherwise refuse personal-address sign-ins). Fixed: PDFium page rendering is not
  thread-safe (crash, exit 133) → rendered one at a time. Search and Ask read matter documents only, so
  `scripts/import_folder.py` files each case folder as an open matter under the client "Office backup (imported)".
  Deployed e0881abc; Vinvere = FIRM-00003, BGE-M3 + NVIDIA; Aster Rowe unchanged (MiniLM, text). Drive: 689 of 6,659
  wanted files fetched before Google refused further anonymous downloads; those 683 importable are queued
  (matter MTR-2026-10041 "Miscellaneous — general"). Keys: server secrets embedding_api_key / nvidia_api_key
  (uid 10001, 0400). Owner credentials for Vinvere: seceret_pre/vinvere-access.md.
- 2026-11-13 (evening): Uploads made non-blocking organisation-wide (upload center + tray, 1e5750c8, e2e 20/20).
  Worker --concurrency 3 with thread 1 reserved for priority (small, person-sized) batches; INGEST_STALE_MINUTES=5 on
  the server (heartbeat 30 s). `deploy/set_ai_keys.sh <env file>` swaps OpenRouter/NVIDIA keys (secret files, restart).
  Google allowed downloads again after ~40 min; `/opt/precentis/import/tools/vinvere_runner.sh` (log
  /opt/precentis/import/runner.log) fetches in rounds (stops a round after 25 refusals, waits 30 min, max 12 rounds,
  stops under 8 GB free) and imports after each round.
- 2026-11-14: Personal papers excluded (owner): scripts/exclude_documents.py deleted 20 documents / 26 paths (IDs,
  certificates, voter roll, bills, enrolment) incl. 4 phone scans found by text markers; pattern
  var/personal_regex.txt also stops the downloader and the import. NVIDIA pacer (38 RPM/key). Worker concurrency 5
  (INGEST_CONCURRENCY in .env.compose). Full suite 2370 passed, 2 env failures (production_guard; a context test that
  passes alone); e2e upload specs (matter dialog, workbench) pass. Released 98ba37d6 (20/20) and fast-forwarded
  mvp-v1 and release/2026-11-12-editor to it. Re-run exclude_documents --id-markers once the import finishes.
- 2026-11-14 (later): Vinvere admin is now ali@precentis.com (MEM-00085, name Ali), new password in
  seceret_pre/vinvere-access.md; firm setting auth.second_factor=email (codes via Supabase Auth /otp + /verify;
  link return also works); "Forgot your password?" emails a code. Released 32340e8f, then db630f78 (20/20);
  release branches fast-forwarded. Production e2e in Chrome: password → "Check your email" → code (fresh one from
  Supabase admin generate_link) → signed in to Vinvere. Reset blocked: Supabase built-in sender hit its ~2/hour cap
  (429) — needs custom SMTP in Supabase. Runner now up to 96 rounds (Google lets ~200-300 files through per round).
