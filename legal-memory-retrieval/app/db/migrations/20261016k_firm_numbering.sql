-- Numbers a firm sees run without gaps inside the firm (plan 25).
--   * Client running numbers (clients.client_seq) and document numbers (documents.doc_number) come from a counter
--     per firm, not from one sequence shared by every firm.
--   * Client ids (CLI-nnnnn) are database keys, so they keep one shared sequence of their own (client_id_seq).
-- Safe to re-run.
CREATE TABLE IF NOT EXISTS firm_counters (
    firm_id TEXT NOT NULL REFERENCES firms (firm_id) DEFAULT current_firm_id(),
    name    TEXT NOT NULL,
    value   BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (firm_id, name)
);
ALTER TABLE firm_counters ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS firm_isolation ON firm_counters;
CREATE POLICY firm_isolation ON firm_counters TO precentis_app
    USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
    WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''));
GRANT SELECT, INSERT, UPDATE, DELETE ON firm_counters TO precentis_app;

-- The next number for the firm being acted for. One statement, so two people at the same moment never get the same.
CREATE OR REPLACE FUNCTION next_firm_number(counter TEXT) RETURNS BIGINT
LANGUAGE sql VOLATILE AS $$
    INSERT INTO firm_counters (firm_id, name, value) VALUES (current_firm_id(), counter, 1)
    ON CONFLICT (firm_id, name) DO UPDATE SET value = firm_counters.value + 1
    RETURNING value
$$;

-- Start each firm's counters from the highest number it already holds.
INSERT INTO firm_counters (firm_id, name, value)
SELECT firm_id, 'client', max(client_seq) FROM clients WHERE client_seq IS NOT NULL GROUP BY firm_id
ON CONFLICT (firm_id, name) DO UPDATE SET value = greatest(firm_counters.value, EXCLUDED.value);
INSERT INTO firm_counters (firm_id, name, value)
SELECT firm_id, 'document', max(doc_number) FROM documents WHERE doc_number IS NOT NULL GROUP BY firm_id
ON CONFLICT (firm_id, name) DO UPDATE SET value = greatest(firm_counters.value, EXCLUDED.value);

CREATE SEQUENCE IF NOT EXISTS client_id_seq;
SELECT setval('client_id_seq', greatest(1, (SELECT CASE WHEN is_called THEN last_value ELSE 0 END FROM client_number_seq),
                                        coalesce((SELECT max(substring(client_id FROM 'CLI-(\d+)')::int) FROM clients), 0)));
GRANT USAGE, SELECT ON client_id_seq TO precentis_app;

ALTER TABLE clients   ALTER COLUMN client_seq SET DEFAULT next_firm_number('client');
ALTER TABLE documents ALTER COLUMN doc_number SET DEFAULT next_firm_number('document');
DROP INDEX IF EXISTS clients_client_seq_uq;
CREATE UNIQUE INDEX IF NOT EXISTS clients_client_seq_uq ON clients (firm_id, client_seq);
DROP INDEX IF EXISTS documents_doc_number_uq;
CREATE UNIQUE INDEX IF NOT EXISTS documents_doc_number_uq ON documents (firm_id, doc_number);
