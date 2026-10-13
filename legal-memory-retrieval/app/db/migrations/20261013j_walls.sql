-- Walls above the matter, and lifting a screen with two people (plan 21, S11c). Additive and safe to re-run.

-- A person screened from every matter of a client, including matters opened later.
CREATE TABLE IF NOT EXISTS client_screens (
    client_id  TEXT NOT NULL REFERENCES clients (client_id) ON DELETE CASCADE,
    member_id  TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    reason     TEXT NOT NULL,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (client_id, member_id)
);

-- A matter screen that exists because of a client wall (lifted with the client wall, not on its own).
ALTER TABLE matter_screens ADD COLUMN IF NOT EXISTS via_client BOOLEAN NOT NULL DEFAULT false;

-- One person asks for a screen to be lifted; another decides.
CREATE TABLE IF NOT EXISTS screen_removals (
    request_id    TEXT PRIMARY KEY,
    scope         TEXT NOT NULL CHECK (scope IN ('matter', 'client')),
    scope_id      TEXT NOT NULL,
    member_id     TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    reason        TEXT NOT NULL,
    requested_by  TEXT NOT NULL,
    requested_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'refused')),
    decided_by    TEXT,
    decided_at    TIMESTAMPTZ,
    decision_note TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_screen_removals_pending ON screen_removals (scope, scope_id, member_id) WHERE status = 'pending';
