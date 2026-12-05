-- Plan 39: a sign-in step may be confirmed by a code emailed through Supabase Auth (firm setting auth.second_factor),
-- and "forgot your password" may send such a code. The step records which kind it is and the address it went to.
ALTER TABLE auth_mfa_challenges ADD COLUMN IF NOT EXISTS method TEXT NOT NULL DEFAULT 'totp';
ALTER TABLE auth_mfa_challenges ADD COLUMN IF NOT EXISTS email TEXT;
ALTER TABLE auth_mfa_challenges DROP CONSTRAINT IF EXISTS auth_mfa_challenges_method_check;
ALTER TABLE auth_mfa_challenges ADD CONSTRAINT auth_mfa_challenges_method_check CHECK (method IN ('totp', 'email', 'reset'));
