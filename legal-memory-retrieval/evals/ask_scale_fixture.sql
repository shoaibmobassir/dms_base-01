-- Run against the disposable ask_bench database, once per fresh scale schema.
-- Project the columns read by the decision query onto synthetic file rows.
-- This measures SQL lookup and ACL filtering without storing rendered files or embeddings.
\set ON_ERROR_STOP on
\timing on

BEGIN;
CREATE SCHEMA ask_scale;
SET LOCAL search_path TO ask_scale, public;

CREATE UNLOGGED TABLE clients (client_id text PRIMARY KEY, name text);
INSERT INTO clients VALUES ('SCALE-CLIENT', 'Scale fixture');

CREATE UNLOGGED TABLE matters (
    matter_id text PRIMARY KEY, client_id text, title text, court text, practice_area text
);
INSERT INTO matters
SELECT 'SCALE-M-' || n, 'SCALE-CLIENT', 'Archive matter ' || n, 'Tribunal', 'Disputes'
FROM generate_series(1, 1 + :files / 100) n;

CREATE UNLOGGED TABLE permissions (matter_id text PRIMARY KEY, restricted bool, allowed_members text[], denied_members text[]);
INSERT INTO permissions
SELECT matter_id, substring(matter_id, 9)::int % 10 = 0, ARRAY['MEM-92002'], '{}'::text[]
FROM matters;

CREATE UNLOGGED TABLE documents (
    document_id text PRIMARY KEY, matter_id text, matter_code text, title text, document_type text,
    doc_date date, author_name text, status text, archived_at timestamptz, firm_id text, visible_to text[]
);
INSERT INTO documents
SELECT 'SCALE-D-' || n, 'SCALE-M-' || (1 + (n - 1) / 100), NULL, 'Archive document ' || n,
       (ARRAY['Statement of Claim', 'Contract', 'External Judgment', 'Legal Document', 'Research Memo'])[1 + (n / 10) % 5],
       NULL, NULL, 'Final', NULL, 'FIRM-00001',
       CASE WHEN n % 97 = 0 THEN ARRAY['MEM-92002'] END
FROM generate_series(1, :files) n;

CREATE INDEX scale_documents_matter ON documents(matter_id);
CREATE UNLOGGED TABLE chunks (
    chunk_id text, document_id text, matter_id text, chunk_index int, text text, page_number int,
    section_title text, parent_chunk_id text, is_parent bool DEFAULT false, firm_id text, tsv tsvector
);
CREATE TEMP TABLE sample (topic text) ON COMMIT DROP;
INSERT INTO sample VALUES
 ('The claimant contends that the contractor was held liable for invoking force majeure after flooding.'),
 ('The distribution agreement enumerates flooding as a force majeure event and requires written notice.'),
 ('Counsel submits that the clause covers delay after exceptional flooding of the access road.'),
 ('Slides and correspondence for the annual board review and document retention meeting.'),
 ('Security, beneficial ownership, audit, data retention and legal hold procedures are reviewed quarterly.'),
 ('The application for leave to challenge the valuation and the management representation is pending.'),
 ('Seasonal rainfall affected the work but the respondent disputes that work was prevented.'),
 ('The balance sheet outlines the preservation of rights against various alternative counterparties.'),
 ('The audited payment account records the last invoices and the terms set out in the contract.'),
 ('The parties agreed to review the proposed amendments at the next management meeting.');
INSERT INTO chunks (chunk_id, document_id, matter_id, chunk_index, text, page_number, firm_id, tsv)
SELECT d.document_id || '-' || c.n, d.document_id, d.matter_id, c.n, t.topic, c.n + 1,
       d.firm_id, to_tsvector('english', t.topic)
FROM documents d
CROSS JOIN generate_series(0, :passages - 1) c(n)
JOIN (SELECT row_number() OVER () - 1 AS i, topic FROM sample) t ON t.i = (substring(d.document_id, 9)::int + c.n) % 10;

-- Real projection of the labeled synthetic holdings, including private and walled cases.
INSERT INTO documents SELECT d.document_id, m.matter_id, NULL, d.title, d.document_type,
       d.doc_date, d.author_name, d.status, d.archived_at, d.firm_id, d.visible_to
FROM public.documents d CROSS JOIN (SELECT 'SCALE-M-1' AS matter_id) m
WHERE d.document_id IN ('DOC-92001', 'DOC-92003', 'DOC-92017');
INSERT INTO chunks (chunk_id, document_id, matter_id, chunk_index, text, page_number, firm_id, tsv)
SELECT c.chunk_id, c.document_id, d.matter_id, c.chunk_index, c.text, c.page_number, c.firm_id, c.tsv
FROM public.chunks c JOIN documents d USING (document_id)
WHERE c.document_id IN ('DOC-92001', 'DOC-92003', 'DOC-92017');
CREATE UNIQUE INDEX scale_chunks_id ON chunks(chunk_id);
CREATE INDEX scale_chunks_document ON chunks(document_id);
CREATE INDEX scale_chunks_matter ON chunks(matter_id);
CREATE INDEX scale_chunks_fts ON chunks USING gin(tsv);
ANALYZE documents;
ANALYZE chunks;
ANALYZE permissions;

ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
CREATE POLICY scale_firm ON chunks TO precentis_app USING (firm_id = nullif(current_setting('app.firm_id', true), ''));
CREATE POLICY scale_firm ON documents TO precentis_app USING (firm_id = nullif(current_setting('app.firm_id', true), ''));
GRANT USAGE ON SCHEMA ask_scale TO precentis_app;
GRANT SELECT ON ALL TABLES IN SCHEMA ask_scale TO precentis_app;
COMMIT;
