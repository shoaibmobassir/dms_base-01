-- The firm template library is a workspace too: its layout is remembered like any other (UX audit BG-1:
-- saving it failed the scope check with a 500 on every change). Safe to re-run.

ALTER TABLE workbench_state DROP CONSTRAINT IF EXISTS workbench_state_scope_key_check;
ALTER TABLE workbench_state ADD CONSTRAINT workbench_state_scope_key_check
    CHECK (scope_key ~ '^(matter|project|library|firm):[A-Za-z0-9_.-]{1,80}$');
