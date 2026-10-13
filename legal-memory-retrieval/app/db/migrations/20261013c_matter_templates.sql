-- Plan 21 S6: matter templates. A template gives a new matter its folder tree and its
-- starting values (who can see it, profile fields), so every litigation file or deal file
-- in the firm is laid out the same way. Additive; safe to re-run.

CREATE TABLE IF NOT EXISTS matter_templates (
    template_id     TEXT PRIMARY KEY,
    name            TEXT NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 120),
    description     TEXT NOT NULL DEFAULT '',
    -- Offered first for these matter types (their names); empty = offered for every type.
    matter_types    TEXT[] NOT NULL DEFAULT '{}',
    -- Who can see a matter made from it: open | team | restricted; NULL = the firm's setting.
    access_mode     TEXT CHECK (access_mode IN ('open', 'team', 'restricted')),
    -- Profile values a new matter starts with ({field_key: value}), validated when applied.
    default_profile JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_system       BOOLEAN NOT NULL DEFAULT false,
    active          BOOLEAN NOT NULL DEFAULT true,
    sort_order      INTEGER NOT NULL DEFAULT 0,
    created_by      TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS matter_templates_name_uq ON matter_templates (lower(btrim(name)));

CREATE TABLE IF NOT EXISTS matter_template_folders (
    template_id TEXT NOT NULL REFERENCES matter_templates (template_id) ON DELETE CASCADE,
    path        TEXT NOT NULL CHECK (length(path) BETWEEN 1 AND 500),
    -- with_matter: made when the matter is created. optional: offered later ("add folders").
    creation    TEXT NOT NULL DEFAULT 'with_matter' CHECK (creation IN ('with_matter', 'optional')),
    -- What the folder is for; decides the class a document filed there starts with.
    purpose     TEXT NOT NULL DEFAULT 'documents' CHECK (purpose IN ('documents', 'email')),
    -- A fixed folder cannot be renamed or removed by the matter team (only by whoever manages the matter).
    fixed       BOOLEAN NOT NULL DEFAULT false,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (template_id, path)
);

ALTER TABLE matters ADD COLUMN IF NOT EXISTS template_id TEXT;

-- Folders remember where they came from, so a fixed template folder can be protected and
-- the workbench can show email folders differently.
ALTER TABLE workspace_folders ADD COLUMN IF NOT EXISTS from_template TEXT;
ALTER TABLE workspace_folders ADD COLUMN IF NOT EXISTS fixed BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE workspace_folders ADD COLUMN IF NOT EXISTS purpose TEXT NOT NULL DEFAULT 'documents';

INSERT INTO matter_templates (template_id, name, description, matter_types, is_system, sort_order) VALUES
    ('TPL-LITIGATION',  'Litigation',  'Court and tribunal disputes.', '{Litigation}', true, 10),
    ('TPL-ARBITRATION', 'Arbitration', 'Domestic and international arbitration.', '{Arbitration}', true, 20),
    ('TPL-TRANSACTION', 'Transaction', 'Acquisitions, investments, financings and other deals.', '{Transaction}', true, 30),
    ('TPL-ADVISORY',    'Advisory',    'Opinions, advice and regulatory work.', '{Advisory,Regulatory}', true, 40),
    ('TPL-GENERAL',     'General',     'A small set of folders for anything else.', '{}', true, 90)
ON CONFLICT (template_id) DO NOTHING;

INSERT INTO matter_template_folders (template_id, path, creation, purpose, fixed, sort_order) VALUES
    ('TPL-LITIGATION', 'Engagement', 'with_matter', 'documents', true, 10),
    ('TPL-LITIGATION', 'Pleadings', 'with_matter', 'documents', true, 20),
    ('TPL-LITIGATION', 'Pleadings/Ours', 'with_matter', 'documents', false, 21),
    ('TPL-LITIGATION', 'Pleadings/Other side', 'with_matter', 'documents', false, 22),
    ('TPL-LITIGATION', 'Applications', 'with_matter', 'documents', false, 30),
    ('TPL-LITIGATION', 'Evidence', 'with_matter', 'documents', true, 40),
    ('TPL-LITIGATION', 'Evidence/Documents', 'with_matter', 'documents', false, 41),
    ('TPL-LITIGATION', 'Evidence/Witnesses', 'with_matter', 'documents', false, 42),
    ('TPL-LITIGATION', 'Orders and judgments', 'with_matter', 'documents', true, 50),
    ('TPL-LITIGATION', 'Hearings', 'with_matter', 'documents', false, 60),
    ('TPL-LITIGATION', 'Research', 'with_matter', 'documents', false, 70),
    ('TPL-LITIGATION', 'Correspondence', 'with_matter', 'email', true, 80),
    ('TPL-LITIGATION', 'Correspondence/Client', 'with_matter', 'email', false, 81),
    ('TPL-LITIGATION', 'Correspondence/Other side', 'with_matter', 'email', false, 82),
    ('TPL-LITIGATION', 'Correspondence/Court', 'with_matter', 'email', false, 83),
    ('TPL-LITIGATION', 'Drafts', 'with_matter', 'documents', false, 90),
    ('TPL-LITIGATION', 'Appeal', 'optional', 'documents', false, 100),
    ('TPL-LITIGATION', 'Execution', 'optional', 'documents', false, 110),
    ('TPL-LITIGATION', 'Settlement', 'optional', 'documents', false, 120),
    ('TPL-LITIGATION', 'Costs and bills', 'optional', 'documents', false, 130),

    ('TPL-ARBITRATION', 'Engagement', 'with_matter', 'documents', true, 10),
    ('TPL-ARBITRATION', 'Agreement and notices', 'with_matter', 'documents', true, 20),
    ('TPL-ARBITRATION', 'Tribunal', 'with_matter', 'documents', false, 30),
    ('TPL-ARBITRATION', 'Pleadings', 'with_matter', 'documents', true, 40),
    ('TPL-ARBITRATION', 'Pleadings/Ours', 'with_matter', 'documents', false, 41),
    ('TPL-ARBITRATION', 'Pleadings/Other side', 'with_matter', 'documents', false, 42),
    ('TPL-ARBITRATION', 'Evidence', 'with_matter', 'documents', true, 50),
    ('TPL-ARBITRATION', 'Evidence/Documents', 'with_matter', 'documents', false, 51),
    ('TPL-ARBITRATION', 'Evidence/Witnesses', 'with_matter', 'documents', false, 52),
    ('TPL-ARBITRATION', 'Evidence/Experts', 'with_matter', 'documents', false, 53),
    ('TPL-ARBITRATION', 'Procedural orders', 'with_matter', 'documents', true, 60),
    ('TPL-ARBITRATION', 'Hearings', 'with_matter', 'documents', false, 70),
    ('TPL-ARBITRATION', 'Award', 'with_matter', 'documents', true, 80),
    ('TPL-ARBITRATION', 'Research', 'with_matter', 'documents', false, 90),
    ('TPL-ARBITRATION', 'Correspondence', 'with_matter', 'email', true, 100),
    ('TPL-ARBITRATION', 'Correspondence/Client', 'with_matter', 'email', false, 101),
    ('TPL-ARBITRATION', 'Correspondence/Other side', 'with_matter', 'email', false, 102),
    ('TPL-ARBITRATION', 'Correspondence/Tribunal', 'with_matter', 'email', false, 103),
    ('TPL-ARBITRATION', 'Drafts', 'with_matter', 'documents', false, 110),
    ('TPL-ARBITRATION', 'Court proceedings', 'optional', 'documents', false, 120),
    ('TPL-ARBITRATION', 'Enforcement', 'optional', 'documents', false, 130),

    ('TPL-TRANSACTION', 'Engagement', 'with_matter', 'documents', true, 10),
    ('TPL-TRANSACTION', 'Structure and term sheet', 'with_matter', 'documents', false, 20),
    ('TPL-TRANSACTION', 'Due diligence', 'with_matter', 'documents', true, 30),
    ('TPL-TRANSACTION', 'Due diligence/Requests', 'with_matter', 'documents', false, 31),
    ('TPL-TRANSACTION', 'Due diligence/Documents received', 'with_matter', 'documents', false, 32),
    ('TPL-TRANSACTION', 'Due diligence/Report', 'with_matter', 'documents', false, 33),
    ('TPL-TRANSACTION', 'Transaction documents', 'with_matter', 'documents', true, 40),
    ('TPL-TRANSACTION', 'Transaction documents/Drafts', 'with_matter', 'documents', false, 41),
    ('TPL-TRANSACTION', 'Transaction documents/Other side''s drafts', 'with_matter', 'documents', false, 42),
    ('TPL-TRANSACTION', 'Transaction documents/Agreed forms', 'with_matter', 'documents', false, 43),
    ('TPL-TRANSACTION', 'Approvals and filings', 'with_matter', 'documents', false, 50),
    ('TPL-TRANSACTION', 'Conditions precedent', 'with_matter', 'documents', false, 60),
    ('TPL-TRANSACTION', 'Signing and closing', 'with_matter', 'documents', true, 70),
    ('TPL-TRANSACTION', 'Signing and closing/Executed', 'with_matter', 'documents', false, 71),
    ('TPL-TRANSACTION', 'Correspondence', 'with_matter', 'email', true, 80),
    ('TPL-TRANSACTION', 'Correspondence/Client', 'with_matter', 'email', false, 81),
    ('TPL-TRANSACTION', 'Correspondence/Other side', 'with_matter', 'email', false, 82),
    ('TPL-TRANSACTION', 'Post-closing', 'optional', 'documents', false, 90),
    ('TPL-TRANSACTION', 'Disclosure', 'optional', 'documents', false, 100),

    ('TPL-ADVISORY', 'Engagement', 'with_matter', 'documents', true, 10),
    ('TPL-ADVISORY', 'Instructions and facts', 'with_matter', 'documents', false, 20),
    ('TPL-ADVISORY', 'Research', 'with_matter', 'documents', false, 30),
    ('TPL-ADVISORY', 'Advice', 'with_matter', 'documents', true, 40),
    ('TPL-ADVISORY', 'Advice/Drafts', 'with_matter', 'documents', false, 41),
    ('TPL-ADVISORY', 'Advice/Issued', 'with_matter', 'documents', false, 42),
    ('TPL-ADVISORY', 'Regulator', 'optional', 'documents', false, 50),
    ('TPL-ADVISORY', 'Correspondence', 'with_matter', 'email', true, 60),

    ('TPL-GENERAL', 'Engagement', 'with_matter', 'documents', true, 10),
    ('TPL-GENERAL', 'Documents', 'with_matter', 'documents', false, 20),
    ('TPL-GENERAL', 'Drafts', 'with_matter', 'documents', false, 30),
    ('TPL-GENERAL', 'Correspondence', 'with_matter', 'email', true, 40)
ON CONFLICT DO NOTHING;
