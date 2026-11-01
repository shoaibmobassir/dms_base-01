-- Plan 35 F13: a browser sign-in is tied to the browser that started it (login CSRF). The login row keeps a hash of a
-- one-time value set as a cookie when the sign-in begins; the callback must present it. Additive; safe to re-run.
ALTER TABLE oidc_login_requests ADD COLUMN IF NOT EXISTS binding_hash TEXT;
