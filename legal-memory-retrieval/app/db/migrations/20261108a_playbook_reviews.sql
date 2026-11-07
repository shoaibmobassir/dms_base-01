-- A lawyer's review of one version of a playbook (plan 38, 5.6). Additive and safe to re-run.
--
-- A playbook tells the Assistant the firm's positions; until a lawyer of the firm has checked it, it is the drafter's
-- view. A review is of one version: editing the playbook makes it "changed since review" until it is reviewed again.
-- The reviewer is a lawyer and not the person who saved that version.
CREATE TABLE IF NOT EXISTS playbook_reviews (
    review_id           TEXT PRIMARY KEY,
    firm_id             TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    playbook_id         TEXT NOT NULL REFERENCES playbooks (playbook_id) ON DELETE CASCADE,
    version             INTEGER NOT NULL,
    reviewer_member_id  TEXT NOT NULL REFERENCES members (member_id),
    decision            TEXT NOT NULL CHECK (decision IN ('approved', 'changes_requested')),
    note                TEXT NOT NULL DEFAULT '',
    reviewed_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_playbook_reviews_latest ON playbook_reviews (playbook_id, reviewed_at DESC);

DO $$
BEGIN
    EXECUTE 'CREATE INDEX IF NOT EXISTS idx_playbook_reviews_firm ON playbook_reviews (firm_id)';
    EXECUTE 'ALTER TABLE playbook_reviews ENABLE ROW LEVEL SECURITY';
    EXECUTE 'DROP POLICY IF EXISTS firm_isolation ON playbook_reviews';
    EXECUTE $p$CREATE POLICY firm_isolation ON playbook_reviews TO precentis_app
               USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
               WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$;
    EXECUTE 'GRANT SELECT, INSERT ON playbook_reviews TO precentis_app';
END $$;
