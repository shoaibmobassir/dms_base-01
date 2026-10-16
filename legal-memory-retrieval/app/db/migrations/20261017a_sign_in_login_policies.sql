-- The sign-in login without BYPASSRLS (plan 25, production review).
-- Managed Postgres (RDS, Azure, Cloud SQL) does not let an administrator create a role that bypasses row-level
-- security. The sign-in login instead gets a policy of its own on exactly the tables it is granted: it may look
-- across firms there (it runs before the firm is known), and its grants still keep it to those tables, and on
-- share_links, calendar_feeds and matters to the few columns that map a credential to its firm.
-- Safe to re-run.

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['members', 'firms', 'auth_sessions', 'auth_handoff_tickets', 'api_keys', 'audit_events',
                             'firm_settings', 'member_roles', 'role_permissions', 'share_links', 'calendar_feeds', 'matters',
                             'firm_idp', 'member_credentials', 'member_totp', 'member_recovery_codes', 'auth_mfa_challenges',
                             'password_tokens'] LOOP
        EXECUTE format('DROP POLICY IF EXISTS sign_in_lookup ON %I', t);
        EXECUTE format('CREATE POLICY sign_in_lookup ON %I TO precentis_auth USING (true) WITH CHECK (true)', t);
    END LOOP;
END $$;

-- An install made before this file created the role with BYPASSRLS; take it away where this login may.
DO $$ BEGIN
    ALTER ROLE precentis_auth NOBYPASSRLS;
EXCEPTION WHEN insufficient_privilege THEN
    RAISE NOTICE 'could not remove BYPASSRLS from precentis_auth; ask the database owner to (ALTER ROLE precentis_auth NOBYPASSRLS)';
END $$;
