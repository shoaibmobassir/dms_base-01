-- Plan 34: the agent protocol (docs/designs/agent-protocol.md). Agents are registered per firm; an agent key is bound
-- to one agent and held by one person; agents propose, people approve. Additive; safe to re-run.

CREATE TABLE IF NOT EXISTS agents (
    agent_id         TEXT PRIMARY KEY,
    firm_id          TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    name             TEXT NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 80),
    description      TEXT NOT NULL DEFAULT '',
    owner_member_id  TEXT REFERENCES members (member_id),
    status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended', 'retired')),
    status_reason    TEXT,
    allowed_actions  TEXT[] NOT NULL DEFAULT ARRAY[]::text[],
    matter_ids       TEXT[],                         -- NULL: any matter its person may use
    created_by       TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    row_version      INTEGER NOT NULL DEFAULT 1,
    UNIQUE (firm_id, agent_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS agents_firm_name ON agents (firm_id, lower(btrim(name)));

CREATE TABLE IF NOT EXISTS agent_proposals (
    proposal_id        TEXT PRIMARY KEY,
    firm_id            TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    agent_id           TEXT NOT NULL,
    on_behalf_of       TEXT NOT NULL REFERENCES members (member_id),
    key_id             TEXT,
    matter_id          TEXT NOT NULL REFERENCES matters (matter_id) ON DELETE CASCADE,
    kind               TEXT NOT NULL,
    payload            JSONB NOT NULL,
    summary            TEXT NOT NULL,
    rationale          TEXT NOT NULL DEFAULT '',
    grounding          JSONB NOT NULL DEFAULT '[]'::jsonb,
    warnings           JSONB NOT NULL DEFAULT '[]'::jsonb,
    idempotency_key    TEXT,
    request_hash       TEXT NOT NULL,
    run_id             TEXT,
    revises            TEXT REFERENCES agent_proposals (proposal_id),
    reviewer_member_id TEXT REFERENCES members (member_id),   -- the assigned reviewer
    status             TEXT NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('pending', 'applying', 'applied', 'failed', 'rejected', 'changes_requested', 'withdrawn', 'expired')),
    expires_at         TIMESTAMPTZ NOT NULL,
    decided_by         TEXT REFERENCES members (member_id),
    decided_at         TIMESTAMPTZ,
    reason_code        TEXT,
    review_note        TEXT,
    attested           BOOLEAN NOT NULL DEFAULT false,
    sources_opened     JSONB NOT NULL DEFAULT '[]'::jsonb,
    applied_payload    JSONB,
    edited_fields      TEXT[] NOT NULL DEFAULT ARRAY[]::text[],
    result             JSONB,
    error_code         TEXT,
    error              TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    row_version        INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (firm_id, agent_id) REFERENCES agents (firm_id, agent_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS agent_proposals_idem
    ON agent_proposals (firm_id, agent_id, on_behalf_of, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS agent_proposals_matter ON agent_proposals (firm_id, matter_id, status);
-- A matter that is deleted (only an empty one can be) takes its proposals with it.
ALTER TABLE agent_proposals DROP CONSTRAINT IF EXISTS agent_proposals_matter_id_fkey;
ALTER TABLE agent_proposals ADD CONSTRAINT agent_proposals_matter_id_fkey FOREIGN KEY (matter_id) REFERENCES matters (matter_id) ON DELETE CASCADE;
CREATE INDEX IF NOT EXISTS agent_proposals_agent ON agent_proposals (firm_id, agent_id, on_behalf_of, status);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['agents', 'agent_proposals'] LOOP
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I (firm_id)', 'idx_' || t || '_firm', t);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS firm_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY firm_isolation ON %I TO precentis_app
                          USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
                          WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$, t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO precentis_app', t);
    END LOOP;
END $$;

-- A key bound to an agent: scope exactly {agent}, and the agent is in the key's firm.
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS agent_id TEXT;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'api_keys_agent_fk') THEN
        ALTER TABLE api_keys ADD CONSTRAINT api_keys_agent_fk FOREIGN KEY (firm_id, agent_id) REFERENCES agents (firm_id, agent_id);
    END IF;
END $$;
ALTER TABLE api_keys DROP CONSTRAINT IF EXISTS api_keys_scopes_check;
ALTER TABLE api_keys ADD CONSTRAINT api_keys_scopes_check
    CHECK (scopes <@ ARRAY['full', 'read', 'mcp', 'context', 'sync', 'scim', 'addin', 'agent']::text[] AND cardinality(scopes) > 0);
ALTER TABLE api_keys DROP CONSTRAINT IF EXISTS api_keys_agent_scope;
ALTER TABLE api_keys ADD CONSTRAINT api_keys_agent_scope
    CHECK ((agent_id IS NULL AND NOT ('agent' = ANY (scopes))) OR (agent_id IS NOT NULL AND scopes = ARRAY['agent']::text[]));

-- Some clients' guidelines forbid AI on their matters: agents neither read nor propose there.
ALTER TABLE matters ADD COLUMN IF NOT EXISTS agents_allowed BOOLEAN NOT NULL DEFAULT true;

-- The record itself says it came through an agent's proposal.
ALTER TABLE matter_notes ADD COLUMN IF NOT EXISTS via_proposal TEXT;
ALTER TABLE court_deadlines ADD COLUMN IF NOT EXISTS via_proposal TEXT;
ALTER TABLE matter_events ADD COLUMN IF NOT EXISTS via_proposal TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS via_proposal TEXT;

INSERT INTO role_permissions (firm_id, role_key, permission)
SELECT r.firm_id, r.role_key, 'agents.manage' FROM firm_roles r WHERE r.role_key = 'firm_admin'
ON CONFLICT DO NOTHING;
