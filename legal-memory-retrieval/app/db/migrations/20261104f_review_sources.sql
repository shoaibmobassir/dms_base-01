-- Review answers know what they read, so they go stale when it changes (plan 38, phase 5). Additive.
--
--   tab_cells.source_versions   {document_id: version_id} of the documents the answer was drawn from.
--   tab_cells.stale_reason      why an answer is stale ("Supply Agreement changed (v3 → v4)").
--   tab_rows.folder_documents   for a folder row: the documents it held when it was last run.

ALTER TABLE tab_cells ADD COLUMN IF NOT EXISTS source_versions JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE tab_cells ADD COLUMN IF NOT EXISTS stale_reason TEXT;
ALTER TABLE tab_rows ADD COLUMN IF NOT EXISTS folder_documents TEXT[];
CREATE INDEX IF NOT EXISTS idx_tab_cells_source_versions ON tab_cells USING gin (source_versions);
