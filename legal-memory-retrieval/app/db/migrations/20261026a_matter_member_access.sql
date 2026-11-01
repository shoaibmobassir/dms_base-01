-- Plan 29 W4: each person on a matter has their own access to it (read, edit or manage), set by the matter's lead.
-- NULL keeps the old meaning: a team member edits, the lead manages. Additive and safe to re-run.
ALTER TABLE matter_members ADD COLUMN IF NOT EXISTS access TEXT;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'matter_members_access_check') THEN
        ALTER TABLE matter_members ADD CONSTRAINT matter_members_access_check CHECK (access IS NULL OR access IN ('read', 'edit', 'manage'));
    END IF;
END $$;
