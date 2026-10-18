-- Organizations (plan 25 S2a). One database serves several firms: every firm-owned row carries a firm_id.
-- This migration adds the firms, their sign-in domains, a firm_id on every firm-owned table, backfills all
-- existing rows to the one existing firm, and defaults new rows to the firm named by the session setting
-- app.firm_id (see app/db/firm_context.py). Indexes, per-firm keys and row-level security follow in later files.
-- Additive and safe to re-run.

CREATE TABLE IF NOT EXISTS firms (
    firm_id    TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    slug       TEXT NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9-]*$'),
    status     TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Email domains a firm signs in from. A domain belongs to one firm, which is how sign-in finds the firm.
CREATE TABLE IF NOT EXISTS firm_domains (
    domain      TEXT PRIMARY KEY CHECK (domain = lower(domain)),
    firm_id     TEXT NOT NULL REFERENCES firms (firm_id) ON DELETE CASCADE,
    verified_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_firm_domains_firm ON firm_domains (firm_id);

-- The firm that exists today. Its slug is the tenant_id the profile already carries.
INSERT INTO firms (firm_id, name, slug)
SELECT 'FIRM-00001', coalesce((SELECT name FROM firm_profile LIMIT 1), 'Default firm'),
       coalesce((SELECT lower(regexp_replace(tenant_id, '[^a-zA-Z0-9-]+', '-', 'g')) FROM firm_profile LIMIT 1), 'default')
ON CONFLICT (firm_id) DO NOTHING;

-- New rows take the firm of the request that wrote them. Outside a request (scripts, migrations) nothing is
-- set and they fall to the first firm; under row-level security that same case is refused, never guessed.
CREATE OR REPLACE FUNCTION current_firm_id() RETURNS TEXT
LANGUAGE sql STABLE AS $$
    SELECT coalesce(nullif(current_setting('app.firm_id', true), ''), 'FIRM-00001')
$$;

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
        -- Optional research / legacy tables (docs_chunks, docs_files, …) may be absent on a fresh database.
        IF to_regclass(format('public.%I', t)) IS NULL THEN
            CONTINUE;
        END IF;
        -- A constant default fills the existing rows without rewriting them (audit_events refuses updates).
        EXECUTE format('ALTER TABLE %I ADD COLUMN IF NOT EXISTS firm_id TEXT NOT NULL DEFAULT ''FIRM-00001'' REFERENCES firms (firm_id)', t);
        EXECUTE format('ALTER TABLE %I ALTER COLUMN firm_id SET DEFAULT current_firm_id()', t);
    END LOOP;
END $$;
