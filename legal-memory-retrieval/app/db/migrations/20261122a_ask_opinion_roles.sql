-- Nullable metadata for current-version chunks. Updated with the search index.
SET LOCAL lock_timeout = '2s';
ALTER TABLE chunks
    ADD COLUMN IF NOT EXISTS opinion_role text,
    ADD COLUMN IF NOT EXISTS opinion_author text,
    ADD COLUMN IF NOT EXISTS decision_kind text;
