-- Matter rules (plan 21, S8b): who may open and delete matters, and matter numbers that are never reused.
-- Additive and safe to re-run.

-- What is left of a deleted matter: enough to answer "what happened to matter 00901-0015?" and to make
-- sure its number is never given to another matter.
CREATE TABLE IF NOT EXISTS matter_tombstones (
    matter_id        TEXT PRIMARY KEY,
    client_id        TEXT,
    client_matter_seq INTEGER,
    matter_number    TEXT,
    matter_code      TEXT,
    title            TEXT NOT NULL,
    status           TEXT,
    deleted_by       TEXT,
    deleted_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    reason           TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_matter_tombstones_client ON matter_tombstones (client_id);
CREATE INDEX IF NOT EXISTS idx_matter_tombstones_number ON matter_tombstones (lower(matter_number));

-- Administrators open matters for the firm (intake desks); deleting one is for administrators and Risk only.
INSERT INTO role_permissions (role_key, permission) VALUES
    ('firm_admin', 'matters.create'),
    ('firm_admin', 'matters.delete'),
    ('risk_compliance', 'matters.delete')
ON CONFLICT DO NOTHING;
