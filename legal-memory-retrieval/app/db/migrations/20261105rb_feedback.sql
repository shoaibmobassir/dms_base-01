-- Plan 38 R8.5: the in-app feedback form. Stored per firm; emailed to FEEDBACK_EMAIL when one is configured.
CREATE TABLE IF NOT EXISTS feedback_messages (
    feedback_id    TEXT PRIMARY KEY,
    firm_id        TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    member_id      TEXT REFERENCES members (member_id) ON DELETE SET NULL,
    subject        TEXT NOT NULL CHECK (length(subject) BETWEEN 1 AND 200),
    message        TEXT NOT NULL CHECK (length(message) BETWEEN 1 AND 5000),
    page           TEXT NOT NULL DEFAULT '' CHECK (length(page) <= 500),
    screenshot_uri TEXT,
    user_agent     TEXT NOT NULL DEFAULT '',
    emailed        BOOLEAN NOT NULL DEFAULT false,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_feedback_messages_firm ON feedback_messages (firm_id, created_at DESC);
ALTER TABLE feedback_messages ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS firm_isolation ON feedback_messages;
CREATE POLICY firm_isolation ON feedback_messages TO precentis_app
    USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
    WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''));
GRANT SELECT, INSERT, UPDATE, DELETE ON feedback_messages TO precentis_app;
