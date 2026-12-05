-- The Library (plan 43): prompts, skills and workflows in one place. Additive; safe to re-run.
--
--   playbooks.kind         adds 'prompt' (a reusable request with {{fields}} the lawyer fills in) and 'workflow'
--                          (steps run one after another, with lawyer review checkpoints).
--   playbooks.steps        a workflow's steps: [{id, type, title, instruction, playbook_id?, document_input?}].
--   playbooks.when_to_use  for a skill: when it applies (read by the automatic skill choice and shown to people).
--   playbook_uses          every time a person uses a prompt, skill or workflow (recently used, how often used).
--   workflow_runs.status   adds 'waiting' (stopped at a review checkpoint for a lawyer to continue).

ALTER TABLE playbooks DROP CONSTRAINT IF EXISTS playbooks_kind_check;
ALTER TABLE playbooks ADD CONSTRAINT playbooks_kind_check
    CHECK (kind IN ('instructions', 'columns', 'prompt', 'workflow'));
ALTER TABLE playbooks ADD COLUMN IF NOT EXISTS steps JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE playbooks ADD COLUMN IF NOT EXISTS when_to_use TEXT;
ALTER TABLE playbook_versions ADD COLUMN IF NOT EXISTS steps JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE playbook_versions ADD COLUMN IF NOT EXISTS when_to_use TEXT;

CREATE TABLE IF NOT EXISTS playbook_uses (
    firm_id      TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    playbook_id  TEXT NOT NULL REFERENCES playbooks (playbook_id) ON DELETE CASCADE,
    version      INTEGER NOT NULL,
    member_id    TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    surface      TEXT NOT NULL DEFAULT 'assistant',
    used_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_playbook_uses_member ON playbook_uses (member_id, used_at DESC);
CREATE INDEX IF NOT EXISTS idx_playbook_uses_playbook ON playbook_uses (playbook_id);

ALTER TABLE workflow_runs DROP CONSTRAINT IF EXISTS workflow_runs_status_check;
ALTER TABLE workflow_runs ADD CONSTRAINT workflow_runs_status_check
    CHECK (status IN ('running', 'completed', 'error', 'waiting'));
ALTER TABLE workflow_runs ADD COLUMN IF NOT EXISTS playbook_version INTEGER;

DO $$
BEGIN
    EXECUTE 'CREATE INDEX IF NOT EXISTS idx_playbook_uses_firm ON playbook_uses (firm_id)';
    EXECUTE 'ALTER TABLE playbook_uses ENABLE ROW LEVEL SECURITY';
    EXECUTE 'DROP POLICY IF EXISTS firm_isolation ON playbook_uses';
    EXECUTE $p$CREATE POLICY firm_isolation ON playbook_uses TO precentis_app
               USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
               WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$;
    EXECUTE 'GRANT SELECT, INSERT, DELETE ON playbook_uses TO precentis_app';
EXCEPTION WHEN undefined_object THEN NULL;   -- databases without the app role (tests)
END $$;
