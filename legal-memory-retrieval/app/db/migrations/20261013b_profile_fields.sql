-- Plan 21 S5: profile fields. What a firm records about a matter, a document or a client,
-- beyond the handful of built-in columns: fields we ship plus fields the firm defines.
-- Additive; safe to re-run.

CREATE TABLE IF NOT EXISTS profile_fields (
    scope           TEXT NOT NULL CHECK (scope IN ('matter', 'document', 'client')),
    field_key       TEXT NOT NULL CHECK (field_key ~ '^[a-z][a-z0-9_]{1,48}$'),
    label           TEXT NOT NULL CHECK (length(btrim(label)) BETWEEN 1 AND 120),
    help            TEXT NOT NULL DEFAULT '',
    kind            TEXT NOT NULL CHECK (kind IN ('text', 'long_text', 'number', 'money', 'date', 'yes_no',
                                                   'choice', 'multi_choice', 'person', 'list')),
    lookup_list_key TEXT REFERENCES lookup_lists (list_key),   -- for choice / multi_choice
    section         TEXT NOT NULL DEFAULT 'Details',            -- heading the field sits under
    required        BOOLEAN NOT NULL DEFAULT false,
    -- Only for some kinds of matter (e.g. forum fields for disputes): matter_type values; empty = always.
    applies_to      TEXT[] NOT NULL DEFAULT '{}',
    show_in_list    BOOLEAN NOT NULL DEFAULT false,
    is_system       BOOLEAN NOT NULL DEFAULT false,             -- shipped with the product: cannot be deleted
    active          BOOLEAN NOT NULL DEFAULT true,              -- retired fields keep their old values
    sort_order      INTEGER NOT NULL DEFAULT 0,
    created_by      TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (scope, field_key),
    CHECK ((kind IN ('choice', 'multi_choice')) = (lookup_list_key IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS profile_fields_order_idx ON profile_fields (scope, sort_order, label);

-- Values live with the record. JSONB keeps one row per matter/document/client (no join per
-- field), is validated against profile_fields on every write, and is indexed for lookups.
ALTER TABLE matters   ADD COLUMN IF NOT EXISTS profile JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE clients   ADD COLUMN IF NOT EXISTS profile JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS profile JSONB NOT NULL DEFAULT '{}'::jsonb;
CREATE INDEX IF NOT EXISTS matters_profile_gin   ON matters   USING gin (profile jsonb_path_ops);
CREATE INDEX IF NOT EXISTS clients_profile_gin   ON clients   USING gin (profile jsonb_path_ops);
CREATE INDEX IF NOT EXISTS documents_profile_gin ON documents USING gin (profile jsonb_path_ops);

INSERT INTO lookup_lists (list_key, name, description, is_system) VALUES
    ('client_role',  'Our client''s role',  'Which side of the matter the firm''s client is on.', true),
    ('matter_stage', 'Matter stages',       'How far a dispute or transaction has progressed.', true),
    ('currency',     'Currencies',          'Currencies used for claim and deal values.', true)
ON CONFLICT (list_key) DO NOTHING;

INSERT INTO lookup_values (list_key, value_key, label, sort_order) VALUES
    ('client_role', 'claimant', 'Claimant / plaintiff', 10),
    ('client_role', 'respondent', 'Respondent / defendant', 20),
    ('client_role', 'petitioner', 'Petitioner', 30),
    ('client_role', 'appellant', 'Appellant', 40),
    ('client_role', 'intervener', 'Intervener', 50),
    ('client_role', 'buyer', 'Buyer / acquirer', 60),
    ('client_role', 'seller', 'Seller / target', 70),
    ('client_role', 'lender', 'Lender', 80),
    ('client_role', 'borrower', 'Borrower', 90),
    ('client_role', 'investor', 'Investor', 100),
    ('client_role', 'adviser', 'Advised party', 110),
    ('matter_stage', 'pre_action', 'Pre-action', 10),
    ('matter_stage', 'pleadings', 'Pleadings', 20),
    ('matter_stage', 'evidence', 'Evidence', 30),
    ('matter_stage', 'arguments', 'Arguments', 40),
    ('matter_stage', 'reserved', 'Reserved for orders', 50),
    ('matter_stage', 'decided', 'Decided', 60),
    ('matter_stage', 'appeal', 'On appeal', 70),
    ('matter_stage', 'execution', 'Execution', 80),
    ('matter_stage', 'due_diligence', 'Due diligence', 110),
    ('matter_stage', 'negotiation', 'Negotiation', 120),
    ('matter_stage', 'signing', 'Signing', 130),
    ('matter_stage', 'closing', 'Closing', 140),
    ('matter_stage', 'post_closing', 'Post-closing', 150),
    ('currency', 'inr', 'INR', 10),
    ('currency', 'usd', 'USD', 20),
    ('currency', 'eur', 'EUR', 30),
    ('currency', 'gbp', 'GBP', 40),
    ('currency', 'sgd', 'SGD', 50),
    ('currency', 'aed', 'AED', 60)
ON CONFLICT DO NOTHING;

INSERT INTO profile_fields (scope, field_key, label, help, kind, lookup_list_key, section, applies_to, show_in_list, is_system, sort_order) VALUES
    -- Parties
    ('matter', 'client_role',       'Our client''s role',   '', 'choice', 'client_role', 'Parties', '{}', false, true, 10),
    ('matter', 'opposing_counsel',  'Opposing counsel',     'The firm or advocate acting for the other side.', 'text', NULL, 'Parties', '{}', false, true, 20),
    ('matter', 'related_parties',   'Related parties',      'Others with an interest: guarantors, group companies, co-defendants.', 'list', NULL, 'Parties', '{}', false, true, 30),
    ('matter', 'co_counsel',        'Co-counsel',           'Other counsel working with us.', 'list', NULL, 'Parties', '{}', false, true, 40),
    -- Forum (disputes)
    ('matter', 'case_number',       'Case number',          'As the court or tribunal writes it, e.g. CS(COMM) 123/2024.', 'text', NULL, 'Forum', '{}', true, true, 110),
    ('matter', 'bench',             'Bench / judge / tribunal', '', 'text', NULL, 'Forum', '{}', false, true, 120),
    ('matter', 'stage',             'Stage',                '', 'choice', 'matter_stage', 'Forum', '{}', true, true, 130),
    ('matter', 'filing_date',       'Filed on',             '', 'date', NULL, 'Forum', '{}', false, true, 140),
    ('matter', 'next_hearing_date', 'Next hearing',         'Kept here for quick reference; court dates and reminders live in the calendar.', 'date', NULL, 'Forum', '{}', true, true, 150),
    -- Commercial (transactions)
    ('matter', 'counterparty',      'Counterparty',         '', 'text', NULL, 'Commercial', '{}', false, true, 210),
    ('matter', 'deal_value',        'Deal value',           '', 'money', NULL, 'Commercial', '{}', false, true, 220),
    ('matter', 'currency',          'Currency',             'For the claim amount and deal value.', 'choice', 'currency', 'Commercial', '{}', false, true, 230),
    ('matter', 'signing_date',      'Signing date',         '', 'date', NULL, 'Commercial', '{}', false, true, 240),
    ('matter', 'completion_date',   'Completion date',      '', 'date', NULL, 'Commercial', '{}', false, true, 250),
    -- Engagement
    ('matter', 'originating_partner', 'Originating partner', 'Who brought the work in.', 'person', NULL, 'Engagement', '{}', false, true, 310),
    ('matter', 'engagement_ref',    'Engagement letter reference', '', 'text', NULL, 'Engagement', '{}', false, true, 320),
    ('matter', 'billing_code',      'Billing code',         'The code this matter has in the billing system.', 'text', NULL, 'Engagement', '{}', false, true, 330),
    ('matter', 'client_reference',  'Client''s reference',  'The client''s own file or purchase-order number.', 'text', NULL, 'Engagement', '{}', false, true, 340),
    ('matter', 'previous_system_ref', 'Number in the previous system', 'Carried over when the file was migrated.', 'text', NULL, 'Engagement', '{}', false, true, 350),
    ('matter', 'confidentiality',   'Confidentiality',      '', 'choice', 'confidentiality', 'Engagement', '{}', false, true, 360),
    ('matter', 'tags',              'Tags',                 '', 'list', NULL, 'Engagement', '{}', false, true, 370),
    -- Clients
    ('client', 'client_type',       'Client type',          '', 'choice', 'client_type', 'Details', '{}', false, true, 10),
    ('client', 'client_group',      'Client group',         'The parent or group this client belongs to.', 'text', NULL, 'Details', '{}', false, true, 20),
    ('client', 'relationship_partner', 'Relationship partner', '', 'person', NULL, 'Details', '{}', false, true, 30),
    ('client', 'registration_number', 'Registration number (CIN / LLPIN)', '', 'text', NULL, 'Identifiers', '{}', false, true, 110),
    ('client', 'tax_id',            'Tax number (PAN / GSTIN)', '', 'text', NULL, 'Identifiers', '{}', false, true, 120),
    ('client', 'billing_address',   'Billing address',      '', 'long_text', NULL, 'Contact', '{}', false, true, 210),
    ('client', 'contact_name',      'Main contact',         '', 'text', NULL, 'Contact', '{}', false, true, 220),
    ('client', 'contact_email',     'Main contact email',   '', 'text', NULL, 'Contact', '{}', false, true, 230),
    ('client', 'contact_phone',     'Main contact phone',   '', 'text', NULL, 'Contact', '{}', false, true, 240),
    ('client', 'previous_system_ref', 'Number in the previous system', '', 'text', NULL, 'Identifiers', '{}', false, true, 130)
ON CONFLICT (scope, field_key) DO NOTHING;
