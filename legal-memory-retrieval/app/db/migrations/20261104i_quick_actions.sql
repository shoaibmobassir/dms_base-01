-- Quick actions and pinned playbooks for the Assistant's empty thread (plan 38, phase 5). Additive.
--
--   playbooks.quick_action     the firm shows this playbook as a tile to everyone (set by km.publish holders).
--   playbooks.quick_prompt     what the tile sends with the playbook ("Review the attached NDA for us").
--   playbooks.needs_documents  the tile opens the document picker first.
--   playbook_pins              a member's own tiles.

ALTER TABLE playbooks ADD COLUMN IF NOT EXISTS quick_action BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE playbooks ADD COLUMN IF NOT EXISTS quick_prompt TEXT;
ALTER TABLE playbooks ADD COLUMN IF NOT EXISTS needs_documents BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS playbook_pins (
    firm_id      TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    member_id    TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    playbook_id  TEXT NOT NULL REFERENCES playbooks (playbook_id) ON DELETE CASCADE,
    pinned_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (member_id, playbook_id)
);

DO $$
BEGIN
    EXECUTE 'CREATE INDEX IF NOT EXISTS idx_playbook_pins_firm ON playbook_pins (firm_id)';
    EXECUTE 'ALTER TABLE playbook_pins ENABLE ROW LEVEL SECURITY';
    EXECUTE 'DROP POLICY IF EXISTS firm_isolation ON playbook_pins';
    EXECUTE $p$CREATE POLICY firm_isolation ON playbook_pins TO precentis_app
               USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
               WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$;
    EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON playbook_pins TO precentis_app';
END $$;
