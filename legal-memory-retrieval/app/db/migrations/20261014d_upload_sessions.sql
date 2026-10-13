-- Resumable upload (plan 23, pile 1). Additive and safe to re-run.
--
-- A large file is sent in parts. The session remembers which parts arrived, so an upload cut off by a bad
-- connection (or a closed laptop) carries on from where it stopped instead of starting again.

CREATE TABLE IF NOT EXISTS upload_sessions (
    session_id     TEXT PRIMARY KEY,
    created_by     TEXT,
    container_kind TEXT NOT NULL DEFAULT 'matter',
    container_id   TEXT NOT NULL,
    folder_prefix  TEXT NOT NULL DEFAULT '',
    relative_path  TEXT NOT NULL,
    size_bytes     BIGINT NOT NULL CHECK (size_bytes > 0),
    part_size      INTEGER NOT NULL CHECK (part_size > 0),
    sha256         TEXT,                       -- what the sender says the whole file hashes to, when it says
    profile        JSONB NOT NULL DEFAULT '{}'::jsonb,
    status         TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'completed', 'aborted')),
    batch_id       TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at     TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_upload_sessions_owner ON upload_sessions (created_by, status);
CREATE INDEX IF NOT EXISTS idx_upload_sessions_expiry ON upload_sessions (expires_at) WHERE status = 'open';

CREATE TABLE IF NOT EXISTS upload_session_parts (
    session_id  TEXT NOT NULL REFERENCES upload_sessions (session_id) ON DELETE CASCADE,
    part_no     INTEGER NOT NULL CHECK (part_no >= 0),
    size_bytes  INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    storage_uri TEXT NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_id, part_no)
);
