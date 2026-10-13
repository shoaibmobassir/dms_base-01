-- Email sent to a matter (plan 21, S13b). Additive and safe to re-run.

-- The secret part of a matter's own email address. Made the first time someone asks for the address.
ALTER TABLE matters ADD COLUMN IF NOT EXISTS filing_token TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS uq_matters_filing_token ON matters (filing_token) WHERE filing_token IS NOT NULL;

-- Messages that arrived but could not be filed by themselves, with the reason. The content is kept only while
-- the message waits: once it is filed (it then lives in the matter) or discarded, ``raw`` is cleared.
CREATE TABLE IF NOT EXISTS mail_inbox (
    inbox_id          TEXT PRIMARY KEY,
    received_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    raw               BYTEA,
    sender_address    TEXT NOT NULL DEFAULT '',
    sender_member_id  TEXT REFERENCES members (member_id) ON DELETE SET NULL,
    recipients        TEXT[] NOT NULL DEFAULT '{}',
    subject           TEXT NOT NULL DEFAULT '',
    message_id        TEXT,
    sent_at           TIMESTAMPTZ,
    matter_id         TEXT REFERENCES matters (matter_id) ON DELETE SET NULL,
    reason            TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'filed', 'discarded')),
    filed_document_id TEXT,
    decided_by        TEXT,
    decided_at        TIMESTAMPTZ,
    decision_note     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_mail_inbox_status ON mail_inbox (status, received_at DESC);
CREATE INDEX IF NOT EXISTS idx_mail_inbox_sender ON mail_inbox (sender_member_id, status);
