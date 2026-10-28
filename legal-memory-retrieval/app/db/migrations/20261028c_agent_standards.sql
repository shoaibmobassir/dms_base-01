-- Plan 35 phase C: daily caps, OAuth token exchange for agents, Standard Webhooks signatures. Additive; safe to re-run.
-- Design: docs/designs/agent-standards.md (§R overrides the body).

-- C3. How much an agent may do in a day (UTC), across every person it acts for, and per person.
ALTER TABLE agents ADD COLUMN IF NOT EXISTS daily_calls INTEGER NOT NULL DEFAULT 5000;
ALTER TABLE agents ADD COLUMN IF NOT EXISTS daily_proposals INTEGER NOT NULL DEFAULT 200;
ALTER TABLE agents ADD COLUMN IF NOT EXISTS daily_proposals_per_person INTEGER NOT NULL DEFAULT 100;
ALTER TABLE agents DROP CONSTRAINT IF EXISTS agents_daily_caps;
ALTER TABLE agents ADD CONSTRAINT agents_daily_caps CHECK (daily_calls BETWEEN 100 AND 100000 AND daily_proposals BETWEEN 1 AND 5000
                                                           AND daily_proposals_per_person BETWEEN 1 AND daily_proposals);

CREATE TABLE IF NOT EXISTS agent_usage (
    firm_id  TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    agent_id TEXT NOT NULL,
    day      DATE NOT NULL,
    calls    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (firm_id, agent_id, day),
    FOREIGN KEY (firm_id, agent_id) REFERENCES agents (firm_id, agent_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS agent_proposals_today ON agent_proposals (firm_id, agent_id, created_at);

-- C5. OAuth clients registered in advance for an agent (no self-registration), the IdP apps each may present tokens
-- from (one client per IdP app, across all firms), each lawyer's own grant, and redeemed subject tokens.
CREATE TABLE IF NOT EXISTS agent_oauth_clients (
    client_id   TEXT PRIMARY KEY,
    firm_id     TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    agent_id    TEXT NOT NULL,
    secret_hash TEXT NOT NULL,
    label       TEXT NOT NULL DEFAULT '',
    created_by  TEXT REFERENCES members (member_id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at  TIMESTAMPTZ,
    revoked_by  TEXT REFERENCES members (member_id),
    FOREIGN KEY (firm_id, agent_id) REFERENCES agents (firm_id, agent_id)
);
CREATE TABLE IF NOT EXISTS agent_oauth_idp_apps (
    issuer        TEXT NOT NULL,
    idp_client_id TEXT NOT NULL,
    client_id     TEXT NOT NULL REFERENCES agent_oauth_clients (client_id) ON DELETE CASCADE,
    firm_id       TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    created_by    TEXT REFERENCES members (member_id),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (issuer, idp_client_id)
);
CREATE TABLE IF NOT EXISTS agent_oauth_grants (
    client_id  TEXT NOT NULL REFERENCES agent_oauth_clients (client_id) ON DELETE CASCADE,
    member_id  TEXT NOT NULL REFERENCES members (member_id),
    firm_id    TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at TIMESTAMPTZ,
    PRIMARY KEY (client_id, member_id)
);
CREATE TABLE IF NOT EXISTS agent_oauth_redeemed (
    token_hash TEXT PRIMARY KEY,
    firm_id    TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    expires_at TIMESTAMPTZ NOT NULL
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['agent_usage', 'agent_oauth_clients', 'agent_oauth_idp_apps', 'agent_oauth_grants', 'agent_oauth_redeemed'] LOOP
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I (firm_id)', 'idx_' || t || '_firm', t);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS firm_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY firm_isolation ON %I TO precentis_app
                          USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
                          WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$, t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO precentis_app', t);
    END LOOP;
END $$;
-- A revoked client holds no IdP apps (they are freed for its replacement).
DELETE FROM agent_oauth_idp_apps WHERE client_id IN (SELECT client_id FROM agent_oauth_clients WHERE revoked_at IS NOT NULL);
-- The sign-in login finds a client before the firm is known: only what authenticating it needs.
REVOKE ALL ON agent_oauth_clients FROM precentis_auth;
GRANT SELECT (client_id, firm_id, secret_hash, revoked_at) ON agent_oauth_clients TO precentis_auth;
DROP POLICY IF EXISTS sign_in_lookup ON agent_oauth_clients;
CREATE POLICY sign_in_lookup ON agent_oauth_clients FOR SELECT TO precentis_auth USING (true);

-- Tokens issued by the exchange are short-lived agent keys: same checks as any agent key, plus the client they came from.
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS oauth_client_id TEXT REFERENCES agent_oauth_clients (client_id);
ALTER TABLE api_keys DROP CONSTRAINT IF EXISTS api_keys_kind_check;
ALTER TABLE api_keys ADD CONSTRAINT api_keys_kind_check CHECK (kind IN ('person', 'service', 'oauth'));
ALTER TABLE api_keys DROP CONSTRAINT IF EXISTS api_keys_oauth_shape;
ALTER TABLE api_keys ADD CONSTRAINT api_keys_oauth_shape
    CHECK ((kind = 'oauth') = (oauth_client_id IS NOT NULL) AND (kind <> 'oauth' OR (agent_id IS NOT NULL AND expires_at IS NOT NULL)));

-- C6. Standard Webhooks: a message id that stays the same on every retry (random, not a sequence shared by firms), the
-- secret's format, and the previous secret kept while receivers switch.
ALTER TABLE webhook_deliveries ADD COLUMN IF NOT EXISTS message_id TEXT NOT NULL DEFAULT ('msg_' || replace(gen_random_uuid()::text, '-', ''));
ALTER TABLE webhook_endpoints ADD COLUMN IF NOT EXISTS secret_format TEXT NOT NULL DEFAULT 'legacy';
ALTER TABLE webhook_endpoints DROP CONSTRAINT IF EXISTS webhook_endpoints_secret_format;
ALTER TABLE webhook_endpoints ADD CONSTRAINT webhook_endpoints_secret_format CHECK (secret_format IN ('legacy', 'standard'));
ALTER TABLE webhook_endpoints ADD COLUMN IF NOT EXISTS previous_secret TEXT;
ALTER TABLE webhook_endpoints ADD COLUMN IF NOT EXISTS previous_secret_format TEXT;
ALTER TABLE webhook_endpoints ADD COLUMN IF NOT EXISTS previous_secret_until TIMESTAMPTZ;
