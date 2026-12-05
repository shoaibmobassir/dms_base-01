-- Plan 38 R7.3: the text of an authority fetched from outside the firm (a CourtListener opinion), kept as fetched so
-- a quotation can be checked later against exactly what was read, even if the source changes.
CREATE TABLE IF NOT EXISTS authority_snapshots (
    snapshot_id  TEXT PRIMARY KEY,
    firm_id      TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    provider     TEXT NOT NULL,
    authority_id TEXT NOT NULL,
    part         TEXT NOT NULL DEFAULT '',           -- e.g. the opinion within a decision
    url          TEXT NOT NULL DEFAULT '',
    text         TEXT NOT NULL,
    sha256       TEXT NOT NULL,
    meta         JSONB NOT NULL DEFAULT '{}'::jsonb,
    fetched_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (firm_id, provider, authority_id, part, sha256)
);
CREATE INDEX IF NOT EXISTS idx_authority_snapshots_lookup ON authority_snapshots (firm_id, provider, authority_id, fetched_at DESC);
ALTER TABLE authority_snapshots ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS firm_isolation ON authority_snapshots;
CREATE POLICY firm_isolation ON authority_snapshots TO precentis_app
    USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
    WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''));
GRANT SELECT, INSERT, UPDATE, DELETE ON authority_snapshots TO precentis_app;
