-- Sharing outside the firm (plan 21, S15): links to read documents, and links to send files in.
-- Additive and safe to re-run.

CREATE TABLE IF NOT EXISTS share_links (
    link_id        TEXT PRIMARY KEY,
    token_hash     TEXT NOT NULL UNIQUE,       -- the fingerprint of the link's address; the address itself is never stored
    kind           TEXT NOT NULL CHECK (kind IN ('share', 'upload')),
    matter_id      TEXT NOT NULL REFERENCES matters (matter_id) ON DELETE CASCADE,
    folder_path    TEXT NOT NULL DEFAULT '',   -- upload requests: where the files land
    title          TEXT NOT NULL DEFAULT '',
    note           TEXT NOT NULL DEFAULT '',
    recipient      TEXT NOT NULL DEFAULT '',
    passcode_hash  TEXT,
    allow_download BOOLEAN NOT NULL DEFAULT false,
    max_files      INTEGER,
    files_received INTEGER NOT NULL DEFAULT 0,
    created_by     TEXT NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at     TIMESTAMPTZ NOT NULL,
    revoked_at     TIMESTAMPTZ,
    revoked_by     TEXT,
    uses           INTEGER NOT NULL DEFAULT 0,
    last_used_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_share_links_matter ON share_links (matter_id, created_at DESC);

CREATE TABLE IF NOT EXISTS share_link_documents (
    link_id     TEXT NOT NULL REFERENCES share_links (link_id) ON DELETE CASCADE,
    document_id TEXT NOT NULL REFERENCES documents (document_id) ON DELETE CASCADE,
    PRIMARY KEY (link_id, document_id)
);
CREATE INDEX IF NOT EXISTS idx_share_link_documents_doc ON share_link_documents (document_id);

-- Every opening, view, download, upload and refused attempt, with where it came from.
CREATE TABLE IF NOT EXISTS share_link_events (
    seq         BIGSERIAL PRIMARY KEY,
    link_id     TEXT NOT NULL REFERENCES share_links (link_id) ON DELETE CASCADE,
    at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    action      TEXT NOT NULL,
    document_id TEXT,
    ip          TEXT NOT NULL DEFAULT '',
    detail      JSONB NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_share_link_events_link ON share_link_events (link_id, seq DESC);
