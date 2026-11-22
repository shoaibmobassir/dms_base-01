CREATE TABLE IF NOT EXISTS workflow_runs (
    run_id TEXT PRIMARY KEY,
    firm_id TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    member_id TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    workflow_id TEXT NOT NULL,
    workflow_digest TEXT NOT NULL,
    request_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'error')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    inputs JSONB NOT NULL,
    step_outputs JSONB NOT NULL DEFAULT '{}'::jsonb,
    final_output TEXT NOT NULL DEFAULT '',
    error_code TEXT
);
ALTER TABLE workflow_runs ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS firm_isolation ON workflow_runs;
CREATE POLICY firm_isolation ON workflow_runs TO precentis_app
    USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
    WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''));
GRANT SELECT, INSERT, UPDATE ON workflow_runs TO precentis_app;
