import { useQuery } from '@tanstack/react-query'
import { ApiError, apiFetch, authHeaders } from './client'
import { useApp } from '@/context/AppContext'
import { useSurfaceReady } from './surface'

/** The agent protocol, people's side (plan 34): the register of agents, and agents' proposals waiting for a decision. */

export type Person = { member_id: string; name: string }

export type Grounding = {
  item_id: string
  title: string
  matter_id: string | null
  version_id: string | null
  version_number: number | null
  chunk_id: string | null
  page: number | null
  quote: string | null
  quote_found: boolean | null
  supports: string | null
  authority: string | null
  current_version_number: number | null
  stale: boolean
  other_matter: boolean
  other_client: boolean
  origin?: 'firm' | 'received' | 'public'
}

export type Warning = { code: string; text: string; item_id?: string; existing?: { kind: string; id: string }[] }

export type Proposal = {
  proposal_id: string
  kind: 'matter.note' | 'matter.deadline' | 'matter.timeline_event' | 'document.draft' | string
  status: 'pending' | 'applying' | 'applied' | 'failed' | 'rejected' | 'changes_requested' | 'withdrawn' | 'expired'
  matter: { matter_id: string; number: string | null; title: string | null; status: string | null }
  summary: string
  rationale: string
  payload: Record<string, unknown>
  warnings: Warning[]
  run_id: string | null
  revises: string | null
  reviewer: Person | null
  created_at: string
  expires_at: string
  decision: null | { by: Person | null; at: string; reason_code: string | null; note: string | null; applied_payload: Record<string, unknown> | null; edited_fields: string[] }
  result: Record<string, unknown> | null
  error: null | { code: string; message: string }
  row_version: number
  grounding: Grounding[]
  grounding_complete: boolean
  agent: { agent_id: string; name: string | null; status: string | null }
  on_behalf_of: Person | null
  risk: 'low' | 'high' | null
  lawyer_approves: boolean
  assigned_to_me: boolean
  may_decide: boolean
  approvals_needed: number
  approvals: { by: Person | null; at: string; note: string | null }[]
  approval_rule: string
  escalated_at: string | null
  standing_in_for: Person | null
}

export type Agent = {
  agent_id: string
  name: string
  description: string
  owner_member_id: string | null
  status: 'active' | 'suspended' | 'retired'
  status_reason: string | null
  allowed_actions: string[]
  matter_ids?: string[] | null
  created_at: string
  row_version: number
  connected: boolean
  daily_calls?: number
  daily_proposals?: number
  daily_proposals_per_person?: number
}

export const KIND_LABEL: Record<string, string> = {
  'matter.note': 'Note on the matter',
  'matter.deadline': 'Deadline in the diary',
  'matter.timeline_event': 'Entry in the chronology',
  'document.draft': 'New draft document',
}

export const REASONS: { value: string; label: string }[] = [
  { value: 'wrong_facts', label: 'The facts are wrong' },
  { value: 'wrong_source', label: 'It relies on the wrong or an old source' },
  { value: 'out_of_scope', label: 'Not for this matter' },
  { value: 'duplicate', label: 'Already done' },
  { value: 'style', label: 'Wording or style' },
  { value: 'not_needed', label: 'Not needed' },
  { value: 'other', label: 'Something else (say what)' },
]

const enc = encodeURIComponent
const post = (body: unknown) => ({ method: 'POST', body: JSON.stringify(body) })

export function useApprovals(status: string, mine: boolean) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'approvals', status, mine],
    queryFn: () => apiFetch<{ proposals: Proposal[]; waiting_for_me: number }>(`/api/approvals?status=${enc(status)}${mine ? '&mine=true' : ''}`),
    enabled: Boolean(identityKey),
  })
}

export function useApprovalsCount(enabled: boolean) {
  const { identityKey } = useApp()
  // Wait for the server's switches: the placeholder surface has agents on, and a server without them answers 503.
  const ready = useSurfaceReady()
  return useQuery({
    queryKey: [identityKey, 'approvals-count'],
    queryFn: () => apiFetch<{ waiting_for_me: number }>('/api/approvals/count').then((r) => r.waiting_for_me),
    enabled: Boolean(identityKey) && enabled && ready,
    // A deployment without agent routes answers 503: ask once, then stop (no retries, no polling).
    retry: false,
    refetchInterval: (q) => (q.state.status === 'error' ? false : 60_000),
  })
}

export const getProposal = (id: string) => apiFetch<Proposal>(`/api/approvals/${enc(id)}`)
export const approveProposal = (p: Proposal, changes: Record<string, unknown> | null, sourcesOpened: string[], note: string) =>
  apiFetch<Proposal>(`/api/approvals/${enc(p.proposal_id)}/approve`,
    post({ row_version: p.row_version, attest: true, changes: changes ?? undefined, sources_opened: sourcesOpened, note: note || undefined }))
export const rejectProposal = (p: Proposal, reason_code: string, note: string) =>
  apiFetch<Proposal>(`/api/approvals/${enc(p.proposal_id)}/reject`, post({ row_version: p.row_version, reason_code, note: note || undefined }))
export const sendBackProposal = (p: Proposal, reason_code: string, note: string) =>
  apiFetch<Proposal>(`/api/approvals/${enc(p.proposal_id)}/send-back`, post({ row_version: p.row_version, reason_code, note }))
export const bulkApprove = (items: Proposal[]) =>
  apiFetch<{ results: { proposal_id: string; status: string; error: { message: string } | null }[] }>(
    '/api/approvals/bulk-approve', post({ attest: true, items: items.map((p) => ({ proposal_id: p.proposal_id, row_version: p.row_version })) }))

export function useAgents() {
  const { identityKey } = useApp()
  return useQuery({ queryKey: [identityKey, 'agents'], queryFn: () => apiFetch<{ agents: Agent[] }>('/api/agents').then((r) => r.agents), enabled: Boolean(identityKey) })
}

export const registerAgent = (body: { name: string; description: string; allowed_actions: string[] }) => apiFetch<Agent>('/api/agents', post(body))
export const updateAgent = (a: Agent, changes: Record<string, unknown>) =>
  apiFetch<Agent>(`/api/agents/${enc(a.agent_id)}`, { method: 'PATCH', body: JSON.stringify({ ...changes, row_version: a.row_version }) })
export const connectAgent = (a: Agent) =>
  apiFetch<{ key_id: string; secret: string; agent_name: string; expires_at: string | null }>(`/api/agents/${enc(a.agent_id)}/connect`, post({}))

export type MatterAgentPolicy = { matter_id: string; agents_allowed: boolean; may_change: boolean; pending_proposals: number }

export function useMatterAgentPolicy(matterId: string, enabled: boolean) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'matter-agents', matterId],
    queryFn: () => apiFetch<MatterAgentPolicy>(`/api/agents/matters/${enc(matterId)}`),
    enabled: Boolean(identityKey) && enabled,
  })
}

export const setMatterAgentPolicy = (matterId: string, allowed: boolean, reason?: string) =>
  apiFetch<MatterAgentPolicy>(`/api/agents/matters/${enc(matterId)}`, { method: 'PUT', body: JSON.stringify({ allowed, reason }) })

export type StandIn = {
  stand_in: { delegate_member_id: string; name: string; ends_at: string; reason: string } | null
  standing_in_for: { member_id: string; name: string; ends_at: string }[]
}

export function useStandIn() {
  const { identityKey } = useApp()
  return useQuery({ queryKey: [identityKey, 'approvals-stand-in'], queryFn: () => apiFetch<StandIn>('/api/approvals/stand-in'), enabled: Boolean(identityKey) })
}

export const setStandIn = (memberId: string, until: string, reason: string) =>
  apiFetch<StandIn>('/api/approvals/stand-in', { method: 'PUT', body: JSON.stringify({ member_id: memberId, until, reason }) })
export const clearStandIn = () => apiFetch<StandIn>('/api/approvals/stand-in', { method: 'DELETE' })

// ── OAuth clients for an agent, and each person's grant (plan 35 C5) ─────────

export type OAuthClient = {
  client_id: string
  agent_id: string
  agent_name: string
  label: string
  created_at: string
  revoked_at: string | null
  idp_client_ids?: string[]
  grants?: number
  public?: boolean
  redirect_uris?: string[]
  granted_by_me?: boolean
  client_secret?: string
}

export function useOAuthClients(agentId: string, enabled = true) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'agents', 'oauth', agentId],
    queryFn: () => apiFetch<{ clients: OAuthClient[] }>(`/api/agents/${enc(agentId)}/oauth-clients`).then((r) => r.clients),
    enabled: Boolean(identityKey) && enabled,
  })
}
export const createOAuthClient = (agentId: string, label: string, opts: { public?: boolean; redirect_uris?: string[] } = {}) =>
  apiFetch<OAuthClient>(`/api/agents/${enc(agentId)}/oauth-clients`, post({ label, ...opts }))
export const setRedirects = (clientId: string, uris: string[]) =>
  apiFetch<OAuthClient>(`/api/agents/oauth-clients/${enc(clientId)}/redirects`, { method: 'PUT', body: JSON.stringify({ redirect_uris: uris }) })
export const setIdpApps = (clientId: string, ids: string[]) =>
  apiFetch<OAuthClient>(`/api/agents/oauth-clients/${enc(clientId)}/idp-apps`, { method: 'PUT', body: JSON.stringify({ idp_client_ids: ids }) })
export const revokeOAuthClient = (clientId: string) => apiFetch<OAuthClient>(`/api/agents/oauth-clients/${enc(clientId)}/revoke`, post({}))
export const grantOAuthClient = (clientId: string) => apiFetch<OAuthClient>(`/api/agents/oauth-clients/${enc(clientId)}/grant`, { method: 'PUT' })
export const withdrawOAuthGrant = (clientId: string) => apiFetch<OAuthClient>(`/api/agents/oauth-clients/${enc(clientId)}/grant`, { method: 'DELETE' })

// ── the supervision record (plan 35 C2) ──────────────────────────────────────

/** Open the printable supervision record in a new tab. Fetched with the app's own sign-in headers, then shown from a blob. */
export async function openSupervisionRecord(proposalId: string) {
  const win = window.open('', '_blank')
  const res = await fetch(`/api/approvals/${enc(proposalId)}/provenance?format=html`, { headers: authHeaders(), credentials: 'same-origin' })
  if (!res.ok) {
    win?.close()
    throw new ApiError(res.status, await res.text())
  }
  const url = URL.createObjectURL(new Blob([await res.text()], { type: 'text/html' }))
  if (win) win.location.href = url
  else window.location.href = url
}

/** Download the W3C PROV-JSON record. */
export async function downloadProvenance(proposalId: string) {
  const body = await apiFetch<unknown>(`/api/approvals/${enc(proposalId)}/provenance`)
  const url = URL.createObjectURL(new Blob([JSON.stringify(body, null, 2)], { type: 'application/json' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `${proposalId}-provenance.json`
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// ── a person's live desktop sign-ins (plan 36) ───────────────────────────────

export type SignIn = { family_id: string; created_at: string; expires_at: string; label: string; client_id: string; agent_name: string; last_used_at: string | null }
export function useMySignIns(enabled = true) {
  const { identityKey } = useApp()
  return useQuery({ queryKey: [identityKey, 'agents', 'sign-ins'], queryFn: () => apiFetch<{ sign_ins: SignIn[] }>('/api/agents/sign-ins').then((r) => r.sign_ins),
    enabled: Boolean(identityKey) && enabled })
}
export const endSignIn = (familyId: string) => apiFetch(`/api/agents/sign-ins/${enc(familyId)}`, { method: 'DELETE' })
