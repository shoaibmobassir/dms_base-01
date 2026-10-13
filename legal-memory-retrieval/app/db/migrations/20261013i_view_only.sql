-- View-only matters (plan 21, S11b): people who can only read the matter cannot download its documents.
-- Additive and safe to re-run.
ALTER TABLE matter_access ADD COLUMN IF NOT EXISTS readers_view_only BOOLEAN NOT NULL DEFAULT false;
