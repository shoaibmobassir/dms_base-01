-- Plan 35 A1: the readiness probe runs as the request login and checks which migrations are applied. Without this
-- grant it reported "not ready" on every server that uses row-level security (the only safe way to run several firms).
-- schema_migrations is shared, not firm data. Safe to re-run.
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'precentis_app') THEN
        GRANT SELECT ON schema_migrations TO precentis_app;
    END IF;
END $$;
