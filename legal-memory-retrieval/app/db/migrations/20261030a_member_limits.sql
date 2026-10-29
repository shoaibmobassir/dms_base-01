-- Usage limits and account expiry (plan 36: investor and trial accounts). Additive; safe to re-run.

-- An account that ends on a date (an investor's 30 days, a trial): refused at sign-in and on every request after it.
ALTER TABLE members ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;

-- A person's own daily limits; a NULL column uses the firm's setting (limits.*), 0 there means no limit.
CREATE TABLE IF NOT EXISTS member_limits (
    member_id          TEXT PRIMARY KEY REFERENCES members (member_id) ON DELETE CASCADE,
    firm_id            TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    daily_ai_requests  INTEGER CHECK (daily_ai_requests IS NULL OR daily_ai_requests >= 0),
    daily_uploads      INTEGER CHECK (daily_uploads IS NULL OR daily_uploads >= 0),
    daily_agent_calls  INTEGER CHECK (daily_agent_calls IS NULL OR daily_agent_calls >= 0),
    daily_ai_tokens    INTEGER CHECK (daily_ai_tokens IS NULL OR daily_ai_tokens >= 0),
    note               TEXT NOT NULL DEFAULT '',
    updated_by         TEXT REFERENCES members (member_id),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- What a person used each day (UTC): AI requests, files uploaded, agent calls made for them, model tokens.
CREATE TABLE IF NOT EXISTS member_usage (
    firm_id   TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    member_id TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    day       DATE NOT NULL,
    kind      TEXT NOT NULL CHECK (kind IN ('ai_requests', 'uploads', 'agent_calls', 'ai_tokens')),
    count     BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (firm_id, member_id, day, kind)
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['member_limits', 'member_usage'] LOOP
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I (firm_id)', 'idx_' || t || '_firm', t);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS firm_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY firm_isolation ON %I TO precentis_app
                          USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
                          WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$, t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO precentis_app', t);
    END LOOP;
END $$;
