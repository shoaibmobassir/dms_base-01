-- Plan 40 V6: what the returning-file check decided for each uploaded file (added as a version of a stored document,
-- the same text as one, or a suggested match the lawyer can accept). NULL: no stored document was close.
ALTER TABLE upload_batch_files ADD COLUMN IF NOT EXISTS version_match jsonb;
