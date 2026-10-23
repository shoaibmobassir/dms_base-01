-- Plan 32: the MVP is the document system only. Email filing, mailbox sync and the Nango connector hub are not
-- shipped, so their tables go. Source-agnostic indexing returns in 20261024b (documents.source_*), and email
-- comes back later as a new source kind, not as these tables. Team role grants (team_role_grants) stay: Admin ->
-- Teams uses them. Older migration files stay in the folder because the ledger records them.

DROP TABLE IF EXISTS mail_synced_messages CASCADE;
DROP TABLE IF EXISTS mail_folder_links CASCADE;
DROP TABLE IF EXISTS mail_connections CASCADE;
DROP TABLE IF EXISTS integration_consents CASCADE;
DROP TABLE IF EXISTS mail_inbox CASCADE;
DROP TABLE IF EXISTS emails CASCADE;
DROP TABLE IF EXISTS connector_imports CASCADE;
DROP TABLE IF EXISTS connector_connections CASCADE;

-- the filing address token of a matter (a column, with the grant the public lookup read it through)
DO $$
BEGIN
    IF to_regclass('matters') IS NOT NULL AND EXISTS (
        SELECT 1 FROM information_schema.columns WHERE table_name = 'matters' AND column_name = 'filing_token') THEN
        ALTER TABLE matters DROP COLUMN filing_token;
    END IF;
END $$;
