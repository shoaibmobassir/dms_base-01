-- Notes on a matter (plan 23, pile 1). Additive and safe to re-run.
-- What the team wants the next person to know: not a document, not a timeline event.
CREATE TABLE IF NOT EXISTS matter_notes (
    note_id          TEXT PRIMARY KEY,
    matter_id        TEXT NOT NULL REFERENCES matters (matter_id) ON DELETE CASCADE,
    text             TEXT NOT NULL CHECK (length(btrim(text)) BETWEEN 1 AND 5000),
    pinned           BOOLEAN NOT NULL DEFAULT false,
    author_member_id TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_matter_notes_matter ON matter_notes (matter_id, pinned DESC, created_at DESC);

-- Why a share link stopped working without a person withdrawing it (its maker lost access to the matter).
ALTER TABLE share_links ADD COLUMN IF NOT EXISTS revoked_reason TEXT;
