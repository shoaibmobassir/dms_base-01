-- Playbooks keep every version; copies know when their origin moved on (plan 38, phase 5). Additive.
--
--   playbook_versions     every saved version of a playbook (body, columns, positions, asks, forum), by number.
--   playbooks.positions   [{topic, standard, fallback, walk_away}]: the firm's stance, used to judge reviews.
--   playbooks.asks        [{id, question, kind}]: facts to get from the lawyer before following the playbook.
--   playbooks.forum       legal systems the playbook applies to (empty: any).
--   playbooks.origin_version  for a copy: the origin's version it was made from or last brought up to date with.
--   tab_reviews.playbook_version  the version a review was started from.

ALTER TABLE playbooks ADD COLUMN IF NOT EXISTS positions JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE playbooks ADD COLUMN IF NOT EXISTS asks JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE playbooks ADD COLUMN IF NOT EXISTS forum TEXT[] NOT NULL DEFAULT '{}';
ALTER TABLE playbooks ADD COLUMN IF NOT EXISTS origin_version INTEGER;
ALTER TABLE tab_reviews ADD COLUMN IF NOT EXISTS playbook_version INTEGER;

CREATE TABLE IF NOT EXISTS playbook_versions (
    firm_id      TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    playbook_id  TEXT NOT NULL REFERENCES playbooks (playbook_id) ON DELETE CASCADE,
    version      INTEGER NOT NULL,
    title        TEXT NOT NULL,
    summary      TEXT,
    body_md      TEXT NOT NULL DEFAULT '',
    columns      JSONB NOT NULL DEFAULT '[]'::jsonb,
    positions    JSONB NOT NULL DEFAULT '[]'::jsonb,
    asks         JSONB NOT NULL DEFAULT '[]'::jsonb,
    forum        TEXT[] NOT NULL DEFAULT '{}',
    saved_by     TEXT,
    saved_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (playbook_id, version)
);

-- Every playbook as it stands now becomes its first kept version.
INSERT INTO playbook_versions (firm_id, playbook_id, version, title, summary, body_md, columns)
SELECT firm_id, playbook_id, version, title, summary, body_md, columns FROM playbooks
ON CONFLICT (playbook_id, version) DO NOTHING;
-- Copies made before this were made from their origin's current version as far as anyone can tell.
UPDATE playbooks c SET origin_version = o.version FROM playbooks o
WHERE c.origin_playbook_id = o.playbook_id AND c.origin_version IS NULL;

DO $$
BEGIN
    EXECUTE 'CREATE INDEX IF NOT EXISTS idx_playbook_versions_firm ON playbook_versions (firm_id)';
    EXECUTE 'ALTER TABLE playbook_versions ENABLE ROW LEVEL SECURITY';
    EXECUTE 'DROP POLICY IF EXISTS firm_isolation ON playbook_versions';
    EXECUTE $p$CREATE POLICY firm_isolation ON playbook_versions TO precentis_app
               USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
               WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$;
    EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON playbook_versions TO precentis_app';
END $$;
