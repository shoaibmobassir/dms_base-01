-- Keys for programs, managed (plan 25 S3). A key now has an id, a label, a kind (a person's own tool, or a
-- program's service account), the scopes it may use, an optional expiry, and can be revoked. Only the hash of
-- the secret is kept; its first characters are kept to tell keys apart on screen. Existing keys keep working:
-- they get an id, the label "Earlier key", the person kind and every scope.
-- Safe to re-run.
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS key_id TEXT;
UPDATE api_keys SET key_id = 'KEY-' || upper(substr(key_hash, 1, 12)) WHERE key_id IS NULL;
ALTER TABLE api_keys ALTER COLUMN key_id SET NOT NULL;
ALTER TABLE api_keys ALTER COLUMN key_id SET DEFAULT 'KEY-' || upper(substr(md5(random()::text || clock_timestamp()::text), 1, 12));
ALTER TABLE api_keys DROP CONSTRAINT IF EXISTS api_keys_pkey;
ALTER TABLE api_keys ADD PRIMARY KEY (key_id);

ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS label        TEXT NOT NULL DEFAULT 'Earlier key';
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS kind         TEXT NOT NULL DEFAULT 'person';
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS scopes       TEXT[] NOT NULL DEFAULT '{full}';
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS prefix       TEXT;
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS expires_at   TIMESTAMPTZ;
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS revoked_at   TIMESTAMPTZ;
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS revoked_by   TEXT;
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS last_used_at TIMESTAMPTZ;
ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS created_by   TEXT;
ALTER TABLE api_keys ALTER COLUMN label SET DEFAULT 'Key';

ALTER TABLE api_keys DROP CONSTRAINT IF EXISTS api_keys_kind_check;
ALTER TABLE api_keys ADD CONSTRAINT api_keys_kind_check CHECK (kind IN ('person', 'service'));
ALTER TABLE api_keys DROP CONSTRAINT IF EXISTS api_keys_scopes_check;
ALTER TABLE api_keys ADD CONSTRAINT api_keys_scopes_check
    CHECK (scopes <@ ARRAY['full', 'read', 'mcp', 'sync', 'scim']::text[] AND cardinality(scopes) > 0);
CREATE INDEX IF NOT EXISTS idx_api_keys_live ON api_keys (member_id) WHERE revoked_at IS NULL;

-- A person's account that exists only to hold a program's key (practice-system sync, directory provisioning).
ALTER TABLE members ADD COLUMN IF NOT EXISTS is_service BOOLEAN NOT NULL DEFAULT false;

-- The role a directory-provisioning account holds: it may provision people and groups, and nothing else.
INSERT INTO firm_roles (firm_id, role_key, name, description, is_system)
SELECT firm_id, 'directory', 'Directory provisioning (service account)',
       'For the firm directory''s key, not a person: creates, updates and deactivates people and groups. Opens no documents.', true
FROM firms WHERE status <> 'system'
ON CONFLICT DO NOTHING;
INSERT INTO role_permissions (firm_id, role_key, permission)
SELECT firm_id, 'directory', 'scim.manage' FROM firm_roles WHERE role_key = 'directory'
ON CONFLICT DO NOTHING;
