-- Versions you can trust (plan 38, phase 1). Additive; safe to re-run.
--
--   file_sha256      SHA-256 of the version's stored file bytes. content_sha256 hashes the extracted text, so two
--                    files with the same words but different formatting, signatures or embedded objects looked the
--                    same, and a changed file with unchanged text passed. NULL: no file, or an older row not yet
--                    backfilled (scripts/backfill_file_sha256.py) — shown as "not verifiable".
--   revision_group   versions made by one piece of work (the edits accepted from one Assistant message). A version
--                    is never rewritten any more: each accepted batch is a new version, and the history shows a
--                    group as one entry. Older rows are grouped by source_turn_id.
--
-- Version files are now stored under the hash of their bytes (blobs), not under the version number, so no save
-- can overwrite another version's file.

ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS file_sha256 TEXT;
ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS revision_group TEXT;
UPDATE document_versions SET revision_group = source_turn_id WHERE revision_group IS NULL AND source_turn_id IS NOT NULL;
