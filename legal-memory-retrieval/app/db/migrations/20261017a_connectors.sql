-- Plan 26: document systems and other apps connected through Nango (Box, Google Drive, SharePoint, Dropbox, Egnyte,
-- iManage, NetDocuments, ...). Mailboxes keep their own tables (20261016b). Additive only.

-- A person's sign-in to one outside system. The tokens live in Nango; Precentis keeps Nango's connection id.
CREATE TABLE IF NOT EXISTS connector_connections (
    connection_id       TEXT PRIMARY KEY,                       -- CXN-…
    member_id           TEXT NOT NULL REFERENCES members(member_id) ON DELETE CASCADE,
    connector           TEXT NOT NULL,                          -- the catalogue key: box, googledrive, imanage, …
    nango_connection_id TEXT UNIQUE,                            -- set when Nango reports the connection made
    account_label       TEXT,                                   -- who it is signed in as, when the system says
    status              TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'connected', 'error', 'disconnected')),
    error               TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    connected_at        TIMESTAMPTZ,
    disconnected_at     TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_connector_connections_member ON connector_connections (member_id, status);

-- Every file brought in from an outside system: where it came from, who brought it, which document it became.
-- One row per (matter, system, outside id), so the same file is not brought in twice.
CREATE TABLE IF NOT EXISTS connector_imports (
    import_id    TEXT PRIMARY KEY,                              -- IMP-…
    matter_id    TEXT NOT NULL REFERENCES matters(matter_id),
    connector    TEXT NOT NULL,
    source_ref   TEXT NOT NULL,                                 -- the outside system's id for the file
    source_name  TEXT NOT NULL,
    document_id  TEXT REFERENCES documents(document_id) ON DELETE SET NULL,
    imported_by  TEXT NOT NULL REFERENCES members(member_id),
    imported_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (matter_id, connector, source_ref)
);
CREATE INDEX IF NOT EXISTS idx_connector_imports_document ON connector_imports (document_id);
