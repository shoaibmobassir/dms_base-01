-- Plan 32: a key can carry the 'context' scope (AI agents: the context API and the AI-client endpoint). The older
-- scopes stay allowed so keys made earlier keep their rows; the code no longer grants 'scim' or 'addin' any path.
ALTER TABLE api_keys DROP CONSTRAINT IF EXISTS api_keys_scopes_check;
ALTER TABLE api_keys ADD CONSTRAINT api_keys_scopes_check
    CHECK (scopes <@ ARRAY['full', 'read', 'mcp', 'context', 'sync', 'scim', 'addin']::text[] AND cardinality(scopes) > 0);
