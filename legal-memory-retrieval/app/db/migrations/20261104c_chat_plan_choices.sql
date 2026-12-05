-- The lawyer's own choices for a conversation's turn plan (plan 38, phase 2). Additive; safe to re-run.
--
--   chat_sessions.plan_choices  {"scope": {"kind": "client"|"firm"|"attachments", "value": ...}, "mode": "...",
--                                "forum": "international"|"india"|"none"}
--       A choice made on a composer chip stays for the rest of the conversation until changed back to Auto.
--       A matter chosen as the scope stays in chat_sessions.matter_id, as before.

ALTER TABLE chat_sessions ADD COLUMN IF NOT EXISTS plan_choices JSONB NOT NULL DEFAULT '{}'::jsonb;
