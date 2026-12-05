-- Web research as a governed source (plan 38, phase 4). Additive; safe to re-run. Off unless a firm turns it on.
--
--   web_snapshots  every web page the Assistant read: the text it saw (stored under its hash), where it came from,
--                  when. Citations to web pages point here and quotes are checked against the snapshot.
--   web_queries    every search sent outside the firm, after the outbound guard: who, for which matter, what was
--                  sent, whether a guard rule stopped it.
--   matters.no_external_research  the matter's people chose that nothing about it is searched on the web.

CREATE TABLE IF NOT EXISTS web_snapshots (
    snapshot_id        TEXT PRIMARY KEY,
    firm_id            TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    url                TEXT NOT NULL,
    final_url          TEXT NOT NULL,
    title              TEXT,
    publisher          TEXT,
    fetched_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    content_sha256     TEXT NOT NULL,
    storage_uri        TEXT NOT NULL,
    official           BOOLEAN NOT NULL DEFAULT FALSE,
    fetched_by_member  TEXT,
    matter_id          TEXT,
    provider           TEXT
);
CREATE INDEX IF NOT EXISTS idx_web_snapshots_url ON web_snapshots (firm_id, final_url, fetched_at DESC);

CREATE TABLE IF NOT EXISTS web_queries (
    query_id           TEXT PRIMARY KEY,
    firm_id            TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    member_id          TEXT,
    matter_id          TEXT,
    query_text         TEXT NOT NULL,
    outcome            TEXT NOT NULL,          -- sent | refused_confidential | refused_policy | failed | cached
    refused_terms      INT NOT NULL DEFAULT 0, -- how many confidential terms the guard found (never the terms)
    provider           TEXT,
    result_count       INT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_web_queries_day ON web_queries (firm_id, created_at);

ALTER TABLE matters ADD COLUMN IF NOT EXISTS no_external_research BOOLEAN NOT NULL DEFAULT FALSE;

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['web_snapshots', 'web_queries'] LOOP
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I (firm_id)', 'idx_' || t || '_firm', t);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS firm_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY firm_isolation ON %I TO precentis_app
                          USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
                          WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$, t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO precentis_app', t);
    END LOOP;
END $$;
