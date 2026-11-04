-- Plan 38 R7.2: external tool servers (MCP) a firm administrator connects. Members' Assistant turns may use their
-- read tools; a tool that can change something runs only after the lawyer approves that call. Every call is recorded.
CREATE TABLE IF NOT EXISTS tool_connectors (
    connector_id       TEXT PRIMARY KEY,
    firm_id            TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    name               TEXT NOT NULL CHECK (length(name) BETWEEN 2 AND 80),
    url                TEXT NOT NULL CHECK (length(url) <= 500),
    auth_kind          TEXT NOT NULL DEFAULT 'none' CHECK (auth_kind IN ('none', 'bearer')),
    secret_sealed      TEXT,
    enabled            BOOLEAN NOT NULL DEFAULT true,
    server_info        JSONB NOT NULL DEFAULT '{}'::jsonb,
    last_discovered_at TIMESTAMPTZ,
    last_error         TEXT,
    created_by         TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (firm_id, name)
);
CREATE TABLE IF NOT EXISTS tool_connector_tools (
    connector_id  TEXT NOT NULL REFERENCES tool_connectors (connector_id) ON DELETE CASCADE,
    firm_id       TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    name          TEXT NOT NULL,
    title         TEXT NOT NULL DEFAULT '',
    description   TEXT NOT NULL DEFAULT '',
    input_schema  JSONB NOT NULL DEFAULT '{}'::jsonb,
    -- read: the server says the tool only reads. write: it may change something, or the server does not say.
    kind          TEXT NOT NULL CHECK (kind IN ('read', 'write')),
    enabled       BOOLEAN NOT NULL DEFAULT false,
    discovered_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (connector_id, name)
);
CREATE TABLE IF NOT EXISTS tool_connector_calls (
    call_id       TEXT PRIMARY KEY,
    firm_id       TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    connector_id  TEXT NOT NULL,
    tool_name     TEXT NOT NULL,
    member_id     TEXT,
    matter_id     TEXT,
    args_sha256   TEXT NOT NULL,
    decision      TEXT NOT NULL CHECK (decision IN ('ran', 'approved', 'refused', 'needs_approval', 'error')),
    result_chars  INTEGER,
    truncated     BOOLEAN NOT NULL DEFAULT false,
    duration_ms   INTEGER,
    error         TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_tool_connector_calls_firm ON tool_connector_calls (firm_id, created_at DESC);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['tool_connectors', 'tool_connector_tools', 'tool_connector_calls'] LOOP
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I (firm_id)', 'idx_' || t || '_firm_id', t);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS firm_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY firm_isolation ON %I TO precentis_app
                          USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
                          WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$, t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO precentis_app', t);
    END LOOP;
END $$;
