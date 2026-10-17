-- Every table belongs to a firm, including tables added by work that did not know about firms (plan 25, merge
-- with the add-in and mail-connector work). Any table still without firm_id gets one, taken from the row's
-- member or matter where it has one, else the first firm; then the same default, index, row-level security and
-- grants as every other firm table. Runs again harmlessly, and catches tables added later the same way.
-- Also lines up the two designs for keys and hand-off tickets, whichever order their files ran in.
-- Safe to re-run.

DO $$
DECLARE
    t TEXT;
    has_member BOOLEAN;
    has_matter BOOLEAN;
BEGIN
    FOR t IN
        SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind = 'r'
          AND c.relname NOT IN ('schema_migrations', 'firms', 'firm_domains', 'oidc_login_requests')
          AND NOT EXISTS (SELECT 1 FROM information_schema.columns k
                          WHERE k.table_schema = 'public' AND k.table_name = c.relname AND k.column_name = 'firm_id')
    LOOP
        SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = t AND column_name = 'member_id'),
               EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = t AND column_name = 'matter_id')
          INTO has_member, has_matter;
        EXECUTE format('ALTER TABLE %I ADD COLUMN firm_id TEXT REFERENCES firms (firm_id)', t);
        IF has_member THEN
            EXECUTE format('UPDATE %I x SET firm_id = m.firm_id FROM members m WHERE m.member_id = x.member_id', t);
        END IF;
        IF has_matter THEN
            EXECUTE format('UPDATE %I x SET firm_id = m.firm_id FROM matters m WHERE m.matter_id = x.matter_id AND x.firm_id IS NULL', t);
        END IF;
        EXECUTE format('UPDATE %I SET firm_id = ''FIRM-00001'' WHERE firm_id IS NULL', t);
        EXECUTE format('ALTER TABLE %I ALTER COLUMN firm_id SET DEFAULT current_firm_id()', t);
        EXECUTE format('ALTER TABLE %I ALTER COLUMN firm_id SET NOT NULL', t);
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I (firm_id)', 'idx_' || t || '_firm', t);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS firm_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY firm_isolation ON %I TO precentis_app
                          USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
                          WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$, t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO precentis_app', t);
        RAISE NOTICE 'firm scope added to %', t;
    END LOOP;
END $$;

-- Mail-folder links name a matter: they belong to the matter's firm, not the linking person's (the same, today).
-- Sign-in by the identity provider's own id: looked up before the firm is known.
DO $$ BEGIN
    IF to_regclass('public.member_identities') IS NOT NULL THEN
        GRANT SELECT, INSERT, UPDATE ON member_identities TO precentis_auth;
        DROP POLICY IF EXISTS sign_in_lookup ON member_identities;
        CREATE POLICY sign_in_lookup ON member_identities TO precentis_auth USING (true) WITH CHECK (true);
    END IF;
END $$;

-- Hand-off tickets: one table, with a purpose (whichever file created it first).
ALTER TABLE auth_handoff_tickets ADD COLUMN IF NOT EXISTS purpose TEXT NOT NULL DEFAULT 'addin';
-- Sessions: browser (cookie and CSRF token) or add-in (bearer token, add-in routes only).
ALTER TABLE auth_sessions ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'browser';

-- Keys: the list of scopes is the one the code reads; a single scope from the other design is carried over.
ALTER TABLE api_keys DROP CONSTRAINT IF EXISTS api_keys_scopes_check;
ALTER TABLE api_keys ADD CONSTRAINT api_keys_scopes_check
    CHECK (scopes <@ ARRAY['full', 'read', 'mcp', 'sync', 'scim', 'addin']::text[] AND cardinality(scopes) > 0);
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'api_keys' AND column_name = 'scope') THEN
        UPDATE api_keys SET scopes = ARRAY[scope] WHERE scope IS NOT NULL AND scope <> 'full' AND scopes = '{full}';
        ALTER TABLE api_keys ALTER COLUMN scope DROP NOT NULL;
        COMMENT ON COLUMN api_keys.scope IS 'Superseded by scopes (20261017b); no longer read.';
    END IF;
END $$;

-- Mailbox connections and the firm administrator's consent are reported back without a signed-in person (a
-- signed webhook, the consent redirect). The sign-in login finds their firm from the reference they carry, and
-- may read only those columns.
DO $$ BEGIN
    IF to_regclass('public.mail_connections') IS NOT NULL THEN
        GRANT SELECT (connection_id, nango_connection_id, firm_id) ON mail_connections TO precentis_auth;
        DROP POLICY IF EXISTS sign_in_lookup ON mail_connections;
        CREATE POLICY sign_in_lookup ON mail_connections FOR SELECT TO precentis_auth USING (true);
    END IF;
    IF to_regclass('public.integration_consents') IS NOT NULL THEN
        GRANT SELECT (state_hash, firm_id) ON integration_consents TO precentis_auth;
        DROP POLICY IF EXISTS sign_in_lookup ON integration_consents;
        CREATE POLICY sign_in_lookup ON integration_consents FOR SELECT TO precentis_auth USING (true);
    END IF;
END $$;
