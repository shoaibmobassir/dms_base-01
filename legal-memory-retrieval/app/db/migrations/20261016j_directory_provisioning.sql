-- Directory provisioning (plan 25 S5, SCIM 2.0). The firm's directory creates, changes and deactivates people and
-- keeps groups in step; a group arrives as a team (teams.external_group_id holds the directory's id for it).
--   * members.scim_external_id: the directory's own id for a person.
--   * team_role_grants: membership of a team gives these firm roles. Roles given this way are marked
--     granted_by 'team:<team_id>' and are taken away again when the person leaves every team that gives them.
-- Safe to re-run.
ALTER TABLE members ADD COLUMN IF NOT EXISTS scim_external_id TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS uq_members_scim_external ON members (firm_id, scim_external_id) WHERE scim_external_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_teams_external_group ON teams (firm_id, external_group_id) WHERE external_group_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS team_role_grants (
    firm_id    TEXT NOT NULL REFERENCES firms (firm_id) DEFAULT current_firm_id(),
    team_id    TEXT NOT NULL REFERENCES teams (team_id) ON DELETE CASCADE,
    role_key   TEXT NOT NULL,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (team_id, role_key),
    FOREIGN KEY (firm_id, role_key) REFERENCES firm_roles (firm_id, role_key) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_team_role_grants_firm ON team_role_grants (firm_id);
ALTER TABLE team_role_grants ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS firm_isolation ON team_role_grants;
CREATE POLICY firm_isolation ON team_role_grants TO precentis_app
    USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
    WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''));
GRANT SELECT, INSERT, UPDATE, DELETE ON team_role_grants TO precentis_app;
