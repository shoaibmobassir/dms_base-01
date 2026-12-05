-- Plan 48: MatterOps — time, pending matters, rates, billing arrangements, invoices, payments, reminders,
-- intake drafts, KYC and readiness. Money is integer minor units (paise, cents) with an ISO currency.
-- Additive; safe to re-run.

-- ── matter codes: short client codes and firm-wide counters ─────────────────
ALTER TABLE clients ADD COLUMN IF NOT EXISTS short_code TEXT;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS billing_email TEXT;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS billing_contact TEXT;
ALTER TABLE members ADD COLUMN IF NOT EXISTS phone TEXT;   -- WhatsApp intake recognises a member by it
CREATE UNIQUE INDEX IF NOT EXISTS clients_short_code_uq ON clients (firm_id, upper(short_code)) WHERE short_code IS NOT NULL;

CREATE TABLE IF NOT EXISTS ops_counters (
    firm_id   TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    scope_key TEXT NOT NULL,             -- e.g. 'matter:fy:2026-27', 'invoice:fy:2026-27'
    n         BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (firm_id, scope_key)
);

-- ── billing rates (firm default by seniority or person; per-matter override) ─
CREATE TABLE IF NOT EXISTS billing_rates (
    rate_id           TEXT PRIMARY KEY,
    firm_id           TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    matter_id         TEXT REFERENCES matters (matter_id) ON DELETE CASCADE,  -- NULL = firm-wide
    member_id         TEXT REFERENCES members (member_id) ON DELETE CASCADE,  -- NULL = by seniority
    seniority         TEXT,                                                    -- members.role, e.g. 'Partner'
    currency          TEXT NOT NULL DEFAULT 'INR' CHECK (currency ~ '^[A-Z]{3}$'),
    hourly_minor      BIGINT NOT NULL CHECK (hourly_minor >= 0),
    cost_hourly_minor BIGINT NOT NULL DEFAULT 0 CHECK (cost_hourly_minor >= 0),
    updated_by        TEXT,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (member_id IS NOT NULL OR seniority IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS billing_rates_scope_uq
    ON billing_rates (firm_id, coalesce(matter_id, ''), coalesce(member_id, ''), coalesce(lower(seniority), ''), currency);

-- ── how a matter is billed ──────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS matter_billing (
    matter_id             TEXT PRIMARY KEY REFERENCES matters (matter_id) ON DELETE CASCADE,
    firm_id               TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    arrangement           TEXT NOT NULL DEFAULT 'hourly'
                          CHECK (arrangement IN ('hourly', 'fixed', 'retainer', 'capped', 'milestone', 'success')),
    currency              TEXT NOT NULL DEFAULT 'INR' CHECK (currency ~ '^[A-Z]{3}$'),
    fixed_fee_minor       BIGINT CHECK (fixed_fee_minor IS NULL OR fixed_fee_minor >= 0),
    retainer_minor        BIGINT CHECK (retainer_minor IS NULL OR retainer_minor >= 0),   -- per billing period
    cap_minor             BIGINT CHECK (cap_minor IS NULL OR cap_minor >= 0),
    success_fee_minor     BIGINT CHECK (success_fee_minor IS NULL OR success_fee_minor >= 0),
    success_terms         TEXT NOT NULL DEFAULT '',
    estimated_value_minor BIGINT CHECK (estimated_value_minor IS NULL OR estimated_value_minor >= 0),
    tax_bps               INTEGER NOT NULL DEFAULT 1800 CHECK (tax_bps BETWEEN 0 AND 10000),
    payment_terms_days    INTEGER NOT NULL DEFAULT 30 CHECK (payment_terms_days BETWEEN 0 AND 365),
    frequency             TEXT NOT NULL DEFAULT 'monthly'
                          CHECK (frequency IN ('monthly', 'quarterly', 'milestone', 'completion')),
    instructions          TEXT NOT NULL DEFAULT '',
    engagement_status     TEXT NOT NULL DEFAULT 'none' CHECK (engagement_status IN ('none', 'issued', 'signed')),
    engagement_document_id TEXT,
    billing_active        BOOLEAN NOT NULL DEFAULT true,
    row_version           INTEGER NOT NULL DEFAULT 1,
    updated_by            TEXT,
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS matter_milestones (
    milestone_id TEXT PRIMARY KEY,
    firm_id      TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    matter_id    TEXT NOT NULL REFERENCES matters (matter_id) ON DELETE CASCADE,
    label        TEXT NOT NULL CHECK (length(btrim(label)) BETWEEN 1 AND 200),
    amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0),
    status       TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'reached', 'invoiced')),
    reached_at   TIMESTAMPTZ,
    invoice_id   TEXT,
    sort_order   INTEGER NOT NULL DEFAULT 0,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS matter_milestones_matter_idx ON matter_milestones (matter_id);

-- ── pending matters: record time before the matter is formally open ─────────
CREATE TABLE IF NOT EXISTS pending_matters (
    pending_id          TEXT PRIMARY KEY,
    firm_id             TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    label               TEXT NOT NULL CHECK (length(btrim(label)) BETWEEN 1 AND 200),
    client_id           TEXT REFERENCES clients (client_id),
    client_name         TEXT NOT NULL DEFAULT '',
    created_by          TEXT NOT NULL REFERENCES members (member_id),
    status              TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'converted', 'dropped')),
    converted_matter_id TEXT REFERENCES matters (matter_id) ON DELETE SET NULL,
    converted_by        TEXT,
    converted_at        TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS pending_matters_open_idx ON pending_matters (firm_id, status);

-- ── time ────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS time_entries (
    entry_id          TEXT PRIMARY KEY,
    firm_id           TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    member_id         TEXT NOT NULL REFERENCES members (member_id),
    matter_id         TEXT REFERENCES matters (matter_id),
    pending_id        TEXT REFERENCES pending_matters (pending_id),
    work_date         DATE NOT NULL,
    minutes           INTEGER NOT NULL CHECK (minutes BETWEEN 0 AND 1440),
    narrative         TEXT NOT NULL DEFAULT '' CHECK (length(narrative) <= 4000),
    billable          BOOLEAN NOT NULL DEFAULT true,
    currency          TEXT NOT NULL DEFAULT 'INR',
    rate_minor        BIGINT NOT NULL DEFAULT 0,       -- hourly rate when recorded (snapshot)
    cost_minor        BIGINT NOT NULL DEFAULT 0,       -- hourly internal cost when recorded (snapshot)
    status            TEXT NOT NULL DEFAULT 'recorded' CHECK (status IN ('recorded', 'billed', 'written_off')),
    invoice_id        TEXT,
    timer_started_at  TIMESTAMPTZ,                     -- non-NULL while a timer runs on this entry
    moved_from_pending TEXT,                           -- audit: the pending matter it was moved from
    row_version       INTEGER NOT NULL DEFAULT 1,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((matter_id IS NULL) <> (pending_id IS NULL))
);
CREATE INDEX IF NOT EXISTS time_entries_member_date_idx ON time_entries (member_id, work_date);
CREATE INDEX IF NOT EXISTS time_entries_matter_idx ON time_entries (matter_id, status);
CREATE INDEX IF NOT EXISTS time_entries_pending_idx ON time_entries (pending_id) WHERE pending_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS time_entries_one_timer_uq ON time_entries (member_id) WHERE timer_started_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS expenses (
    expense_id   TEXT PRIMARY KEY,
    firm_id      TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    matter_id    TEXT NOT NULL REFERENCES matters (matter_id),
    member_id    TEXT NOT NULL REFERENCES members (member_id),
    incurred_on  DATE NOT NULL,
    description  TEXT NOT NULL CHECK (length(btrim(description)) BETWEEN 1 AND 500),
    amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0),
    currency     TEXT NOT NULL DEFAULT 'INR',
    billable     BOOLEAN NOT NULL DEFAULT true,
    status       TEXT NOT NULL DEFAULT 'recorded' CHECK (status IN ('recorded', 'billed', 'written_off')),
    invoice_id   TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS expenses_matter_idx ON expenses (matter_id, status);

-- ── invoices ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS invoices (
    invoice_id      TEXT PRIMARY KEY,
    firm_id         TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    invoice_number  TEXT NOT NULL,
    matter_id       TEXT NOT NULL REFERENCES matters (matter_id),
    client_id       TEXT REFERENCES clients (client_id),
    period_start    DATE,
    period_end      DATE,
    currency        TEXT NOT NULL DEFAULT 'INR',
    fees_minor      BIGINT NOT NULL DEFAULT 0,
    expenses_minor  BIGINT NOT NULL DEFAULT 0,
    discount_minor  BIGINT NOT NULL DEFAULT 0,
    tax_bps         INTEGER NOT NULL DEFAULT 0,
    tax_minor       BIGINT NOT NULL DEFAULT 0,
    total_minor     BIGINT NOT NULL DEFAULT 0,
    paid_minor      BIGINT NOT NULL DEFAULT 0,
    stage           TEXT NOT NULL DEFAULT 'draft'
                    CHECK (stage IN ('draft', 'partner_review', 'finance_review', 'approved', 'sent', 'part_paid', 'paid',
                                     'written_off', 'cancelled')),
    stage_owner     TEXT REFERENCES members (member_id),
    issued_on       DATE,
    due_on          DATE,
    notes           TEXT NOT NULL DEFAULT '',
    created_by      TEXT,
    row_version     INTEGER NOT NULL DEFAULT 1,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS invoices_number_uq ON invoices (firm_id, lower(invoice_number));
CREATE INDEX IF NOT EXISTS invoices_stage_idx ON invoices (firm_id, stage);
CREATE INDEX IF NOT EXISTS invoices_matter_idx ON invoices (matter_id);
CREATE INDEX IF NOT EXISTS invoices_client_idx ON invoices (client_id);

CREATE TABLE IF NOT EXISTS invoice_lines (
    line_id        TEXT PRIMARY KEY,
    firm_id        TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    invoice_id     TEXT NOT NULL REFERENCES invoices (invoice_id) ON DELETE CASCADE,
    kind           TEXT NOT NULL CHECK (kind IN ('time', 'expense', 'fixed', 'retainer', 'milestone', 'success', 'cap', 'adjustment')),
    time_entry_id  TEXT REFERENCES time_entries (entry_id),
    expense_id     TEXT REFERENCES expenses (expense_id),
    milestone_id   TEXT REFERENCES matter_milestones (milestone_id),
    description    TEXT NOT NULL DEFAULT '',
    member_id      TEXT,
    work_date      DATE,
    minutes        INTEGER,
    rate_minor     BIGINT,
    amount_minor   BIGINT NOT NULL,
    sort_order     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS invoice_lines_invoice_idx ON invoice_lines (invoice_id);

CREATE TABLE IF NOT EXISTS invoice_stage_log (
    log_id     BIGSERIAL PRIMARY KEY,
    firm_id    TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    invoice_id TEXT NOT NULL REFERENCES invoices (invoice_id) ON DELETE CASCADE,
    from_stage TEXT,
    to_stage   TEXT NOT NULL,
    actor      TEXT,
    note       TEXT NOT NULL DEFAULT '',
    at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS invoice_stage_log_invoice_idx ON invoice_stage_log (invoice_id);

CREATE TABLE IF NOT EXISTS payments (
    payment_id   TEXT PRIMARY KEY,
    firm_id      TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    invoice_id   TEXT NOT NULL REFERENCES invoices (invoice_id),
    received_on  DATE NOT NULL,
    amount_minor BIGINT NOT NULL CHECK (amount_minor > 0),
    method       TEXT NOT NULL DEFAULT 'bank_transfer',
    reference    TEXT NOT NULL DEFAULT '',
    recorded_by  TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS payments_invoice_idx ON payments (invoice_id);

-- ── reminders, notifications, client email drafts ───────────────────────────
CREATE TABLE IF NOT EXISTS reminder_rules (
    rule_id   TEXT PRIMARY KEY,
    firm_id   TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    name      TEXT NOT NULL,
    trigger   TEXT NOT NULL CHECK (trigger IN ('before_due', 'after_due')),
    days      INTEGER NOT NULL CHECK (days BETWEEN 0 AND 365),
    notify    TEXT NOT NULL CHECK (notify IN ('finance', 'partner', 'client_draft')),
    active    BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS reminder_log (
    firm_id    TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    rule_id    TEXT NOT NULL REFERENCES reminder_rules (rule_id) ON DELETE CASCADE,
    invoice_id TEXT NOT NULL REFERENCES invoices (invoice_id) ON DELETE CASCADE,
    fired_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (rule_id, invoice_id)
);

CREATE TABLE IF NOT EXISTS ops_notifications (
    notification_id TEXT PRIMARY KEY,
    firm_id         TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    member_id       TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    kind            TEXT NOT NULL,
    title           TEXT NOT NULL,
    body            TEXT NOT NULL DEFAULT '',
    link            TEXT NOT NULL DEFAULT '',
    entity_type     TEXT,
    entity_id       TEXT,
    read_at         TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ops_notifications_member_idx ON ops_notifications (member_id, read_at, created_at DESC);

CREATE TABLE IF NOT EXISTS client_email_drafts (
    draft_id    TEXT PRIMARY KEY,
    firm_id     TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    invoice_id  TEXT REFERENCES invoices (invoice_id) ON DELETE CASCADE,
    client_id   TEXT REFERENCES clients (client_id),
    to_email    TEXT NOT NULL DEFAULT '',
    subject     TEXT NOT NULL,
    body        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approved', 'sent', 'discarded')),
    reason      TEXT NOT NULL DEFAULT '',
    decided_by  TEXT,
    decided_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ── intake drafts (form, pasted text, email, WhatsApp) ───────────────────────
CREATE TABLE IF NOT EXISTS matter_drafts (
    draft_id    TEXT PRIMARY KEY,
    firm_id     TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    source      TEXT NOT NULL CHECK (source IN ('form', 'text', 'email', 'whatsapp')),
    raw_text    TEXT NOT NULL DEFAULT '' CHECK (length(raw_text) <= 50000),
    sender      TEXT NOT NULL DEFAULT '',
    extracted   JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by  TEXT REFERENCES members (member_id),
    status      TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'opened', 'discarded')),
    matter_id   TEXT REFERENCES matters (matter_id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS matter_drafts_creator_idx ON matter_drafts (created_by, status);

-- ── KYC vault ───────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS client_kyc_items (
    item_id     TEXT PRIMARY KEY,
    firm_id     TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    client_id   TEXT NOT NULL REFERENCES clients (client_id) ON DELETE CASCADE,
    kind        TEXT NOT NULL CHECK (kind IN ('pan', 'gst', 'incorporation', 'signatory', 'address', 'bank',
                                              'beneficial_owner', 'other')),
    value       TEXT NOT NULL DEFAULT '' CHECK (length(value) <= 500),
    document_id TEXT,
    verified_by TEXT,
    verified_at TIMESTAMPTZ,
    expires_on  DATE,
    created_by  TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS client_kyc_kind_uq ON client_kyc_items (client_id, kind) WHERE kind <> 'other';

-- ── limitation / deadline flags on a matter ─────────────────────────────────
CREATE TABLE IF NOT EXISTS matter_deadlines (
    deadline_id  TEXT PRIMARY KEY,
    firm_id      TEXT NOT NULL DEFAULT current_firm_id() REFERENCES firms (firm_id),
    matter_id    TEXT NOT NULL REFERENCES matters (matter_id) ON DELETE CASCADE,
    kind         TEXT NOT NULL DEFAULT 'deadline' CHECK (kind IN ('limitation', 'hearing', 'filing', 'notice', 'renewal', 'deadline')),
    label        TEXT NOT NULL CHECK (length(btrim(label)) BETWEEN 1 AND 300),
    due_on       DATE NOT NULL,
    basis        TEXT NOT NULL DEFAULT '',     -- e.g. 'Order dated 14 Nov 2026 + 30 days'
    done_at      TIMESTAMPTZ,
    created_by   TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS matter_deadlines_due_idx ON matter_deadlines (firm_id, due_on) WHERE done_at IS NULL;

-- ── row-level security for every new table ──────────────────────────────────
DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['ops_counters', 'billing_rates', 'matter_billing', 'matter_milestones', 'pending_matters',
                             'time_entries', 'expenses', 'invoices', 'invoice_lines', 'invoice_stage_log', 'payments',
                             'reminder_rules', 'reminder_log', 'ops_notifications', 'client_email_drafts', 'matter_drafts',
                             'client_kyc_items', 'matter_deadlines'] LOOP
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I (firm_id)', 'idx_' || t || '_firm', t);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS firm_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY firm_isolation ON %I TO precentis_app
                          USING (firm_id = nullif(current_setting('app.firm_id', true), ''))
                          WITH CHECK (firm_id = nullif(current_setting('app.firm_id', true), ''))$p$, t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO precentis_app', t);
    END LOOP;
    GRANT USAGE, SELECT ON SEQUENCE invoice_stage_log_log_id_seq TO precentis_app;
END $$;

-- ── roles and permissions ───────────────────────────────────────────────────
INSERT INTO firm_roles (firm_id, role_key, name, description)
SELECT f.firm_id, 'finance', 'Finance', 'Billing, invoices, payments and receivables across the firm.'
FROM firms f WHERE f.firm_id <> 'FIRM-SYSTEM'
ON CONFLICT DO NOTHING;

INSERT INTO role_permissions (firm_id, role_key, permission)
SELECT r.firm_id, r.role_key, p.permission
FROM firm_roles r
JOIN (VALUES
    ('partner', 'time.record'), ('fee_earner', 'time.record'), ('paralegal', 'time.record'),
    ('partner', 'billing.manage'),
    ('finance', 'content.edit'), ('finance', 'billing.manage'), ('finance', 'finance.manage'), ('finance', 'ops.firm_view'),
    ('firm_admin', 'billing.manage'), ('firm_admin', 'finance.manage'), ('firm_admin', 'ops.firm_view')
) AS p (role_key, permission) ON p.role_key = r.role_key
ON CONFLICT DO NOTHING;

-- Default reminder ladder for every firm (doc §6.2).
INSERT INTO reminder_rules (rule_id, firm_id, name, trigger, days, notify)
SELECT 'RR-' || f.firm_id || '-' || v.k, f.firm_id, v.name, v.trig, v.days, v.notify
FROM firms f
CROSS JOIN (VALUES
    ('D5', 'Due in 5 days', 'before_due', 5, 'finance'),
    ('O7', '7 days overdue', 'after_due', 7, 'finance'),
    ('O15', '15 days overdue', 'after_due', 15, 'partner'),
    ('O30', '30 days overdue: draft a reminder to the client', 'after_due', 30, 'client_draft')
) AS v (k, name, trig, days, notify)
WHERE f.firm_id <> 'FIRM-SYSTEM'
ON CONFLICT DO NOTHING;
