-- Plan 25, part A: sign-in tied to the identity provider's own id, API keys with a scope and an end, and one-time
-- tickets that let an Office add-in sign in through the browser session. Additive only (the database is shared).

-- A person's account at the firm's identity provider, remembered at first sign-in. Afterwards sign-in finds the person
-- by (issuer, subject), which the provider never reassigns, instead of by email, which an administrator can change.
CREATE TABLE IF NOT EXISTS member_identities (
    issuer        TEXT NOT NULL,
    subject       TEXT NOT NULL,
    member_id     TEXT NOT NULL REFERENCES members(member_id) ON DELETE CASCADE,
    tenant_id     TEXT,
    email_at_link TEXT,
    linked_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (issuer, subject)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_member_identities_member ON member_identities (issuer, member_id);

-- API keys: what they may do, until when, what they are for, and when they were last used.
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS key_id       TEXT;
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS label        TEXT NOT NULL DEFAULT '';
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS scope        TEXT NOT NULL DEFAULT 'full';
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS expires_at   TIMESTAMPTZ;
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS revoked_at   TIMESTAMPTZ;
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS last_used_at TIMESTAMPTZ;
UPDATE api_keys SET key_id = 'KEY-' || substr(key_hash, 1, 12) WHERE key_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_api_keys_key_id ON api_keys (key_id);
DO $$ BEGIN
    ALTER TABLE api_keys ADD CONSTRAINT api_keys_scope_check CHECK (scope IN ('full', 'read', 'mcp', 'addin'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- One-time tickets: the signed-in browser asks for one, an Office add-in exchanges it once for a session of its own.
CREATE TABLE IF NOT EXISTS auth_handoff_tickets (
    ticket_hash TEXT PRIMARY KEY,
    member_id   TEXT NOT NULL REFERENCES members(member_id) ON DELETE CASCADE,
    purpose     TEXT NOT NULL DEFAULT 'addin',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,
    used_at     TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_auth_handoff_expiry ON auth_handoff_tickets (expires_at);

-- Sessions made for an add-in are told apart from browser sessions (they are sent as a bearer token, not a cookie).
ALTER TABLE auth_sessions ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'browser';
