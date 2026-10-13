-- Keeping clients and matters in step with a practice system (plan 23, pile 2). Additive and safe to re-run.
--
-- A firm that opens clients and matters in its billing or practice system keeps doing so; that system tells
-- us, and each record here remembers which system it came from and what that system calls it. The documents
-- stay here; the money stays there.

ALTER TABLE clients ADD COLUMN IF NOT EXISTS source_system TEXT;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS source_id TEXT;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS source_synced_at TIMESTAMPTZ;
CREATE UNIQUE INDEX IF NOT EXISTS uq_clients_source ON clients (source_system, source_id) WHERE source_id IS NOT NULL;

ALTER TABLE matters ADD COLUMN IF NOT EXISTS source_system TEXT;
ALTER TABLE matters ADD COLUMN IF NOT EXISTS source_id TEXT;
ALTER TABLE matters ADD COLUMN IF NOT EXISTS source_synced_at TIMESTAMPTZ;
CREATE UNIQUE INDEX IF NOT EXISTS uq_matters_source ON matters (source_system, source_id) WHERE source_id IS NOT NULL;

-- The role a service account for such a system holds: it may bring clients and matters in, and nothing else.
-- It has no place on any matter, so its key cannot read or change a single document.
INSERT INTO firm_roles (role_key, name, description) VALUES
    ('integration', 'Integration (service account)', 'For another system''s key, not a person: brings clients and matters in. Opens no documents.')
ON CONFLICT (role_key) DO NOTHING;
INSERT INTO role_permissions (role_key, permission) VALUES
    ('integration', 'integrations.sync'), ('integration', 'clients.create'), ('integration', 'matters.create')
ON CONFLICT DO NOTHING;
