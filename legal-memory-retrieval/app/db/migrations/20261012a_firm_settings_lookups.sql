-- Plan 21 S2: firm settings and admin-editable pick-lists. Additive; safe to re-run.

-- Firm-wide settings a firm admin changes in the app (defaults live in app/firm/settings.py;
-- a row exists only for a setting that was changed).
CREATE TABLE IF NOT EXISTS firm_settings (
    key        TEXT PRIMARY KEY,
    value      JSONB NOT NULL,
    updated_by TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Pick-lists: document classes, statuses, matter types, practice areas, courts, and any
-- list the firm adds for its own profile fields.
CREATE TABLE IF NOT EXISTS lookup_lists (
    list_key    TEXT PRIMARY KEY CHECK (list_key ~ '^[a-z][a-z0-9_]{1,48}$'),
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    is_system   BOOLEAN NOT NULL DEFAULT false,  -- shipped with the product: cannot be deleted
    is_locked   BOOLEAN NOT NULL DEFAULT false,  -- the code depends on its values: relabel only
    created_by  TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS lookup_values (
    list_key         TEXT NOT NULL REFERENCES lookup_lists (list_key) ON DELETE CASCADE,
    value_key        TEXT NOT NULL CHECK (value_key ~ '^[a-z0-9][a-z0-9_]{0,63}$'),
    label            TEXT NOT NULL CHECK (length(btrim(label)) BETWEEN 1 AND 200),
    parent_value_key TEXT,                       -- e.g. a subclass under its class (same list)
    sort_order       INTEGER NOT NULL DEFAULT 0,
    active           BOOLEAN NOT NULL DEFAULT true,  -- retired values stay for old records
    attrs            JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by       TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (list_key, value_key)
);
CREATE UNIQUE INDEX IF NOT EXISTS lookup_values_label_uq ON lookup_values (list_key, lower(btrim(label)));
CREATE INDEX IF NOT EXISTS lookup_values_order_idx ON lookup_values (list_key, sort_order, label);

INSERT INTO lookup_lists (list_key, name, description, is_system, is_locked) VALUES
    ('document_class',  'Document classes',   'What kind of document this is. Drives retention and default status.', true, false),
    ('document_status', 'Document statuses',  'Where a document is in its life.', true, false),
    ('confidentiality', 'Confidentiality',    'How sensitive a document or matter is.', true, false),
    ('matter_type',     'Matter types',       'The kind of work a matter is.', true, false),
    ('practice_area',   'Practice areas',     'The practice group a matter belongs to.', true, false),
    ('matter_status',   'Matter statuses',    'A matter''s lifecycle. The steps are fixed; the wording can change.', true, true),
    ('client_type',     'Client types',       'What kind of client this is.', true, false),
    ('court',           'Courts and forums',  'Courts, tribunals and arbitral institutions.', true, false)
ON CONFLICT (list_key) DO NOTHING;

INSERT INTO lookup_values (list_key, value_key, label, sort_order) VALUES
    ('document_class', 'pleading', 'Pleading', 10),
    ('document_class', 'written_submission', 'Written submission', 20),
    ('document_class', 'order_judgment', 'Order / judgment', 30),
    ('document_class', 'evidence', 'Evidence / exhibit', 40),
    ('document_class', 'contract', 'Contract', 50),
    ('document_class', 'opinion', 'Opinion', 60),
    ('document_class', 'research_memo', 'Research memo', 70),
    ('document_class', 'correspondence', 'Correspondence', 80),
    ('document_class', 'email', 'Email', 90),
    ('document_class', 'note', 'Note', 100),
    ('document_class', 'invoice', 'Invoice', 110),
    ('document_class', 'internal', 'Internal', 120),
    ('document_status', 'draft', 'Draft', 10),
    ('document_status', 'final', 'Final', 20),
    ('document_status', 'executed', 'Executed', 30),
    ('document_status', 'filed', 'Filed', 40),
    ('document_status', 'superseded', 'Superseded', 50),
    ('confidentiality', 'normal', 'Normal', 10),
    ('confidentiality', 'confidential', 'Confidential', 20),
    ('confidentiality', 'privileged', 'Privileged', 30),
    ('confidentiality', 'restricted', 'Restricted', 40),
    ('matter_type', 'litigation', 'Litigation', 10),
    ('matter_type', 'arbitration', 'Arbitration', 20),
    ('matter_type', 'advisory', 'Advisory', 30),
    ('matter_type', 'transaction', 'Transaction', 40),
    ('matter_type', 'regulatory', 'Regulatory', 50),
    ('matter_type', 'intellectual_property', 'Intellectual property', 60),
    ('matter_type', 'employment', 'Employment', 70),
    ('matter_status', 'pending', 'Pending', 10),
    ('matter_status', 'open', 'Open', 20),
    ('matter_status', 'on_hold', 'On hold', 30),
    ('matter_status', 'closed', 'Closed', 40),
    ('matter_status', 'archived', 'Archived', 50),
    ('client_type', 'company', 'Company', 10),
    ('client_type', 'individual', 'Individual', 20),
    ('client_type', 'government', 'Government', 30),
    ('client_type', 'other', 'Other', 40),
    ('court', 'supreme_court_of_india', 'Supreme Court of India', 10),
    ('court', 'delhi_high_court', 'Delhi High Court', 20),
    ('court', 'bombay_high_court', 'Bombay High Court', 30),
    ('court', 'madras_high_court', 'Madras High Court', 40),
    ('court', 'calcutta_high_court', 'Calcutta High Court', 50),
    ('court', 'karnataka_high_court', 'Karnataka High Court', 60),
    ('court', 'telangana_high_court', 'Telangana High Court', 70),
    ('court', 'gujarat_high_court', 'Gujarat High Court', 80),
    ('court', 'nclt', 'National Company Law Tribunal', 200),
    ('court', 'nclat', 'National Company Law Appellate Tribunal', 210),
    ('court', 'ncdrc', 'National Consumer Disputes Redressal Commission', 220),
    ('court', 'aptel', 'Appellate Tribunal for Electricity', 230),
    ('court', 'sat', 'Securities Appellate Tribunal', 240),
    ('court', 'itat', 'Income Tax Appellate Tribunal', 250),
    ('court', 'cci', 'Competition Commission of India', 260),
    ('court', 'district_court', 'District court', 400),
    ('court', 'arbitral_tribunal_ad_hoc', 'Arbitral tribunal (ad hoc)', 500),
    ('court', 'diac', 'Delhi International Arbitration Centre', 510),
    ('court', 'mcia', 'Mumbai Centre for International Arbitration', 520),
    ('court', 'siac', 'Singapore International Arbitration Centre', 530),
    ('court', 'icc', 'ICC International Court of Arbitration', 540),
    ('court', 'lcia', 'London Court of International Arbitration', 550)
ON CONFLICT DO NOTHING;

-- Values already on records stay pickable: every distinct value in use joins its list.
INSERT INTO lookup_values (list_key, value_key, label, sort_order)
SELECT list_key, left(btrim(regexp_replace(lower(label), '[^a-z0-9]+', '_', 'g'), '_'), 64), label, 1000
FROM (
    SELECT DISTINCT 'practice_area' AS list_key, btrim(practice_area) AS label FROM matters WHERE btrim(coalesce(practice_area, '')) <> ''
    UNION
    SELECT DISTINCT 'matter_type', btrim(matter_type) FROM matters WHERE btrim(coalesce(matter_type, '')) <> ''
    UNION
    SELECT DISTINCT 'court', btrim(court) FROM matters WHERE btrim(coalesce(court, '')) <> ''
    UNION
    SELECT DISTINCT 'document_class', btrim(document_type) FROM documents WHERE btrim(coalesce(document_type, '')) <> ''
) used
WHERE left(btrim(regexp_replace(lower(label), '[^a-z0-9]+', '_', 'g'), '_'), 64) ~ '^[a-z0-9][a-z0-9_]{0,63}$'
ON CONFLICT DO NOTHING;
