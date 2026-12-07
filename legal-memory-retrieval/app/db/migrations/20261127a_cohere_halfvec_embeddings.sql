-- Additive Cohere Embed v5 Pro (2048-d) columns stored as halfvec(2048).
-- Requires pgvector >= 0.7.0. Existing MiniLM vector(384) columns are untouched.
-- Partial HNSW indexes are built CONCURRENTLY after backfill (see scripts/migrate_cohere_embeddings.py).

ALTER TABLE chunks
    ADD COLUMN IF NOT EXISTS embedding_cohere halfvec(2048);

ALTER TABLE matter_profiles
    ADD COLUMN IF NOT EXISTS embedding_cohere halfvec(2048);
