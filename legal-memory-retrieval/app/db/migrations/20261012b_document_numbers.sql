-- Plan 21 S3: every document gets a permanent, firm-unique number that lawyers quote
-- ("85423", or "85423.4" for its fourth version). Additive; safe to re-run.
--
-- The number comes from a column default, so every way a document is created (upload,
-- ingest, copy, source sync) gets one without code changes. The sequence is deliberately
-- NOT owned by the column: it must survive the table so a number is never issued twice.

CREATE SEQUENCE IF NOT EXISTS document_number_seq;

ALTER TABLE documents ADD COLUMN IF NOT EXISTS doc_number BIGINT;

-- Existing documents are numbered in the order they arrived. No trigger on documents
-- fires for this column (they are all UPDATE OF other columns).
WITH numbered AS (
    SELECT document_id,
           row_number() OVER (ORDER BY ingested_at NULLS FIRST, document_id)
               + (SELECT coalesce(max(doc_number), 0) FROM documents) AS n
    FROM documents
    WHERE doc_number IS NULL
)
UPDATE documents d SET doc_number = numbered.n FROM numbered WHERE d.document_id = numbered.document_id;

-- Never move the sequence backwards (a purged document's number stays retired).
SELECT setval(
    'document_number_seq',
    GREATEST(
        (SELECT coalesce(max(doc_number), 0) FROM documents),
        (SELECT CASE WHEN is_called THEN last_value ELSE 0 END FROM document_number_seq),
        1
    ),
    (SELECT coalesce(max(doc_number), 0) FROM documents) > 0
        OR (SELECT is_called FROM document_number_seq)
);

ALTER TABLE documents ALTER COLUMN doc_number SET DEFAULT nextval('document_number_seq');
ALTER TABLE documents ALTER COLUMN doc_number SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS documents_doc_number_uq ON documents (doc_number);
