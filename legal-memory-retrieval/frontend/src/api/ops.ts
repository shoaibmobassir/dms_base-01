// MatterOps requests share a scoped cache and refresh on live matter and billing events.
import { apiFetch, authHeaders } from './client'
import { useScopedQuery } from './resources'

const enc = encodeURIComponent
const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) })
const qs = (p: Record<string, string | number | boolean | null | undefined>) => {
  const s = Object.entries(p).filter(([, v]) => v !== undefined && v !== null && v !== '').map(([k, v]) => `${k}=${enc(String(v))}`).join('&')
  return s ? `?${s}` : ''
}

// ── money and time ───────────────────────────────────────────────────────────

/** Minor units → display. INR uses Indian grouping (₹33,65,950). */
export function money(minor: number | null | undefined, currency = 'INR'): string {
  if (minor === null || minor === undefined) return '—'
  const neg = minor < 0
  const v = Math.abs(minor) / 100
  const opts = { minimumFractionDigits: v % 1 ? 2 : 0, maximumFractionDigits: 2 }
  const body = currency === 'INR' ? `₹${v.toLocaleString('en-IN', opts)}` : `${currency} ${v.toLocaleString('en-US', opts)}`
  return neg ? `-${body}` : body
}
export const toMinor = (major: string | number) => Math.round(Number(String(major).replace(/,/g, '')) * 100)

// ── types ────────────────────────────────────────────────────────────────────

export type TimeEntry = {
  entry_id: string; member_id: string; member_name?: string; matter_id: string | null; pending_id: string | null; work_date: string
  minutes: number; hours: number; narrative: string; billable: boolean; currency: string; rate_minor: number; value_minor: number
  status: 'recorded' | 'billed' | 'written_off'; invoice_id: string | null; timer_started_at: string | null; running_minutes?: number
  matter_code?: string | null; matter_title?: string | null; client_name?: string | null; pending?: boolean; row_version: number
  moved_from_pending?: string | null
}
export type Week = {
  start: string; end: string; items: TimeEntry[]; minutes_by_day: Record<string, number>; total_minutes: number
  billable_minutes: number; running: TimeEntry | null
}
export type Pickable = {
  kind: 'matter' | 'pending'; matter_id?: string; pending_id?: string; matter_code: string | null; title: string
  client_name: string | null; status: string
}
export type PendingMatter = {
  pending_id: string; label: string; client_id: string | null; client_name: string; created_by: string; status: string
  minutes: number; created_at: string; hours?: number; people?: number; score?: number
}
export type BillingTerms = {
  matter_id: string; arrangement: 'hourly' | 'fixed' | 'retainer' | 'capped' | 'milestone' | 'success'; currency: string
  fixed_fee_minor: number | null; retainer_minor: number | null; cap_minor: number | null; success_fee_minor: number | null
  success_terms: string; estimated_value_minor: number | null; tax_bps: number; payment_terms_days: number
  frequency: string; instructions: string; engagement_status: 'none' | 'issued' | 'signed'; billing_active: boolean
  row_version: number; is_default?: boolean; can_edit?: boolean
  milestones: { milestone_id: string; label: string; amount_minor: number | null; status: string }[]
}
export type Economics = {
  matter_code: string; arrangement: string; currency: string; value_minor: number | null; billed_minor: number; collected_minor: number
  outstanding_minor: number; remaining_fee_minor: number | null; internal_cost_minor: number; margin_minor: number
  projected_margin_minor: number | null; hours: number; billable_hours: number; wip_minor: number; wip_hours: number
  unbilled_expenses_minor: number; realisation_per_hour_minor: number | null; cap_used_pct: number | null
}
export type InvoiceLine = {
  line_id: string; kind: string; description: string; member_id: string | null; member_name?: string | null; work_date: string | null
  minutes: number | null; rate_minor: number | null; amount_minor: number
}
export type InvoiceStage = 'draft' | 'partner_review' | 'finance_review' | 'approved' | 'sent' | 'part_paid' | 'paid' | 'written_off' | 'cancelled'
export type Invoice = {
  invoice_id: string; invoice_number: string; matter_id: string; client_id: string | null; currency: string
  fees_minor: number; expenses_minor: number; discount_minor: number; tax_bps: number; tax_minor: number; total_minor: number
  paid_minor: number; balance_minor: number; stage: InvoiceStage; stage_label: string; stage_owner: string | null
  stage_owner_name?: string | null; issued_on: string | null; due_on: string | null; days_overdue?: number | null
  period_start: string | null; period_end: string | null; notes: string; row_version: number
  matter_code?: string; matter_title?: string; client_name?: string | null
  matter?: { matter_id: string; matter_code: string; matter_number: string | null; title: string; client_name: string | null; status?: string | null }
  lines?: InvoiceLine[]; history?: { from_stage: string | null; to_stage: string; actor_name: string | null; note: string; at: string }[]
  payments?: { payment_id: string; received_on: string; amount_minor: number; method: string; reference: string }[]
  actions?: string[]
}
export type Receivable = {
  invoice_id: string; invoice_number: string; matter_id: string; matter_code: string; matter_title: string; client_name: string | null
  currency: string; total_minor: number; paid_minor: number; balance_minor: number; due_on: string; days_overdue: number | null
  overdue: boolean; due_in_days: number | null; bucket: string; stage: string
}
export type Receivables = {
  items: Receivable[]; outstanding_by_currency: Record<string, number>; overdue_by_currency: Record<string, number>
  aging: Record<string, Record<string, number>>; scope: 'firm' | 'mine'
}
export type Unbilled = {
  items: { matter_id: string; matter_code: string; title: string; client_name: string | null; currency: string; hours: number
           value_minor: number; stale_minor: number; oldest: string; arrangement: string }[]
  total_by_currency: Record<string, number>; stale_by_currency: Record<string, number>; older_than_days: number
}
export type Deadline = { deadline_id: string; matter_id: string; matter_code?: string; matter_title?: string; kind: string; label: string; due_on: string; days_left: number; basis: string; done_at: string | null }
export type Notification = { notification_id: string; kind: string; title: string; body: string; link: string; read_at: string | null; created_at: string; entity_type: string | null; entity_id: string | null }
export type OpsHome = {
  today: string; scope: 'firm' | 'mine'
  counts: { active_matters: number; leading: number; new_this_month: number; pending_openings: number; invoices_awaiting_me: number
            overdue_invoices: number; clients_with_unpaid_invoices: number; high_risk_matters: number }
  receivables: { outstanding_by_currency: Record<string, number>; overdue_by_currency: Record<string, number>; top: Receivable[] }
  unbilled: { total_by_currency: Record<string, number>; stale_by_currency: Record<string, number>; older_than_days: number; top: Unbilled['items'] }
  invoices_awaiting_me: Invoice[]
  deadlines: Deadline[]
  pending_openings: { matter_id: string; matter_code: string; title: string; client_name: string | null }[]
  intake_drafts: { draft_id: string; source: string; extracted: Record<string, unknown>; created_at: string }[]
  pending_time: PendingMatter[]
  flagged_matters: { matter_id: string; matter_code: string; title: string; rag: 'green' | 'amber' | 'red'; reasons: string[] }[]
  my_week: { total_minutes: number; billable_minutes: number; minutes_by_day: Record<string, number>; running: TimeEntry | null }
  notifications: Notification[]
}
export type ClientCard = {
  client: { client_id: string; client_number: string | null; name: string; industry: string | null; status: string; short_code: string | null }
  existing: true; matters_total: number; matters_visible: number; active_matters: number
  previous_matters: { matter_id: string; matter_code: string; title: string; status: string; practice_area: string | null; opened_date: string | null; lead_name: string | null }[]
  partners: string[]; practice_areas: string[]; arrangements: string[]; previous_work_documents: number; previous_work_link: string
  payments?: { raised: number; paid: number; avg_days_to_pay: number | null; avg_delay_days: number | null; outstanding_minor: number; overdue_minor: number; billed_this_year_minor: number; currency: string | null }
  kyc?: { complete: boolean; missing: string[] }
}
export type QuickOpenInput = {
  client_id?: string; client_name?: string; confirm_new_client?: boolean; conflict_check_id?: string; title: string; practice_area: string; matter_type?: string
  opposing_parties?: string[]; lead_member_id?: string; team?: { member_id: string; role: string }[]; office?: string
  billing?: { arrangement?: string; amount?: number | null; amount_minor?: number | null; currency?: string }
  forum?: string
  key_dates?: { label: string; date: string; kind?: string }[]; description?: string; template_id?: string
}
export type QuickOpenResult = {
  status: 'opened' | 'pending_conflict' | 'awaiting_conflict_clearance'; matter_id?: string; matter_code?: string
  matter_number?: string; client_id?: string; check_id?: string; pending_id?: string; message?: string
  steps: { step: string; [k: string]: unknown }[]; pending_time_matches?: number; can_view?: boolean
}

// ── queries ──────────────────────────────────────────────────────────────────

export const useOpsHome = (enabled = true) => useScopedQuery(['ops', 'home'], () => apiFetch<OpsHome>('/api/ops/home'), enabled)
export const useWeek = (start?: string, end?: string) =>
  useScopedQuery(['ops', 'time', start, end], () => apiFetch<Week>(`/api/ops/time${qs({ start, end })}`))
export const usePickable = (q: string) =>
  useScopedQuery(['ops', 'pickable', q], () => apiFetch<{ items: Pickable[] }>(`/api/ops/time/pickable${qs({ q })}`).then((r) => r.items), true, { fresh: true })
export const usePending = () => useScopedQuery(['ops', 'pending'], () => apiFetch<{ items: PendingMatter[] }>('/api/ops/pending').then((r) => r.items))
export const usePendingSuggestions = (matterId: string) =>
  useScopedQuery(['ops', 'pending-suggestions', matterId], () => apiFetch<{ items: PendingMatter[] }>(`/api/ops/matters/${enc(matterId)}/pending-suggestions`).then((r) => r.items), !!matterId)
export const useMatterTime = (matterId: string) =>
  useScopedQuery(['ops', 'matter-time', matterId], () => apiFetch<{ everyone: boolean; items: TimeEntry[]; unbilled_minutes: number; unbilled_value_minor: number }>(`/api/ops/matters/${enc(matterId)}/time`), !!matterId)
export const useBilling = (matterId: string) =>
  useScopedQuery(['ops', 'billing', matterId], () => apiFetch<BillingTerms>(`/api/ops/matters/${enc(matterId)}/billing`), !!matterId)
export const useEconomics = (matterId: string, enabled = true) =>
  useScopedQuery(['ops', 'economics', matterId], () => apiFetch<Economics>(`/api/ops/matters/${enc(matterId)}/economics`), !!matterId && enabled)
export const useMatterDeadlines = (matterId: string) =>
  useScopedQuery(['ops', 'deadlines', matterId], () => apiFetch<{ items: Deadline[] }>(`/api/ops/matters/${enc(matterId)}/deadlines`).then((r) => r.items), !!matterId)
export const useInvoices = (p: { stage?: string; matter_id?: string; client_id?: string } = {}, enabled = true) =>
  useScopedQuery(['ops', 'invoices', p.stage, p.matter_id, p.client_id], () => apiFetch<{ items: Invoice[] }>(`/api/ops/invoices${qs(p)}`).then((r) => r.items), enabled, { fresh: true })
export const useInvoice = (id: string) => useScopedQuery(['ops', 'invoice', id], () => apiFetch<Invoice>(`/api/ops/invoices/${enc(id)}`), !!id, { fresh: true, retry: false })
export const useReceivables = (mine = false) => useScopedQuery(['ops', 'receivables', mine], () => apiFetch<Receivables>(`/api/ops/receivables${qs({ mine })}`))
export const useUnbilled = (mine = true) => useScopedQuery(['ops', 'unbilled', mine], () => apiFetch<Unbilled>(`/api/ops/unbilled${qs({ mine })}`))
export const useClientCard = (clientId: string) =>
  useScopedQuery(['ops', 'client-card', clientId], () => apiFetch<ClientCard>(`/api/ops/clients/${enc(clientId)}/card`), !!clientId)
export const useCodePreview = (clientId: string | undefined, practice: string, office?: string) =>
  useScopedQuery(['ops', 'code-preview', clientId, practice, office],
    () => apiFetch<{ code: string | null; format: string }>(`/api/ops/codes/preview${qs({ client_id: clientId, practice_area: practice, office })}`),
    !!practice.trim(), { fresh: true })
export const useClientMatch = (q: string) =>
  useScopedQuery(['ops', 'client-match', q], () => apiFetch<{ items: { client_id: string; name: string; status: string; score: number }[]; card: ClientCard | null }>(`/api/ops/clients/match${qs({ q })}`), q.trim().length >= 2, { fresh: true })

// ── writes ───────────────────────────────────────────────────────────────────

export const recordTime = (body: { matter_id?: string; pending_id?: string; minutes: number; narrative?: string; work_date?: string; billable?: boolean }) =>
  apiFetch<TimeEntry>('/api/ops/time', json('POST', body))
export const updateTime = (id: string, changes: Partial<TimeEntry>, row_version?: number) =>
  apiFetch<TimeEntry>(`/api/ops/time/${enc(id)}`, json('PATCH', { changes, row_version }))
export const deleteTime = (id: string) => apiFetch<void>(`/api/ops/time/${enc(id)}`, { method: 'DELETE' })
export const startTimer = (body: { matter_id?: string; pending_id?: string; narrative?: string }) => apiFetch<TimeEntry>('/api/ops/time/timer/start', json('POST', body))
export const stopTimer = () => apiFetch<{ entry: TimeEntry | null }>('/api/ops/time/timer/stop', json('POST', {}))
export const createPending = (body: { label: string; client_id?: string; client_name?: string }) => apiFetch<PendingMatter>('/api/ops/pending', json('POST', body))
export const convertPending = (pendingId: string, matterId: string) =>
  apiFetch<{ matter_code: string; hours_moved: number; entries_moved: number }>(`/api/ops/pending/${enc(pendingId)}/convert`, json('POST', { matter_id: matterId }))
export const quickOpen = (body: QuickOpenInput) => apiFetch<QuickOpenResult>('/api/ops/intake/quick-open', json('POST', body))
export const createDraft = (text: string, source = 'text') => apiFetch<{ draft_id: string }>('/api/ops/intake/drafts', json('POST', { text, source }))
export const openDraft = (id: string, overrides: Partial<QuickOpenInput> = {}) => apiFetch<QuickOpenResult>(`/api/ops/intake/drafts/${enc(id)}/open`, json('POST', overrides))
export const setBilling = (matterId: string, terms: Partial<BillingTerms>, row_version?: number) =>
  apiFetch<BillingTerms>(`/api/ops/matters/${enc(matterId)}/billing`, json('PUT', { terms, row_version }))
export const addMilestone = (matterId: string, label: string, amount_minor: number) =>
  apiFetch(`/api/ops/matters/${enc(matterId)}/milestones`, json('POST', { label, amount_minor }))
export const reachMilestone = (matterId: string, id: string, reached = true) =>
  apiFetch(`/api/ops/matters/${enc(matterId)}/milestones/${enc(id)}/reach`, json('POST', { reached }))
export const addDeadline = (matterId: string, body: { label: string; kind?: string; due_on?: string; from_date?: string; period_days?: number }) =>
  apiFetch<Deadline & { note?: string }>(`/api/ops/matters/${enc(matterId)}/deadlines`, json('POST', body))
export const deadlineDone = (id: string, done = true) => apiFetch(`/api/ops/deadlines/${enc(id)}/done`, json('POST', { done }))
export const draftInvoice = (matterId: string, body: { period_end?: string } = {}) =>
  apiFetch<Invoice>(`/api/ops/matters/${enc(matterId)}/invoices`, json('POST', body))
export const invoiceAction = (id: string, action: string, note = '', row_version?: number) =>
  apiFetch<Invoice>(`/api/ops/invoices/${enc(id)}/actions`, json('POST', { action, note, row_version }))
export const addInvoiceLine = (id: string, description: string, amount_minor: number, row_version: number) =>
  apiFetch<Invoice>(`/api/ops/invoices/${enc(id)}/lines`, json('POST', { description, amount_minor, row_version }))
export const updateInvoiceLine = (id: string, lineId: string, body: { description?: string; minutes?: number; amount_minor?: number; row_version: number }) =>
  apiFetch<Invoice>(`/api/ops/invoices/${enc(id)}/lines/${enc(lineId)}`, json('PATCH', body))
export const removeInvoiceLine = (id: string, lineId: string, rowVersion: number) => apiFetch<Invoice>(`/api/ops/invoices/${enc(id)}/lines/${enc(lineId)}${qs({ row_version: rowVersion })}`, { method: 'DELETE' })
export const updateInvoice = (id: string, changes: { discount_minor?: number; tax_bps?: number; notes?: string }, row_version?: number) =>
  apiFetch<Invoice>(`/api/ops/invoices/${enc(id)}`, json('PATCH', { changes, row_version }))
export const recordPayment = (id: string, body: { amount_minor?: number; method?: string; reference?: string; received_on?: string } = {}) =>
  apiFetch<Invoice>(`/api/ops/invoices/${enc(id)}/payments`, json('POST', body))
export type IntakeDraft = {
  draft_id: string
  raw_text: string
  status: string
  fields: {
    client_name?: string
    matter_title?: string
    practice_area?: string
    matter_type?: string
    opposing_parties?: string[]
    description?: string
    billing?: { arrangement?: string; amount?: number; currency?: string }
    office?: string
    forum?: string
    key_dates?: { label: string; date: string }[]
  }
  client_match: { client_id: string; name: string } | null
  lead: { member_id: string; name: string } | null
  team: { member_id: string; name: string; role: string }[]
}

export const useIntakeDraft = (id: string) =>
  useScopedQuery(['ops', 'intake', id], () => apiFetch<IntakeDraft>(`/api/ops/intake/drafts/${enc(id)}`), !!id, { fresh: true })

// ── generated UI, notifications, readiness, collections ──────────────────────

export type StreamEvent = { type: string; text?: string; name?: string; method?: string; message?: string }

/** Reads a server-sent OpenUI Lang stream, either a rendered card (GET) or the assistant's answer (POST). */
export async function streamOps(path: string, onEvent: (e: StreamEvent) => void, body?: unknown, signal?: AbortSignal) {
  const res = await fetch(path, {
    method: body === undefined ? 'GET' : 'POST', signal,
    headers: { ...authHeaders(), ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!res.ok || !res.body) throw new Error(res.status === 404 ? 'This is not switched on for your firm.' : `The request failed (${res.status}).`)
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const frames = buffer.split('\n\n')
    buffer = frames.pop() ?? ''
    for (const frame of frames) {
      const type = /^event: (.*)$/m.exec(frame)?.[1]
      const data = /^data: (.*)$/m.exec(frame)?.[1]
      if (type) onEvent({ ...(data ? JSON.parse(data) : {}), type })
    }
  }
}

export const useNotifications = () =>
  useScopedQuery(['ops', 'notifications'], () => apiFetch<{ items: Notification[] }>('/api/ops/notifications').then((r) => r.items), true, { fresh: true })
export const markRead = (ids?: string[]) => apiFetch('/api/ops/notifications/read', json('POST', { ids }))

export type Readiness = { status: string; ready: boolean; done: number; total: number; steps: { key: string; label: string; done: boolean; detail: string | null }[] }
export const useReadiness = (matterId: string) =>
  useScopedQuery(['ops', 'readiness', matterId], () => apiFetch<Readiness>(`/api/ops/matters/${enc(matterId)}/readiness`), !!matterId)
export type Health = { rag: 'green' | 'amber' | 'red'; reasons: string[] }
export const useHealth = (matterId: string) =>
  useScopedQuery(['ops', 'health', matterId], () => apiFetch<Health>(`/api/ops/matters/${enc(matterId)}/health`), !!matterId)

export type Kyc = { complete: boolean; missing: string[]; required: { kind: string; label: string; done: boolean }[]
  items: { item_id: string; kind: string; label: string; value: string; expires_on: string | null; verified_at: string | null }[] }
export const useKyc = (clientId: string) =>
  useScopedQuery(['ops', 'kyc', clientId], () => apiFetch<Kyc>(`/api/ops/clients/${enc(clientId)}/kyc`), !!clientId, { retry: false })
export const setKyc = (clientId: string, body: { kind: string; value: string; verified?: boolean; expires_on?: string }) =>
  apiFetch<Kyc>(`/api/ops/clients/${enc(clientId)}/kyc`, json('PUT', body))
export type PaymentBehaviour = { raised: number; paid: number; avg_days_to_pay: number | null; avg_delay_days: number | null
  outstanding_minor: number; overdue_minor: number; billed_this_year_minor: number; currency: string | null }
export const usePaymentBehaviour = (clientId: string) =>
  useScopedQuery(['ops', 'client-payments', clientId], () => apiFetch<PaymentBehaviour>(`/api/ops/clients/${enc(clientId)}/payments`), !!clientId, { retry: false })

export type ReminderDraft = { draft_id: string; invoice_id: string; to_email: string; subject: string; body: string; status: string; created_at: string }
export const useReminderDrafts = (enabled: boolean) =>
  useScopedQuery(['ops', 'reminder-drafts'], () => apiFetch<{ items: ReminderDraft[] }>('/api/ops/reminders/drafts').then((r) => r.items), enabled, { fresh: true, retry: false })
export const decideReminder = (id: string, decision: 'approve' | 'discard', subject?: string, body?: string, to_email?: string) =>
  apiFetch(`/api/ops/reminders/drafts/${enc(id)}`, json('POST', { decision, subject, body, to_email }))

export type DraftRow = { draft_id: string; source: string; extracted: Record<string, unknown>; created_at: string }
export const useDrafts = () => useScopedQuery(['ops', 'drafts'], () => apiFetch<{ items: DraftRow[] }>('/api/ops/intake/drafts').then((r) => r.items))
export const discardDraft = (id: string) => apiFetch<void>(`/api/ops/intake/drafts/${enc(id)}`, { method: 'DELETE' })
