-- Following, and when a person last looked at their news (plan 21, S14). Additive and safe to re-run.
-- The news itself is read from what already happened (document history, matter events, filed email).

CREATE TABLE IF NOT EXISTS member_follows (
    member_id   TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    object_type TEXT NOT NULL CHECK (object_type IN ('matter', 'document')),
    object_id   TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (member_id, object_type, object_id)
);
CREATE INDEX IF NOT EXISTS idx_member_follows_object ON member_follows (object_type, object_id);

CREATE TABLE IF NOT EXISTS member_feed_state (
    member_id TEXT PRIMARY KEY REFERENCES members (member_id) ON DELETE CASCADE,
    seen_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_document_events_time ON document_events (occurred_at DESC);
