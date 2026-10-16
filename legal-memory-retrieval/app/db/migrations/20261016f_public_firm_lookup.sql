-- Routes without a signed-in member find their firm from the credential they carry (plan 25 S2). The sign-in
-- login may read exactly the columns that map such a credential to a firm, nothing else in those tables.
-- Safe to re-run.
GRANT SELECT (token_hash, firm_id) ON share_links TO precentis_auth;
GRANT SELECT (token_hash, firm_id) ON calendar_feeds TO precentis_auth;
GRANT SELECT (matter_id, filing_token, firm_id) ON matters TO precentis_auth;

-- Whether a caller is a service account (confined to its sync routes) is read from its roles before the firm
-- is known.
GRANT SELECT ON member_roles, role_permissions TO precentis_auth;
