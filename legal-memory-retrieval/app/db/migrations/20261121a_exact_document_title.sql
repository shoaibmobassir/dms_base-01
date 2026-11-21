-- ICU level 2 keeps accents and punctuation significant while ignoring case.
-- Compare the stored title directly. Under RLS, lower(title) cannot serve as
-- the index condition for the application role.
CREATE COLLATION IF NOT EXISTS public.precentis_exact_title
    (provider = icu, locale = 'und-u-ks-level2', deterministic = false);

-- For large archives, create the collation above and build the index
-- CONCURRENTLY before the transactional deploy migrations.
SET LOCAL lock_timeout = '2s';
CREATE INDEX IF NOT EXISTS idx_documents_firm_exact_active_title
    ON documents (firm_id, title COLLATE public.precentis_exact_title, doc_date DESC NULLS LAST, document_id)
    WHERE home_kind = 'matter' AND archived_at IS NULL;
