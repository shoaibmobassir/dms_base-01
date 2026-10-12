-- Plan 21 S4: client numbers, matter numbers (running per client, in the firm's format),
-- and the conflict-check record a matter needs before it opens. Additive; safe to re-run.
--
-- matter_code stays what it was (the reference used in search and citations). The new
-- matter_number is what the firm quotes: client number + the matter's running number.

-- ── clients ─────────────────────────────────────────────────────────────────
CREATE SEQUENCE IF NOT EXISTS client_number_seq;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS client_seq BIGINT;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS client_number TEXT;

-- Existing clients keep the digits of their id (CLI-00007 -> 7) where those are unique…
WITH c AS (
    SELECT client_id, substring(client_id FROM '([0-9]+)$')::bigint AS n,
           -- by value, not by text: CLI-00001 and ACME-1 both end in the number 1
           row_number() OVER (PARTITION BY substring(client_id FROM '([0-9]+)$')::bigint ORDER BY client_id) AS dup
    FROM clients WHERE client_seq IS NULL AND client_id ~ '[0-9]+$'
)
UPDATE clients SET client_seq = c.n
FROM c
WHERE clients.client_id = c.client_id AND c.dup = 1 AND c.n > 0
  AND NOT EXISTS (SELECT 1 FROM clients x WHERE x.client_seq = c.n);

-- …and any left over are numbered after the highest.
WITH r AS (
    SELECT client_id,
           row_number() OVER (ORDER BY created_at NULLS FIRST, client_id)
               + (SELECT coalesce(max(client_seq), 0) FROM clients) AS n
    FROM clients WHERE client_seq IS NULL
)
UPDATE clients SET client_seq = r.n FROM r WHERE clients.client_id = r.client_id;

SELECT setval(
    'client_number_seq',
    GREATEST((SELECT coalesce(max(client_seq), 0) FROM clients),
             (SELECT CASE WHEN is_called THEN last_value ELSE 0 END FROM client_number_seq), 1),
    (SELECT coalesce(max(client_seq), 0) FROM clients) > 0 OR (SELECT is_called FROM client_number_seq)
);

-- Clients created by any other path (seed, direct insert) still get a running number.
ALTER TABLE clients ALTER COLUMN client_seq SET DEFAULT nextval('client_number_seq');
UPDATE clients SET client_number = lpad(client_seq::text, 5, '0') WHERE client_number IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS clients_client_seq_uq ON clients (client_seq);
CREATE UNIQUE INDEX IF NOT EXISTS clients_client_number_uq ON clients (lower(client_number)) WHERE client_number IS NOT NULL;

-- ── matters ─────────────────────────────────────────────────────────────────
ALTER TABLE matters ADD COLUMN IF NOT EXISTS client_matter_seq INTEGER;
ALTER TABLE matters ADD COLUMN IF NOT EXISTS matter_number TEXT;
ALTER TABLE matters ADD COLUMN IF NOT EXISTS conflict_check_id TEXT;
ALTER TABLE matters ADD COLUMN IF NOT EXISTS conflict_recorded_by TEXT;
ALTER TABLE matters ADD COLUMN IF NOT EXISTS conflict_recorded_at TIMESTAMPTZ;
ALTER TABLE matters ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ;

WITH s AS (
    SELECT matter_id,
           row_number() OVER (PARTITION BY client_id ORDER BY opened_date NULLS LAST, matter_id)
               + coalesce((SELECT max(x.client_matter_seq) FROM matters x WHERE x.client_id = m.client_id), 0) AS n
    FROM matters m WHERE client_matter_seq IS NULL
)
UPDATE matters SET client_matter_seq = s.n FROM s WHERE matters.matter_id = s.matter_id;

UPDATE matters m SET matter_number = c.client_number || '-' || lpad(m.client_matter_seq::text, 4, '0')
FROM clients c
WHERE c.client_id = m.client_id AND m.matter_number IS NULL AND c.client_number IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS matters_client_seq_uq ON matters (client_id, client_matter_seq) WHERE client_matter_seq IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS matters_matter_number_uq ON matters (lower(matter_number)) WHERE matter_number IS NOT NULL;
CREATE INDEX IF NOT EXISTS matters_status_idx ON matters (status);
