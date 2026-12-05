-- Plan 38 R8.7: erasing a person's personal data runs as a tracked job with a final report.
CREATE TABLE IF NOT EXISTS member_erasures (
    erasure_id   TEXT PRIMARY KEY,
    firm_id      TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    member_id    TEXT NOT NULL,                      -- no foreign key: the record outlives what it describes
    requested_by TEXT,
    reason       TEXT NOT NULL CHECK (length(reason) BETWEEN 3 AND 1000),
    status       TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    report       JSONB NOT NULL DEFAULT '{}'::jsonb,
    error        TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_member_erasures_firm ON member_erasures (firm_id, created_at DESC);
-- One erasure at a time per person.
CREATE UNIQUE INDEX IF NOT EXISTS uq_member_erasures_active ON member_erasures (member_id) WHERE status IN ('queued', 'running');
ALTER TABLE member_erasures ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS firm_isolation ON member_erasures;
CREATE POLICY firm_isolation ON member_erasures TO precentis_app
    USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
    WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''));
GRANT SELECT, INSERT, UPDATE, DELETE ON member_erasures TO precentis_app;
