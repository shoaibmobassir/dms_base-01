-- Plan 29 (owner decision in the professional pass): associates open matters by default. The role seed gives a new
-- firm's fee earners 'matters.create'; this brings firms made before that change in line. Additive; safe to re-run.
-- A firm that wants otherwise removes it under Admin → Roles.
INSERT INTO role_permissions (firm_id, role_key, permission)
SELECT r.firm_id, r.role_key, 'matters.create' FROM firm_roles r WHERE r.role_key = 'fee_earner'
ON CONFLICT DO NOTHING;
