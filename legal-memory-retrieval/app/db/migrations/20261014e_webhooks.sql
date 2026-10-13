-- Webhooks (plan 23, pile 2). Additive and safe to re-run.
--
-- Another system is told when something happens here (a matter opens, a document is added, an email is
-- filed, access changes) instead of asking over and over. The source is the audit trail, which already
-- records every such thing once; nothing new has to remember to announce itself.

CREATE TABLE IF NOT EXISTS webhook_endpoints (
    endpoint_id          TEXT PRIMARY KEY,
    name                 TEXT NOT NULL,
    url                  TEXT NOT NULL,
    secret               TEXT NOT NULL,                 -- signs each delivery so the receiver knows it is ours
    events               TEXT[] NOT NULL,               -- exact names ("matter.create") or groups ("document.*")
    include_detail       BOOLEAN NOT NULL DEFAULT false, -- also send what the audit trail noted (titles, reasons)
    active               BOOLEAN NOT NULL DEFAULT true,
    paused_reason        TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_success_at      TIMESTAMPTZ,
    last_failure_at      TIMESTAMPTZ,
    created_by           TEXT,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
    delivery_id     BIGSERIAL PRIMARY KEY,
    endpoint_id     TEXT NOT NULL REFERENCES webhook_endpoints (endpoint_id) ON DELETE CASCADE,
    audit_seq       BIGINT,                             -- the audit entry it reports; NULL for a test message
    event_type      TEXT NOT NULL,
    payload         JSONB NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'delivered', 'dead')),
    attempts        INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    response_status INTEGER,
    last_error      TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    delivered_at    TIMESTAMPTZ,
    UNIQUE (endpoint_id, audit_seq)
);
CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_due ON webhook_deliveries (next_attempt_at) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_endpoint ON webhook_deliveries (endpoint_id, delivery_id DESC);

-- How far through the audit trail the announcer has read. It starts at the end: history is not replayed.
CREATE TABLE IF NOT EXISTS webhook_cursor (
    only_row BOOLEAN PRIMARY KEY DEFAULT true CHECK (only_row),
    last_seq BIGINT NOT NULL
);
INSERT INTO webhook_cursor (only_row, last_seq)
SELECT true, coalesce((SELECT max(seq) FROM audit_events), 0)
ON CONFLICT (only_row) DO NOTHING;
