-- Email as records of a matter (plan 21, S13a). Additive and safe to re-run.

-- One row per filed message, beside the document that holds it. The document carries the file, the text,
-- the versions and the access; this says what it is as a message.
CREATE TABLE IF NOT EXISTS emails (
    document_id      TEXT PRIMARY KEY REFERENCES documents (document_id) ON DELETE CASCADE,
    matter_id        TEXT REFERENCES matters (matter_id) ON DELETE CASCADE,
    message_id       TEXT NOT NULL,           -- the sender's id for the message (or one made from its content)
    thread_key       TEXT NOT NULL,           -- the same for every message of one conversation
    in_reply_to      TEXT,
    subject          TEXT NOT NULL DEFAULT '',
    base_subject     TEXT NOT NULL DEFAULT '', -- lower-case, without Re:/Fw:
    from_name        TEXT NOT NULL DEFAULT '',
    from_address     TEXT NOT NULL DEFAULT '',
    to_list          JSONB NOT NULL DEFAULT '[]',
    cc_list          JSONB NOT NULL DEFAULT '[]',
    bcc_list         JSONB NOT NULL DEFAULT '[]',
    people           TEXT[] NOT NULL DEFAULT '{}',  -- every address on it, for "email with this person"
    sent_at          TIMESTAMPTZ,
    attachment_count INTEGER NOT NULL DEFAULT 0,
    source           TEXT NOT NULL DEFAULT 'upload' CHECK (source IN ('upload', 'address', 'sync', 'api')),
    filed_by         TEXT,
    filed_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_emails_matter_message ON emails (matter_id, lower(message_id));
CREATE INDEX IF NOT EXISTS idx_emails_thread ON emails (matter_id, thread_key);
CREATE INDEX IF NOT EXISTS idx_emails_people ON emails USING gin (people);
CREATE INDEX IF NOT EXISTS idx_emails_sent ON emails (matter_id, sent_at DESC);
