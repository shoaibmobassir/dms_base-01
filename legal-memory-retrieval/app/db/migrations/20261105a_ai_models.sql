-- The firm's approved AI models (plan 38, phase 7). Additive.
--
--   ai_models  each model a firm allows: where it runs (provider, region), what the provider keeps (retention
--              note), which jobs it may do (roles: writer, verifier, review, planner, classifier) and which it is
--              the default for. A firm with no rows uses the deployment's configured models.

CREATE TABLE IF NOT EXISTS ai_models (
    firm_id        TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    model_id       TEXT NOT NULL,
    provider       TEXT NOT NULL,
    label          TEXT NOT NULL,
    region         TEXT,
    retention      TEXT,
    roles          TEXT[] NOT NULL DEFAULT '{writer}',
    default_roles  TEXT[] NOT NULL DEFAULT '{}',
    reasoning      BOOLEAN NOT NULL DEFAULT FALSE,
    active         BOOLEAN NOT NULL DEFAULT TRUE,
    updated_by     TEXT,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (firm_id, model_id)
);

DO $$
BEGIN
    EXECUTE 'ALTER TABLE ai_models ENABLE ROW LEVEL SECURITY';
    EXECUTE 'DROP POLICY IF EXISTS firm_isolation ON ai_models';
    EXECUTE $p$CREATE POLICY firm_isolation ON ai_models TO precentis_app
               USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
               WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$;
    EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON ai_models TO precentis_app';
END $$;
