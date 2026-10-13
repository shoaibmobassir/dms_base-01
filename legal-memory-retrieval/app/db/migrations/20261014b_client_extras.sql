-- Client groups, contacts and merging (plan 23, pile 1). Additive and safe to re-run.

-- A client can belong to a parent (the group several entities roll up to).
ALTER TABLE clients ADD COLUMN IF NOT EXISTS parent_client_id TEXT REFERENCES clients (client_id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_clients_parent ON clients (parent_client_id) WHERE parent_client_id IS NOT NULL;

-- Two records for the same client, merged into one: the record that went away points at the one that stayed.
ALTER TABLE clients ADD COLUMN IF NOT EXISTS merged_into TEXT REFERENCES clients (client_id) ON DELETE SET NULL;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS merged_at TIMESTAMPTZ;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS merged_by TEXT;

-- The numbers a client used to have (after a merge both numbers still find it).
CREATE TABLE IF NOT EXISTS client_number_aliases (
    client_number TEXT PRIMARY KEY,
    client_id     TEXT NOT NULL REFERENCES clients (client_id) ON DELETE CASCADE,
    from_client   TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS client_contacts (
    contact_id TEXT PRIMARY KEY,
    client_id  TEXT NOT NULL REFERENCES clients (client_id) ON DELETE CASCADE,
    name       TEXT NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
    title      TEXT NOT NULL DEFAULT '',
    email      TEXT NOT NULL DEFAULT '',
    phone      TEXT NOT NULL DEFAULT '',
    notes      TEXT NOT NULL DEFAULT '',
    is_primary BOOLEAN NOT NULL DEFAULT false,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_client_contacts_client ON client_contacts (client_id);
CREATE INDEX IF NOT EXISTS idx_client_contacts_email ON client_contacts (lower(email)) WHERE email <> '';
