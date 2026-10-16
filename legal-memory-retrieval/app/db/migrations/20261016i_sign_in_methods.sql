-- Sign-in, per firm (plan 25 S4).
--   * firm_idp: a firm's own single sign-on provider. The client secret is stored encrypted.
--   * A login request remembers which firm it is for; a session records how it was signed in (amr).
--   * Passwords (scrypt), authenticator apps (TOTP, RFC 6238), one-time recovery codes, the short step between a
--     correct password and the code, and emailed set/reset links. Only hashes of secrets the person types or
--     receives are kept; the authenticator secret is encrypted, as it must be read back to check a code.
-- Every table belongs to a firm and gets the same row-level security as the rest; the sign-in login may use
-- them before the firm is known. Safe to re-run.

CREATE TABLE IF NOT EXISTS firm_idp (
    firm_id           TEXT PRIMARY KEY REFERENCES firms (firm_id) ON DELETE CASCADE,
    issuer            TEXT NOT NULL,
    client_id         TEXT NOT NULL,
    client_secret_enc TEXT NOT NULL,
    scopes            TEXT NOT NULL DEFAULT 'openid email profile',
    updated_by        TEXT,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE oidc_login_requests ADD COLUMN IF NOT EXISTS firm_id TEXT REFERENCES firms (firm_id);
ALTER TABLE auth_sessions ADD COLUMN IF NOT EXISTS amr TEXT NOT NULL DEFAULT 'sso';

CREATE TABLE IF NOT EXISTS member_credentials (
    member_id       TEXT PRIMARY KEY REFERENCES members (member_id) ON DELETE CASCADE,
    firm_id         TEXT NOT NULL REFERENCES firms (firm_id) DEFAULT current_firm_id(),
    password_hash   TEXT NOT NULL,
    password_set_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    failed_count    INT NOT NULL DEFAULT 0,
    locked_until    TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS member_totp (
    member_id    TEXT PRIMARY KEY REFERENCES members (member_id) ON DELETE CASCADE,
    firm_id      TEXT NOT NULL REFERENCES firms (firm_id) DEFAULT current_firm_id(),
    secret_enc   TEXT NOT NULL,
    confirmed_at TIMESTAMPTZ,
    last_step    BIGINT NOT NULL DEFAULT 0,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS member_recovery_codes (
    code_hash TEXT PRIMARY KEY,
    member_id TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    firm_id   TEXT NOT NULL REFERENCES firms (firm_id) DEFAULT current_firm_id(),
    used_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_recovery_member ON member_recovery_codes (member_id);

-- Between a correct password and the authenticator code: short-lived, a few tries.
CREATE TABLE IF NOT EXISTS auth_mfa_challenges (
    challenge_hash TEXT PRIMARY KEY,
    member_id      TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    firm_id        TEXT NOT NULL REFERENCES firms (firm_id) DEFAULT current_firm_id(),
    next_path      TEXT NOT NULL DEFAULT '/ui/',
    attempts       INT NOT NULL DEFAULT 0,
    expires_at     TIMESTAMPTZ NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- A link that lets someone set their first password (invite) or a new one (reset). Used once.
CREATE TABLE IF NOT EXISTS password_tokens (
    token_hash TEXT PRIMARY KEY,
    member_id  TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    firm_id    TEXT NOT NULL REFERENCES firms (firm_id) DEFAULT current_firm_id(),
    purpose    TEXT NOT NULL CHECK (purpose IN ('invite', 'reset')),
    created_by TEXT,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at    TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_password_tokens_member ON password_tokens (member_id);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['firm_idp', 'member_credentials', 'member_totp', 'member_recovery_codes',
                             'auth_mfa_challenges', 'password_tokens'] LOOP
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I (firm_id)', 'idx_' || t || '_firm', t);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS firm_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY firm_isolation ON %I TO precentis_app
                          USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
                          WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$, t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO precentis_app', t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO precentis_auth', t);
    END LOOP;
END $$;
ALTER TABLE firm_idp ALTER COLUMN firm_id SET DEFAULT current_firm_id();
