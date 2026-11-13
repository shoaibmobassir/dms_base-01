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
- [ ] Full suite vs baseline
- [ ] Live check with real keys: OpenRouter bge-m3 dims, NVIDIA parse on a real PDF
- [ ] Live HTTP check: two firms, two models, one local server
- [ ] Supabase project (owner) → provision roles, migrate, verify pgvector/search_path
- [ ] Server: client stack up, Caddy site, DNS (owner go-ahead), first admin, smoke test
- [ ] Main stack: ship the migration + Caddy mount in the next normal release (additive)

## Log

- 2026-11-13: Analysis done; owner decisions recorded above. Built the feature on the release line. Private test
  cluster: PG17 `var/pg-emb` :55511, template `emb_tpl_base` (a copy of `ctx_clean_tpl`). Baseline =
  release code on the same template. Waiting on keys (`seceret_pre/client-ai.env`) and the Supabase project.
