-- Each firm chooses the model that turns its text into vectors (its embedding profile).
--
-- A vector column has one fixed length, so each length gets its own column: the 384-long columns stay where they
-- are, and the 1024-long model (BGE-M3) writes to new *_1024 columns. A firm reads and writes only the columns
-- of its own profile (app/embeddings/profiles.py). Changing a firm's profile means filling the new column first,
-- which scripts/firm_embedding_profile.py does before it switches the firm over.

ALTER TABLE firms ADD COLUMN IF NOT EXISTS embedding_profile TEXT NOT NULL DEFAULT 'minilm-384';
ALTER TABLE firms DROP CONSTRAINT IF EXISTS firms_embedding_profile_check;
ALTER TABLE firms ADD CONSTRAINT firms_embedding_profile_check
    CHECK (embedding_profile IN ('minilm-384', 'bge-m3-1024'));

ALTER TABLE chunks ADD COLUMN IF NOT EXISTS embedding_1024 vector(1024);
ALTER TABLE matter_profiles ADD COLUMN IF NOT EXISTS embedding_1024 vector(1024);

-- Only the rows that have a 1024 vector are indexed, so the index costs nothing for 384 firms.
CREATE INDEX IF NOT EXISTS idx_chunks_embedding_1024_hnsw
    ON chunks USING hnsw (embedding_1024 vector_cosine_ops) WHERE embedding_1024 IS NOT NULL;
