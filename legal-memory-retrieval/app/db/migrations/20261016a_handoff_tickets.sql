-- One-time tickets that hand a signed-in browser session to another surface (the Word task pane).
-- Only the SHA-256 of a ticket is stored; a ticket works once and for a few minutes (plan 25 S1).
-- Safe to re-run.
CREATE TABLE IF NOT EXISTS auth_handoff_tickets (
    ticket_hash TEXT PRIMARY KEY,
    member_id   TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,
    used_at     TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_handoff_expiry ON auth_handoff_tickets (expires_at);
