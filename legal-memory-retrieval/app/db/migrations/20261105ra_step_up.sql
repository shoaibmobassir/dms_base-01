-- Plan 38 R8.3: confirm it is you before a sensitive action (step-up).
-- verified_at: when the person last proved who they are in this session (signing in counts); verified_how says how.
ALTER TABLE auth_sessions ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ;
ALTER TABLE auth_sessions ADD COLUMN IF NOT EXISTS verified_how TEXT;
UPDATE auth_sessions SET verified_at = created_at, verified_how = amr
 WHERE verified_at IS NULL AND kind = 'browser';
-- A single sign-on round trip made only to confirm an existing session names that session (its hash), so the
-- callback refreshes it instead of starting a new one.
ALTER TABLE oidc_login_requests ADD COLUMN IF NOT EXISTS step_up_session_hash TEXT;
