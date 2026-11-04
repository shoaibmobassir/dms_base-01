-- Risk flags in reviews, always against a stated position (plan 38, phase 5). Additive.
--
--   tab_columns.assess / risk_position  a column can judge each answer against the firm's position
--                                       ("Cap at least 100% of annual fees").
--   tab_cells.flag / flag_reason        the model's judgment: standard | attention | problem | not_found, and why.
--   tab_cells.flag_override*            a lawyer's own flag, kept beside the model's and audited.

ALTER TABLE tab_columns ADD COLUMN IF NOT EXISTS assess TEXT NOT NULL DEFAULT 'none';
ALTER TABLE tab_columns ADD COLUMN IF NOT EXISTS risk_position TEXT;
ALTER TABLE tab_cells ADD COLUMN IF NOT EXISTS flag TEXT;
ALTER TABLE tab_cells ADD COLUMN IF NOT EXISTS flag_reason TEXT;
ALTER TABLE tab_cells ADD COLUMN IF NOT EXISTS flag_override TEXT;
ALTER TABLE tab_cells ADD COLUMN IF NOT EXISTS flag_override_reason TEXT;
ALTER TABLE tab_cells ADD COLUMN IF NOT EXISTS flag_override_by TEXT;
ALTER TABLE tab_cells ADD COLUMN IF NOT EXISTS flag_override_at TIMESTAMPTZ;
DO $$ BEGIN
    ALTER TABLE tab_columns ADD CONSTRAINT tab_columns_assess_check CHECK (assess IN ('none', 'risk'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN
    ALTER TABLE tab_cells ADD CONSTRAINT tab_cells_flag_check
        CHECK (flag IS NULL OR flag IN ('standard', 'attention', 'problem', 'not_found'));
    ALTER TABLE tab_cells ADD CONSTRAINT tab_cells_flag_override_check
        CHECK (flag_override IS NULL OR flag_override IN ('standard', 'attention', 'problem', 'not_found'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
