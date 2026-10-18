-- Document-system connections through Nango (20261017a) are reported by the same signed webhook as
-- mailboxes. The sign-in login must map a connection id to its firm before the app login can handle
-- the webhook under row-level security. Same pattern as mail_connections in 20261017b.

DO $$ BEGIN
    IF to_regclass('public.connector_connections') IS NOT NULL THEN
        GRANT SELECT (connection_id, nango_connection_id, firm_id) ON connector_connections TO precentis_auth;
        DROP POLICY IF EXISTS sign_in_lookup ON connector_connections;
        CREATE POLICY sign_in_lookup ON connector_connections FOR SELECT TO precentis_auth USING (true);
    END IF;
END $$;
