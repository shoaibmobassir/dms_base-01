-- Plan 21 S7: document profiles. What the firm records about a document (class, status,
-- dates, confidentiality, parties, references), given at upload, inherited from the folder,
-- editable one at a time or in bulk. Additive; safe to re-run.

-- What the uploader said about a batch of files: applied to every document it creates.
ALTER TABLE upload_batches ADD COLUMN IF NOT EXISTS profile JSONB NOT NULL DEFAULT '{}'::jsonb;

-- A folder can say what a document filed into it starts as.
ALTER TABLE workspace_folders ADD COLUMN IF NOT EXISTS default_class TEXT;
ALTER TABLE workspace_folders ADD COLUMN IF NOT EXISTS default_profile JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE matter_template_folders ADD COLUMN IF NOT EXISTS default_class TEXT;

CREATE INDEX IF NOT EXISTS idx_docs_status ON documents (status);
CREATE INDEX IF NOT EXISTS idx_docs_doc_date ON documents (doc_date);

INSERT INTO lookup_lists (list_key, name, description, is_system) VALUES
    ('language', 'Languages', 'The language a document is written in.', true)
ON CONFLICT (list_key) DO NOTHING;

INSERT INTO lookup_values (list_key, value_key, label, sort_order) VALUES
    ('language', 'en', 'English', 10),
    ('language', 'hi', 'Hindi', 20),
    ('language', 'mr', 'Marathi', 30),
    ('language', 'gu', 'Gujarati', 40),
    ('language', 'ta', 'Tamil', 50),
    ('language', 'te', 'Telugu', 60),
    ('language', 'kn', 'Kannada', 70),
    ('language', 'bn', 'Bengali', 80),
    ('language', 'ml', 'Malayalam', 90),
    ('language', 'pa', 'Punjabi', 100),
    ('language', 'other', 'Other', 900)
ON CONFLICT DO NOTHING;

INSERT INTO profile_fields (scope, field_key, label, help, kind, lookup_list_key, section, show_in_list, is_system, sort_order) VALUES
    ('document', 'description',       'Description',        'A sentence on what this document is, for people who find it later.', 'long_text', NULL, 'About', false, true, 10),
    ('document', 'confidentiality',   'Confidentiality',    '', 'choice', 'confidentiality', 'About', true, true, 20),
    ('document', 'privileged',        'Privileged',         'Legally privileged: advice or work product.', 'yes_no', NULL, 'About', false, true, 30),
    ('document', 'language',          'Language',           '', 'choice', 'language', 'About', false, true, 40),
    ('document', 'parties',           'Parties',            'Who the document is between or about.', 'list', NULL, 'About', false, true, 50),
    ('document', 'executed_on',       'Signed on',          '', 'date', NULL, 'Dates', false, true, 110),
    ('document', 'effective_on',      'Effective from',     '', 'date', NULL, 'Dates', false, true, 120),
    ('document', 'expires_on',        'Expires on',         '', 'date', NULL, 'Dates', false, true, 130),
    ('document', 'filed_on',          'Filed in court on',  '', 'date', NULL, 'Filing', false, true, 210),
    ('document', 'court_filing_ref',  'Court filing number', 'Diary, filing or exhibit number.', 'text', NULL, 'Filing', false, true, 220),
    ('document', 'received_from',     'Received from',      'Who sent it to the firm.', 'text', NULL, 'Source', false, true, 310),
    ('document', 'received_on',       'Received on',        '', 'date', NULL, 'Source', false, true, 320),
    ('document', 'previous_system_ref', 'Number in the previous system', 'Carried over when the document was migrated.', 'text', NULL, 'Source', false, true, 330)
ON CONFLICT (scope, field_key) DO NOTHING;

-- Email folders file email by default.
UPDATE matter_template_folders SET default_class = 'Email' WHERE purpose = 'email' AND default_class IS NULL;
UPDATE workspace_folders SET default_class = 'Email' WHERE purpose = 'email' AND default_class IS NULL;
