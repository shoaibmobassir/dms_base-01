-- Plan 25, part B: mailboxes connected through Nango (self-hosted; it holds the OAuth tokens, Precentis keeps the
-- filing rules), folders or labels linked to matters, and the firm's administrator consent. Additive only.

-- A person's mailbox. The tokens live in Nango; Precentis keeps Nango's connection id and what the connection is for.
CREATE TABLE IF NOT EXISTS mail_connections (
    connection_id       TEXT PRIMARY KEY,                       -- MCN-…
    member_id           TEXT NOT NULL REFERENCES members(member_id) ON DELETE CASCADE,
    provider            TEXT NOT NULL CHECK (provider IN ('microsoft', 'google')),
    nango_connection_id TEXT UNIQUE,                             -- set when Nango reports the connection made
    mailbox_address     TEXT,
    status              TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'connected', 'error', 'disconnected')),
    error               TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    connected_at        TIMESTAMPTZ,
    disconnected_at     TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_mail_connections_member ON mail_connections (member_id, status);

-- A mail folder (Outlook) or label (Gmail) whose messages are filed into one matter, as the person who linked it.
CREATE TABLE IF NOT EXISTS mail_folder_links (
    link_id        TEXT PRIMARY KEY,                             -- MFL-…
    connection_id  TEXT NOT NULL REFERENCES mail_connections(connection_id) ON DELETE CASCADE,
    folder_id      TEXT NOT NULL,                                -- the provider's id for the folder or label
    folder_name    TEXT NOT NULL,
    matter_id      TEXT NOT NULL REFERENCES matters(matter_id),
    created_by     TEXT NOT NULL REFERENCES members(member_id),
    active         BOOLEAN NOT NULL DEFAULT true,
    cursor         TEXT,                                         -- Graph delta link / Gmail history id
    last_synced_at TIMESTAMPTZ,
    last_error     TEXT,
    filed_count    INTEGER NOT NULL DEFAULT 0,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at       TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_mail_folder_links_live ON mail_folder_links (connection_id, folder_id) WHERE active;
CREATE INDEX IF NOT EXISTS idx_mail_folder_links_matter ON mail_folder_links (matter_id) WHERE active;

-- Each provider message a link has dealt with, so a sync never fetches it twice (filing is also once per matter by
-- Message-ID, whatever the source).
CREATE TABLE IF NOT EXISTS mail_synced_messages (
    link_id             TEXT NOT NULL REFERENCES mail_folder_links(link_id) ON DELETE CASCADE,
    provider_message_id TEXT NOT NULL,
    document_id         TEXT,
    outcome             TEXT NOT NULL,                           -- filed, already_filed, refused, no_access, matter_not_open, unreadable
    synced_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (link_id, provider_message_id)
);

-- The firm's IT administrator approving the app for the whole tenant (Microsoft admin consent; for Google, the
-- Workspace administrator trusting the app, recorded by hand).
CREATE TABLE IF NOT EXISTS integration_consents (
    consent_id  TEXT PRIMARY KEY,                                -- CNS-…
    provider    TEXT NOT NULL CHECK (provider IN ('microsoft', 'google')),
    state_hash  TEXT UNIQUE,                                     -- the request we sent, until it comes back
    tenant_id   TEXT,
    status      TEXT NOT NULL DEFAULT 'requested' CHECK (status IN ('requested', 'granted', 'refused')),
    requested_by TEXT REFERENCES members(member_id),
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at  TIMESTAMPTZ,
    detail      JSONB NOT NULL DEFAULT '{}'::jsonb
);
