-- A person's own lists, and links between related documents (plan 21, S10). Additive and safe to re-run.
-- None of these grant access: every list is read through the access rules.

CREATE TABLE IF NOT EXISTS member_recents (
    member_id   TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    object_type TEXT NOT NULL CHECK (object_type IN ('document', 'matter')),
    object_id   TEXT NOT NULL,
    last_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    hits        INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (member_id, object_type, object_id)
);
CREATE INDEX IF NOT EXISTS idx_member_recents_last ON member_recents (member_id, object_type, last_at DESC);

CREATE TABLE IF NOT EXISTS member_favourites (
    member_id   TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    object_type TEXT NOT NULL CHECK (object_type IN ('document')),
    object_id   TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (member_id, object_type, object_id)
);

CREATE TABLE IF NOT EXISTS saved_searches (
    search_id  TEXT PRIMARY KEY,
    member_id  TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('documents', 'matters', 'search')),
    params     JSONB NOT NULL DEFAULT '{}',
    shared     BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_saved_searches_name ON saved_searches (member_id, kind, lower(name));

-- One row per pair, stored from the side it was made on; read from both sides.
CREATE TABLE IF NOT EXISTS document_relations (
    document_id         TEXT NOT NULL REFERENCES documents (document_id) ON DELETE CASCADE,
    related_document_id TEXT NOT NULL REFERENCES documents (document_id) ON DELETE CASCADE,
    relation            TEXT NOT NULL DEFAULT 'related',
    note                TEXT NOT NULL DEFAULT '',
    created_by          TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (document_id, related_document_id),
    CHECK (document_id <> related_document_id)
);
CREATE INDEX IF NOT EXISTS idx_document_relations_other ON document_relations (related_document_id);
