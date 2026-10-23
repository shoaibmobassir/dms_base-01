-- Plan 32 phase 3: one row shape for "a thing an agent may use as context", whatever system it came from.
--
-- documents gets four source fields. Today every row is an uploaded or ingested file; email, iManage and
-- NetDocuments arrive later as new source_kind values (and, for email, as a second branch of context_items), so
-- the API above this view does not change when they do.
--
-- Authority is derived when read, never stored: a new final version quietly changes what the older ones mean, and a
-- stored label would go stale without anyone noticing.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS source_kind TEXT NOT NULL DEFAULT 'upload';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS source_system TEXT;   -- the outside system, when there is one
ALTER TABLE documents ADD COLUMN IF NOT EXISTS source_ref TEXT;      -- that system's own id for the item
ALTER TABLE documents ADD COLUMN IF NOT EXISTS source_url TEXT;      -- where a person can open it there

UPDATE documents SET source_kind = 'connector', source_system = provider, source_ref = coalesce(provider_file_id, source_file_id)
 WHERE source_kind = 'upload' AND (provider IS NOT NULL OR source_connection_id IS NOT NULL);

CREATE INDEX IF NOT EXISTS idx_documents_source ON documents (firm_id, source_kind, source_system);

-- authority, in the words an agent can act on:
--   executed    signed or completed version
--   final       agreed final version
--   draft       draft, under review or still being developed
--   superseded  a newer final or executed document names this one as its parent
--   reference   the firm's own library or precedent material, not client work
--   withdrawn   moved to trash
--   unspecified the file carries no status we can read (for example a synced file)
CREATE OR REPLACE VIEW context_items WITH (security_invoker = true) AS
SELECT
    d.document_id                          AS item_id,
    d.firm_id,
    d.source_kind,
    d.source_system,
    d.source_ref,
    d.source_url,
    d.matter_id,
    d.client_id,
    d.title,
    d.document_type,
    d.doc_date,
    d.author_name,
    d.home_kind,
    d.home_id,
    d.folder_path,
    d.ingested_at,
    d.archived_at,
    d.current_version_id                   AS version_id,
    v.version_number,
    coalesce(v.version_status, lower(d.status)) AS stated_status,
    CASE
        WHEN d.archived_at IS NOT NULL THEN 'withdrawn'
        WHEN d.home_kind IN ('firm', 'library') THEN 'reference'
        WHEN coalesce(v.version_status, lower(d.status)) = 'executed' THEN 'executed'
        WHEN EXISTS (SELECT 1 FROM documents c
                      LEFT JOIN document_versions cv ON cv.version_id = c.current_version_id
                     WHERE c.parent_document_id = d.document_id AND c.archived_at IS NULL
                       AND coalesce(cv.version_status, lower(c.status)) IN ('final', 'executed')) THEN 'superseded'
        WHEN coalesce(v.version_status, lower(d.status)) = 'final' THEN 'final'
        WHEN coalesce(v.version_status, lower(d.status)) IN ('draft', 'developing', 'review') THEN 'draft'
        ELSE 'unspecified'
    END                                    AS authority
FROM documents d
LEFT JOIN document_versions v ON v.version_id = d.current_version_id;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'precentis_app') THEN
        GRANT SELECT ON context_items TO precentis_app;
    END IF;
END $$;
