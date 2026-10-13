-- Records management (plan 21, S14): retention schedules, legal holds, declared records, disposal with two
-- people. Additive and safe to re-run.

CREATE TABLE IF NOT EXISTS retention_schedules (
    schedule_id  TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    description  TEXT NOT NULL DEFAULT '',
    years        INTEGER NOT NULL CHECK (years BETWEEN 0 AND 100),
    starts_from  TEXT NOT NULL DEFAULT 'closed' CHECK (starts_from IN ('closed', 'opened')),
    action       TEXT NOT NULL DEFAULT 'review' CHECK (action IN ('review', 'destroy')),
    matter_types TEXT[] NOT NULL DEFAULT '{}',   -- the matter types kept under it; empty = none by type
    is_default   BOOLEAN NOT NULL DEFAULT false, -- what a matter of any other type is kept under
    active       BOOLEAN NOT NULL DEFAULT true,
    created_by   TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_retention_schedules_name ON retention_schedules (lower(name));
CREATE UNIQUE INDEX IF NOT EXISTS uq_retention_schedules_default ON retention_schedules (is_default) WHERE is_default;

-- A starting point a firm will change: keep everything eight years from closing, then review.
INSERT INTO retention_schedules (schedule_id, name, description, years, starts_from, action, is_default)
SELECT 'RET-DEFAULT', 'Standard', 'Kept for eight years after the matter closes, then reviewed.', 8, 'closed', 'review', true
WHERE NOT EXISTS (SELECT 1 FROM retention_schedules);

ALTER TABLE matters ADD COLUMN IF NOT EXISTS retention_schedule_id TEXT REFERENCES retention_schedules (schedule_id) ON DELETE SET NULL;
ALTER TABLE matters ADD COLUMN IF NOT EXISTS retention_due DATE;
ALTER TABLE matters ADD COLUMN IF NOT EXISTS retention_fixed BOOLEAN NOT NULL DEFAULT false;  -- the date was set by hand
ALTER TABLE matters ADD COLUMN IF NOT EXISTS disposition_status TEXT NOT NULL DEFAULT 'none'
    CHECK (disposition_status IN ('none', 'proposed', 'destroyed'));
CREATE INDEX IF NOT EXISTS idx_matters_retention_due ON matters (retention_due) WHERE retention_due IS NOT NULL;

-- Matters already closed fall due on the standard terms.
UPDATE matters m SET retention_schedule_id = s.schedule_id, retention_due = (m.closed_date + make_interval(years => s.years))::date
FROM retention_schedules s
WHERE s.is_default AND m.status IN ('Closed', 'Archived') AND m.closed_date IS NOT NULL AND m.retention_due IS NULL AND m.retention_schedule_id IS NULL;

CREATE TABLE IF NOT EXISTS legal_holds (
    hold_id        TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    reason         TEXT NOT NULL,
    created_by     TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    released_at    TIMESTAMPTZ,
    released_by    TEXT,
    release_reason TEXT
);
CREATE TABLE IF NOT EXISTS legal_hold_matters (
    hold_id   TEXT NOT NULL REFERENCES legal_holds (hold_id) ON DELETE CASCADE,
    matter_id TEXT NOT NULL REFERENCES matters (matter_id) ON DELETE CASCADE,
    added_by  TEXT,
    added_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (hold_id, matter_id)
);
CREATE INDEX IF NOT EXISTS idx_legal_hold_matters_matter ON legal_hold_matters (matter_id);

-- A document declared a record is kept exactly as it is.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS record_at TIMESTAMPTZ;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS record_by TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS record_reason TEXT;

-- One person proposes what happens to a matter whose time has come; another decides.
CREATE TABLE IF NOT EXISTS dispositions (
    disposition_id TEXT PRIMARY KEY,
    matter_id      TEXT NOT NULL REFERENCES matters (matter_id) ON DELETE CASCADE,
    action         TEXT NOT NULL CHECK (action IN ('destroy', 'keep')),
    status         TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'approved', 'refused', 'withdrawn')),
    proposed_by    TEXT NOT NULL,
    proposed_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    note           TEXT NOT NULL DEFAULT '',
    decided_by     TEXT,
    decided_at     TIMESTAMPTZ,
    decision_note  TEXT NOT NULL DEFAULT '',
    certificate    JSONB   -- what was destroyed, when, on whose authority (kept for good)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_dispositions_pending ON dispositions (matter_id) WHERE status = 'proposed';

INSERT INTO role_permissions (role_key, permission) VALUES
    ('records_manager', 'records.manage'), ('risk_compliance', 'records.manage')
ON CONFLICT DO NOTHING;
