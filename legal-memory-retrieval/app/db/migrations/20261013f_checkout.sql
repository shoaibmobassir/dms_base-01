-- Check-out and check-in; official and locked versions (plan 21, S9). Additive and safe to re-run.

-- A person's claim on a document while they work on it outside the system. It lasts days and survives
-- closing the browser (document_locks, by contrast, is the minutes-long lock of an open editor window).
CREATE TABLE IF NOT EXISTS document_checkouts (
    document_id     TEXT PRIMARY KEY REFERENCES documents (document_id) ON DELETE CASCADE,
    member_id       TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    base_version_id TEXT,
    note            TEXT NOT NULL DEFAULT '',
    checked_out_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    due_at          TIMESTAMPTZ NOT NULL,
    reminded_at     TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_document_checkouts_member ON document_checkouts (member_id);
CREATE INDEX IF NOT EXISTS idx_document_checkouts_due ON document_checkouts (due_at);

-- Official: the version the matter relies on (at most one per document). Locked: kept exactly as it is.
ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS is_official BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS locked_at TIMESTAMPTZ;
ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS locked_by TEXT;
ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS lock_reason TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS uq_document_versions_official ON document_versions (document_id) WHERE is_official;

-- Ending someone else's check-out: the matter's managers can; administrators can firm-wide.
INSERT INTO role_permissions (role_key, permission) VALUES
    ('firm_admin', 'documents.release_checkout')
ON CONFLICT DO NOTHING;
