-- Importing a document archive (plan 21, S15b). Additive and safe to re-run.
CREATE TABLE IF NOT EXISTS archive_imports (
    import_id   TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned', 'running', 'done', 'failed')),
    created_by  TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at  TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    plan        JSONB NOT NULL,   -- folders, what each holds, the matter each is mapped to
    report      JSONB,            -- per folder: filed, already there, failed, left out
    error       TEXT
);
