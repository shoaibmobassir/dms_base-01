-- A turn paused for the lawyer's answers keeps what it needs to continue (plan 38, phase 3). Additive.
--
--   chat_messages.resume_state  the model's messages up to its question, the documents in play, the text already
--       read and the questions asked. Set when an answer pauses; cleared the moment the answers arrive (one use),
--       so the same answer cannot be continued twice. NULL when there is nothing to continue.

ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS resume_state JSONB;
