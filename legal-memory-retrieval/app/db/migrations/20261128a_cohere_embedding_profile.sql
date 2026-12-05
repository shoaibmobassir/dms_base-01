-- Cohere Embed v5 Pro (2048-d) as a firm embedding profile, stored as halfvec(2048) (pgvector >= 0.7).
-- Additive: MiniLM and BGE-M3 columns are untouched. In production the columns and the partial HNSW indexes were
-- created and backfilled before this migration (scripts/migrate_cohere_embeddings.py), so every step is IF NOT EXISTS
-- and keeps those names. Elsewhere the columns are empty, so building the indexes is immediate.
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS embedding_cohere halfvec(2048);
ALTER TABLE matter_profiles ADD COLUMN IF NOT EXISTS embedding_cohere halfvec(2048);

CREATE INDEX IF NOT EXISTS idx_chunks_embedding_cohere_hnsw ON chunks
    USING hnsw (embedding_cohere halfvec_cosine_ops) WITH (m = 16, ef_construction = 64)
    WHERE embedding_cohere IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_matter_profiles_embedding_cohere_hnsw ON matter_profiles
    USING hnsw (embedding_cohere halfvec_cosine_ops) WITH (m = 16, ef_construction = 64)
    WHERE embedding_cohere IS NOT NULL;

ALTER TABLE firms DROP CONSTRAINT IF EXISTS firms_embedding_profile_check;
ALTER TABLE firms ADD CONSTRAINT firms_embedding_profile_check
    CHECK (embedding_profile IN ('minilm-384', 'bge-m3-1024', 'cohere-v5-2048'));
