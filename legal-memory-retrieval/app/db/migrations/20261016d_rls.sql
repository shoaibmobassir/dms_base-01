-- Organizations, part 3 (plan 25 S2b): the database itself keeps firms apart.
--
-- Two logins other than the owner:
--   precentis_app   what requests run as. It cannot bypass row-level security, so each statement sees only the
--                   rows of the firm named in the session setting app.firm_id; with none named it sees nothing.
--   precentis_auth  looks up a credential before the firm is known (session, key, sign-in ticket). It is granted
--                   only the sign-in tables, each with a policy that lets it see across firms (20261017a); it
--                   needs no BYPASSRLS, which managed Postgres services do not let you grant.
-- Both are created without a password and without LOGIN here; scripts/provision_roles.py (or your own
-- provisioning) gives them one. The owner (DATABASE_URL) keeps running migrations and cross-firm jobs.
-- The audit trail's sequence stays database-wide (so webhook cursors and the stream keep working) but its hash
-- chain is now one per firm, so a firm can verify its own trail and sees nothing of another's.
-- Safe to re-run.

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'precentis_app') THEN
        CREATE ROLE precentis_app NOLOGIN NOSUPERUSER NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'precentis_auth') THEN
        CREATE ROLE precentis_auth NOLOGIN NOSUPERUSER NOBYPASSRLS;
    END IF;
END $$;

-- A reserved owner for events that happen before anyone is known (a rejected key, a request with no sign-in).
ALTER TABLE firms DROP CONSTRAINT IF EXISTS firms_status_check;
ALTER TABLE firms ADD CONSTRAINT firms_status_check CHECK (status IN ('active', 'suspended', 'system'));
INSERT INTO firms (firm_id, name, slug, status) VALUES ('FIRM-SYSTEM', 'System', 'system', 'system')
ON CONFLICT (firm_id) DO NOTHING;

-- ── Audit trail: one hash chain per firm ───────────────────────────────────────────────────────────────────
CREATE SEQUENCE IF NOT EXISTS audit_events_seq;
SELECT setval('audit_events_seq', greatest(coalesce((SELECT max(seq) FROM audit_events), 0), 1));

ALTER TABLE audit_events ALTER COLUMN firm_id
    SET DEFAULT coalesce(nullif(current_setting('app.firm_id', true), ''), 'FIRM-SYSTEM');

CREATE OR REPLACE FUNCTION audit_events_chain() RETURNS trigger AS $fn$
DECLARE
    last_hash TEXT;
BEGIN
    -- One writer at a time, across firms, so the sequence is also the order in which events became visible.
    PERFORM pg_advisory_xact_lock(hashtext('audit_events_chain'));
    SELECT hash INTO last_hash FROM audit_events WHERE firm_id = NEW.firm_id ORDER BY seq DESC LIMIT 1;
    NEW.seq := nextval('audit_events_seq');
    NEW.prev_hash := last_hash;
    NEW.hash := encode(sha256(convert_to(
        COALESCE(last_hash, '') || '|' || NEW.seq || '|' ||
        to_char(NEW.occurred_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US') || '|' ||
        COALESCE(NEW.member_id, '') || '|' || NEW.action || '|' || NEW.outcome || '|' ||
        COALESCE(NEW.object_type, '') || '|' || COALESCE(NEW.object_id, '') || '|' ||
        COALESCE(NEW.matter_id, '') || '|' || NEW.detail::text,
        'UTF8')), 'hex');
    RETURN NEW;
END $fn$ LANGUAGE plpgsql;

-- ── Row-level security ─────────────────────────────────────────────────────────────────────────────────────
GRANT USAGE ON SCHEMA public TO precentis_app, precentis_auth;

DO $$
DECLARE
    t TEXT;
    tenant_tables TEXT[] := ARRAY[
        'access_requests',
        'annotations',
        'api_keys',
        'archive_imports',
        'arguments',
        'ask_answers',
        'ask_history',
        'audit_events',
        'auth_handoff_tickets',
        'auth_sessions',
        'blobs',
        'calendar_events',
        'calendar_feeds',
        'chat_messages',
        'chat_sessions',
        'chunks',
        'client_contacts',
        'client_notes',
        'client_number_aliases',
        'client_screens',
        'clients',
        'conflict_checks',
        'court_deadlines',
        'dispositions',
        'doc_acl_state',
        'docs_chunks',
        'docs_files',
        'document_access',
        'document_blocks',
        'document_checkouts',
        'document_docx_drafts',
        'document_drafts',
        'document_events',
        'document_intelligence',
        'document_links',
        'document_locks',
        'document_relations',
        'document_revision_authors',
        'document_shares',
        'document_tags',
        'document_versions',
        'documents',
        'domain_events',
        'emails',
        'evidence_anchors',
        'findings',
        'firm_profile',
        'firm_roles',
        'firm_settings',
        'generated_artifacts',
        'identity_links',
        'ingest_items',
        'ingest_jobs',
        'legal_hold_matters',
        'legal_holds',
        'lookup_lists',
        'lookup_values',
        'mail_inbox',
        'matter_access',
        'matter_events',
        'matter_grants',
        'matter_links',
        'matter_members',
        'matter_notes',
        'matter_profiles',
        'matter_screens',
        'matter_template_folders',
        'matter_templates',
        'matter_tombstones',
        'matters',
        'member_favourites',
        'member_feed_state',
        'member_follows',
        'member_pins',
        'member_recents',
        'member_roles',
        'members',
        'opposing_wall_people',
        'opposing_wall_sides',
        'opposing_walls',
        'permissions',
        'playbook_files',
        'playbook_shares',
        'playbooks',
        'profile_fields',
        'project_activity',
        'project_folders',
        'project_members',
        'projects',
        'relationships',
        'retention_schedules',
        'review_jobs',
        'role_permissions',
        'saved_searches',
        'screen_removals',
        'share_link_documents',
        'share_link_events',
        'share_links',
        'source_connections',
        'source_file_permissions',
        'source_files',
        'source_sync_state',
        'tab_cells',
        'tab_columns',
        'tab_reviews',
        'tab_rows',
        'team_members',
        'teams',
        'upload_batch_files',
        'upload_batches',
        'upload_session_parts',
        'upload_sessions',
        'version_diffs',
        'webhook_cursor',
        'webhook_deliveries',
        'webhook_endpoints',
        'workbench_state',
        'workspace_folders'
    ];
BEGIN
    FOREACH t IN ARRAY tenant_tables LOOP
        IF to_regclass(format('public.%I', t)) IS NULL THEN
            CONTINUE;
        END IF;
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS firm_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY firm_isolation ON %I TO precentis_app
                          USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
                          WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$, t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO precentis_app', t);
    END LOOP;
END $$;

-- The audit trail only grows; requests may add and read it, never change it.
REVOKE UPDATE, DELETE ON audit_events FROM precentis_app;

-- A firm sees its own row in firms and cannot change it; domains are read before sign-in only.
ALTER TABLE firms ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS firm_self ON firms;
CREATE POLICY firm_self ON firms FOR SELECT TO precentis_app USING (firm_id = nullif(current_setting('app.firm_id', true), ''));
GRANT SELECT ON firms TO precentis_app;

GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO precentis_app, precentis_auth;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO precentis_app, precentis_auth;

-- The sign-in login: only what finding who is calling needs.
GRANT SELECT ON members, firms, firm_domains TO precentis_auth;
GRANT SELECT, INSERT, UPDATE, DELETE ON auth_sessions, auth_handoff_tickets, oidc_login_requests TO precentis_auth;
GRANT SELECT, UPDATE ON api_keys TO precentis_auth;
GRANT SELECT, INSERT ON audit_events TO precentis_auth;
GRANT SELECT ON firm_settings TO precentis_auth;
