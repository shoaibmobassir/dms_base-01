-- Organizations, part 2 (plan 25 S2a): every firm-owned row now has a firm, and the keys people type or
-- configure are unique within a firm rather than across the database.
--   * firm_id is indexed on every firm-owned table (it is already NOT NULL from the file before).
--   * Settings, lookup lists, profile fields, roles, blobs and the firm profile are keyed by firm.
--   * Numbers and names a firm chooses (matter number, client number, team name, ...) are unique per firm.
-- Generated numbers (document, client and matter sequences) stay database-wide; they cannot collide.
-- Safe to re-run.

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
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I (firm_id)', 'idx_' || t || '_firm', t);
    END LOOP;
END $$;

-- One profile per firm (it was a single row).
ALTER TABLE firm_profile DROP CONSTRAINT IF EXISTS firm_profile_id_check;
ALTER TABLE firm_profile DROP CONSTRAINT IF EXISTS firm_profile_pkey;
ALTER TABLE firm_profile ADD PRIMARY KEY (firm_id);

-- Settings.
ALTER TABLE firm_settings DROP CONSTRAINT IF EXISTS firm_settings_pkey;
ALTER TABLE firm_settings ADD PRIMARY KEY (firm_id, key);

-- Roles: each firm has its own set, so a firm can change what a role allows without touching another's.
ALTER TABLE member_roles DROP CONSTRAINT IF EXISTS member_roles_role_key_fkey;
ALTER TABLE role_permissions DROP CONSTRAINT IF EXISTS role_permissions_role_key_fkey;
ALTER TABLE firm_roles DROP CONSTRAINT IF EXISTS firm_roles_pkey;
ALTER TABLE firm_roles ADD PRIMARY KEY (firm_id, role_key);
ALTER TABLE role_permissions DROP CONSTRAINT IF EXISTS role_permissions_pkey;
ALTER TABLE role_permissions ADD PRIMARY KEY (firm_id, role_key, permission);
ALTER TABLE role_permissions ADD CONSTRAINT role_permissions_role_fkey
    FOREIGN KEY (firm_id, role_key) REFERENCES firm_roles (firm_id, role_key) ON DELETE CASCADE;
ALTER TABLE member_roles ADD CONSTRAINT member_roles_role_fkey
    FOREIGN KEY (firm_id, role_key) REFERENCES firm_roles (firm_id, role_key) ON DELETE CASCADE;

-- Pick-lists and profile fields.
ALTER TABLE lookup_values DROP CONSTRAINT IF EXISTS lookup_values_list_key_fkey;
ALTER TABLE profile_fields DROP CONSTRAINT IF EXISTS profile_fields_lookup_list_key_fkey;
ALTER TABLE lookup_lists DROP CONSTRAINT IF EXISTS lookup_lists_pkey;
ALTER TABLE lookup_lists ADD PRIMARY KEY (firm_id, list_key);
ALTER TABLE lookup_values DROP CONSTRAINT IF EXISTS lookup_values_pkey;
ALTER TABLE lookup_values ADD PRIMARY KEY (firm_id, list_key, value_key);
ALTER TABLE lookup_values ADD CONSTRAINT lookup_values_list_fkey
    FOREIGN KEY (firm_id, list_key) REFERENCES lookup_lists (firm_id, list_key) ON DELETE CASCADE;
ALTER TABLE profile_fields DROP CONSTRAINT IF EXISTS profile_fields_pkey;
ALTER TABLE profile_fields ADD PRIMARY KEY (firm_id, scope, field_key);
ALTER TABLE profile_fields ADD CONSTRAINT profile_fields_list_fkey
    FOREIGN KEY (firm_id, lookup_list_key) REFERENCES lookup_lists (firm_id, list_key);
DROP INDEX IF EXISTS lookup_values_label_uq;
CREATE UNIQUE INDEX IF NOT EXISTS lookup_values_label_uq ON lookup_values (firm_id, list_key, lower(btrim(label)));

-- Stored files: a firm's copy is its own row, even when another firm holds identical bytes.
ALTER TABLE blobs DROP CONSTRAINT IF EXISTS blobs_pkey;
ALTER TABLE blobs ADD PRIMARY KEY (firm_id, content_sha256);

-- Numbers and names a firm chooses.
ALTER TABLE matters DROP CONSTRAINT IF EXISTS matters_matter_code_key;
CREATE UNIQUE INDEX IF NOT EXISTS matters_matter_code_uq ON matters (firm_id, matter_code);
DROP INDEX IF EXISTS matters_matter_number_uq;
CREATE UNIQUE INDEX IF NOT EXISTS matters_matter_number_uq ON matters (firm_id, lower(matter_number)) WHERE matter_number IS NOT NULL;
DROP INDEX IF EXISTS uq_matters_source;
CREATE UNIQUE INDEX IF NOT EXISTS uq_matters_source ON matters (firm_id, source_system, source_id) WHERE source_id IS NOT NULL;
DROP INDEX IF EXISTS clients_client_number_uq;
CREATE UNIQUE INDEX IF NOT EXISTS clients_client_number_uq ON clients (firm_id, lower(client_number)) WHERE client_number IS NOT NULL;
DROP INDEX IF EXISTS uq_clients_source;
CREATE UNIQUE INDEX IF NOT EXISTS uq_clients_source ON clients (firm_id, source_system, source_id) WHERE source_id IS NOT NULL;
ALTER TABLE client_number_aliases DROP CONSTRAINT IF EXISTS client_number_aliases_pkey;
ALTER TABLE client_number_aliases ADD PRIMARY KEY (firm_id, client_number);
ALTER TABLE teams DROP CONSTRAINT IF EXISTS teams_name_key;
CREATE UNIQUE INDEX IF NOT EXISTS teams_name_uq ON teams (firm_id, name);
DROP INDEX IF EXISTS matter_templates_name_uq;
CREATE UNIQUE INDEX IF NOT EXISTS matter_templates_name_uq ON matter_templates (firm_id, lower(btrim(name)));
DROP INDEX IF EXISTS uq_retention_schedules_default;
CREATE UNIQUE INDEX IF NOT EXISTS uq_retention_schedules_default ON retention_schedules (firm_id, is_default) WHERE is_default;
DROP INDEX IF EXISTS uq_retention_schedules_name;
CREATE UNIQUE INDEX IF NOT EXISTS uq_retention_schedules_name ON retention_schedules (firm_id, lower(name));
DO $$
BEGIN
    IF to_regclass('public.docs_files') IS NOT NULL THEN
        ALTER TABLE docs_files DROP CONSTRAINT IF EXISTS docs_files_filename_key;
        CREATE UNIQUE INDEX IF NOT EXISTS docs_files_filename_uq ON docs_files (firm_id, filename);
    END IF;
END $$;
