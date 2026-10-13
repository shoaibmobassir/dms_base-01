-- Roles a law firm expects, and what each allows (plan 21, S11). Additive and safe to re-run.

ALTER TABLE firm_roles ADD COLUMN IF NOT EXISTS is_system BOOLEAN NOT NULL DEFAULT true;

INSERT INTO firm_roles (role_key, name, description) VALUES
    ('records_manager', 'Records manager', 'Closed files, retention, legal holds and disposal.'),
    ('paralegal', 'Paralegal', 'Works on matters they can access.'),
    ('read_only', 'Read-only', 'Can open what they are given access to; cannot add or change anything.')
ON CONFLICT (role_key) DO NOTHING;

-- "Add and change content": every working role has it. A person whose roles all lack it is read-only.
INSERT INTO role_permissions (role_key, permission)
SELECT role_key, 'content.edit' FROM firm_roles WHERE role_key <> 'read_only'
ON CONFLICT DO NOTHING;

INSERT INTO role_permissions (role_key, permission) VALUES
    ('records_manager', 'clients.create'), ('records_manager', 'matters.create'), ('records_manager', 'matters.delete'),
    ('records_manager', 'audit.read'), ('records_manager', 'documents.release_checkout')
ON CONFLICT DO NOTHING;
