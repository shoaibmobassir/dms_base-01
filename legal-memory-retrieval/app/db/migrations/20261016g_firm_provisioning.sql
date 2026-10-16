-- Organizations, part 5 (plan 25 S2d): making firms, and the identifiers that must not collide between them.
--   * Member ids come from one sequence: a firm only sees its own people, so "the highest id plus one" would
--     hand two firms the same id.
--   * Firm ids come from a sequence too.
--   * Three permissions for what plan 25 adds: sign-in policy and keys for programs (the firm administrator
--     role gets these two), and directory provisioning (held only by the directory's service account, 20261016h). Firms themselves are made by the operator (scripts/create_firm.py),
--     never through the API, so no firm's login can reach another.
-- Safe to re-run.

CREATE SEQUENCE IF NOT EXISTS member_id_seq;
SELECT setval('member_id_seq', greatest(1, coalesce((SELECT max(substring(member_id FROM 'MEM-(\d+)')::int) FROM members), 0)));

CREATE SEQUENCE IF NOT EXISTS firm_id_seq;
SELECT setval('firm_id_seq', greatest(1, coalesce((SELECT max(substring(firm_id FROM 'FIRM-(\d+)')::int) FROM firms), 0)));

GRANT USAGE, SELECT ON member_id_seq TO precentis_app;

INSERT INTO role_permissions (firm_id, role_key, permission)
SELECT r.firm_id, r.role_key, p.permission
FROM firm_roles r CROSS JOIN (VALUES ('auth.manage'), ('apikeys.manage')) AS p (permission)
WHERE r.role_key = 'firm_admin'
ON CONFLICT DO NOTHING;
