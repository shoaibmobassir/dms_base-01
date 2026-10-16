-- Organizations, part 4 (plan 25 S2b).
--   * A row written with no firm named is refused (NOT NULL) instead of falling to the first firm. Requests
--     always name their firm; scripts name theirs (DEFAULT_FIRM_ID); background jobs act per firm.
--   * The webhook cursor is kept per firm, as the sender now does its rounds one firm at a time.
-- Safe to re-run.

CREATE OR REPLACE FUNCTION current_firm_id() RETURNS TEXT
LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('app.firm_id', true), '')
$$;

ALTER TABLE webhook_cursor DROP CONSTRAINT IF EXISTS webhook_cursor_pkey;
ALTER TABLE webhook_cursor ADD PRIMARY KEY (firm_id);
