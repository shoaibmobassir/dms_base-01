-- Plan 35 phase B: risk levels (R2), where a document came from, escalation and stand-ins. Additive; safe to re-run.

-- How many approvals a proposal needs, fixed when it is made (a later change of the firm's rule does not move it),
-- and the approvals it has so far (the first of two).
ALTER TABLE agent_proposals ADD COLUMN IF NOT EXISTS required_approvals INTEGER NOT NULL DEFAULT 1
    CHECK (required_approvals BETWEEN 0 AND 2);
ALTER TABLE agent_proposals ADD COLUMN IF NOT EXISTS approvals JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE agent_proposals ADD COLUMN IF NOT EXISTS escalated_at TIMESTAMPTZ;
ALTER TABLE agent_proposals ADD COLUMN IF NOT EXISTS escalated_to TEXT[];

-- Where a document came from: written inside the firm, received from outside (the other side, a client, a court
-- registry), or public (legislation, published judgments). NULL: the class's default, else "firm".
ALTER TABLE documents ADD COLUMN IF NOT EXISTS origin TEXT;
ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_origin_check;
ALTER TABLE documents ADD CONSTRAINT documents_origin_check CHECK (origin IS NULL OR origin IN ('firm', 'received', 'public'));

-- A person away names a colleague to decide proposals waiting for them, for a period.
CREATE TABLE IF NOT EXISTS review_delegates (
    member_id          TEXT NOT NULL REFERENCES members (member_id),
    firm_id            TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    delegate_member_id TEXT NOT NULL REFERENCES members (member_id),
    starts_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    ends_at            TIMESTAMPTZ NOT NULL,
    reason             TEXT NOT NULL DEFAULT '',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (member_id),
    CHECK (member_id <> delegate_member_id),
    CHECK (ends_at > starts_at)
);
CREATE INDEX IF NOT EXISTS idx_review_delegates_firm ON review_delegates (firm_id);
ALTER TABLE review_delegates ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS firm_isolation ON review_delegates;
CREATE POLICY firm_isolation ON review_delegates TO precentis_app
    USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
    WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''));
GRANT SELECT, INSERT, UPDATE, DELETE ON review_delegates TO precentis_app;
