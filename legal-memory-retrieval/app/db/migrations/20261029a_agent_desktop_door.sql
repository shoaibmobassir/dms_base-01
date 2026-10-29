-- Plan 35 F1 (owner decision R5): the desktop-client door — authorization code + PKCE with rotating refresh tokens.
-- Design: docs/designs/agent-desktop-door.md (§R overrides the body). Additive; safe to re-run.

-- A client's registered redirect addresses (exact match) and whether it is public (a desktop app holds no secret).
ALTER TABLE agent_oauth_clients ADD COLUMN IF NOT EXISTS redirect_uris TEXT[] NOT NULL DEFAULT ARRAY[]::text[];
ALTER TABLE agent_oauth_clients ADD COLUMN IF NOT EXISTS public BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE agent_oauth_clients ALTER COLUMN secret_hash DROP NOT NULL;
ALTER TABLE agent_oauth_clients DROP CONSTRAINT IF EXISTS agent_oauth_clients_secret_shape;
ALTER TABLE agent_oauth_clients ADD CONSTRAINT agent_oauth_clients_secret_shape CHECK (public OR secret_hash IS NOT NULL);
GRANT SELECT (client_id, firm_id, secret_hash, revoked_at, public, redirect_uris) ON agent_oauth_clients TO precentis_auth;

-- A sign-in through the door: what the client asked for, tied to the browser that asked, until the lawyer confirms.
CREATE TABLE IF NOT EXISTS agent_oauth_authz_requests (
    request_hash   TEXT PRIMARY KEY,
    firm_id        TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    client_id      TEXT NOT NULL REFERENCES agent_oauth_clients (client_id) ON DELETE CASCADE,
    redirect_uri   TEXT NOT NULL,
    code_challenge TEXT NOT NULL,
    state          TEXT,
    resource       TEXT NOT NULL,
    binding_hash   TEXT NOT NULL,
    member_id      TEXT REFERENCES members (member_id),
    confirm_hash   TEXT,
    signed_in_at   TIMESTAMPTZ,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at     TIMESTAMPTZ NOT NULL,
    used_at        TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS agent_oauth_authz_requests_client ON agent_oauth_authz_requests (client_id, expires_at);

-- An IdP login started by the door (read from this row, never from the address).
ALTER TABLE oidc_login_requests ADD COLUMN IF NOT EXISTS oauth_request TEXT;

-- A refresh-token chain: one per sign-in, 12 hours at most, killed as a whole.
CREATE TABLE IF NOT EXISTS agent_oauth_families (
    family_id      TEXT PRIMARY KEY,
    firm_id        TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    client_id      TEXT NOT NULL REFERENCES agent_oauth_clients (client_id) ON DELETE CASCADE,
    member_id      TEXT NOT NULL REFERENCES members (member_id),
    resource       TEXT NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at     TIMESTAMPTZ NOT NULL,
    revoked_at     TIMESTAMPTZ,
    revoked_reason TEXT
);
CREATE INDEX IF NOT EXISTS agent_oauth_families_member ON agent_oauth_families (member_id) WHERE revoked_at IS NULL;
CREATE INDEX IF NOT EXISTS agent_oauth_families_client ON agent_oauth_families (client_id) WHERE revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS agent_oauth_codes (
    code_hash      TEXT PRIMARY KEY,
    firm_id        TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    client_id      TEXT NOT NULL REFERENCES agent_oauth_clients (client_id) ON DELETE CASCADE,
    member_id      TEXT NOT NULL REFERENCES members (member_id),
    redirect_uri   TEXT NOT NULL,
    code_challenge TEXT NOT NULL,
    resource       TEXT NOT NULL,
    family_id      TEXT NOT NULL REFERENCES agent_oauth_families (family_id) ON DELETE CASCADE,
    expires_at     TIMESTAMPTZ NOT NULL,
    used_at        TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS agent_oauth_refresh (
    token_hash     TEXT PRIMARY KEY,
    firm_id        TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    family_id      TEXT NOT NULL REFERENCES agent_oauth_families (family_id) ON DELETE CASCADE,
    client_id      TEXT NOT NULL REFERENCES agent_oauth_clients (client_id) ON DELETE CASCADE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    used_at        TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS agent_oauth_refresh_family ON agent_oauth_refresh (family_id);

ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS oauth_family TEXT REFERENCES agent_oauth_families (family_id);
CREATE INDEX IF NOT EXISTS api_keys_oauth_family ON api_keys (oauth_family) WHERE oauth_family IS NOT NULL;

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['agent_oauth_authz_requests', 'agent_oauth_families', 'agent_oauth_codes', 'agent_oauth_refresh'] LOOP
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I (firm_id)', 'idx_' || t || '_firm', t);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS firm_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY firm_isolation ON %I TO precentis_app
                          USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
                          WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$, t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO precentis_app', t);
    END LOOP;
END $$;

-- The confirmation page posts back before the firm is known: the sign-in login may find a pending request's firm by its hash.
GRANT SELECT (request_hash, firm_id, expires_at, used_at) ON agent_oauth_authz_requests TO precentis_auth;
DROP POLICY IF EXISTS sign_in_lookup ON agent_oauth_authz_requests;
CREATE POLICY sign_in_lookup ON agent_oauth_authz_requests FOR SELECT TO precentis_auth USING (true);

-- Owner decision F16: the door's IdP sign-in uses the client's own IdP app, recorded on the login row.
ALTER TABLE oidc_login_requests ADD COLUMN IF NOT EXISTS idp_client_id TEXT;
-- Owner decision F17: for a few seconds after a rotation, the successor already issued (encrypted) is handed back to the
-- same client re-presenting the old refresh token; nothing new is minted.
ALTER TABLE agent_oauth_refresh ADD COLUMN IF NOT EXISTS successor_enc TEXT;
ALTER TABLE agent_oauth_refresh ADD COLUMN IF NOT EXISTS grace_until TIMESTAMPTZ;
