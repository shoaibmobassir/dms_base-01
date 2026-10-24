-- Plan 33 §6: the upload queue gives up on a batch that keeps killing its worker (dead letter after
-- INGEST_MAX_ATTEMPTS claims), and small interactive uploads jump bulk imports (priority 1 before 0).
ALTER TABLE upload_batches ADD COLUMN IF NOT EXISTS attempts integer NOT NULL DEFAULT 0;
ALTER TABLE upload_batches ADD COLUMN IF NOT EXISTS priority smallint NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS upload_batches_claim_idx ON upload_batches (status, priority DESC, created_at);
