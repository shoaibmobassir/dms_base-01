import { useQuery } from '@tanstack/react-query'
import { useApp } from '@/context/AppContext'
import { apiFetch, qs } from './client'
import type { PlaybookAsk, PlaybookSummary } from './playbooks'

// Mirrors app/playbooks/library.py and assist.py (plan 43): prompts, skills and workflows in one Library.

const enc = encodeURIComponent
const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) })

export type LibraryTab = 'all' | 'prompts' | 'skills' | 'workflows' | 'mine' | 'shared' | 'firm'
export type LibrarySort = 'recommended' | 'recent' | 'popular' | 'name'
export type StepKind = 'search' | 'analyze' | 'skill' | 'draft' | 'review' | 'output'
export type WorkflowStepDef = {
  id?: string; type: StepKind; title: string; instruction?: string; playbook_id?: string; document_input?: string
}
export type ResourceKind = 'instructions' | 'columns' | 'prompt' | 'workflow'
export type LibraryItem = Omit<PlaybookSummary, 'kind'> & {
  kind: ResourceKind
  owner_name: string | null; use_count: number; my_last_used: string | null; shared_with_me: boolean; pinned: boolean
  builtin_workflow: boolean; steps: WorkflowStepDef[]; when_to_use: string | null
}
export type LibraryFacets = {
  practice_areas: string[]; jurisdictions: string[]; creators: { member_id: string; name: string }[]
}

export const KIND_LABEL: Record<ResourceKind, string> = {
  prompt: 'Prompt', instructions: 'Skill', columns: 'Review table', workflow: 'Workflow',
}
export const KIND_ICON: Record<ResourceKind, string> = {
  prompt: 'chat', instructions: 'school', columns: 'table_chart', workflow: 'account_tree',
}
export const STEP_LABEL: Record<StepKind, { label: string; icon: string; hint: string }> = {
  search: { label: 'Search', icon: 'search', hint: 'Read the firm records you may see, or one document' },
  analyze: { label: 'Analyze', icon: 'insights', hint: 'Extract and interpret what the documents say' },
  skill: { label: 'Apply a skill', icon: 'school', hint: 'Follow a saved skill' },
  draft: { label: 'Draft', icon: 'edit_note', hint: 'Write structured content' },
  review: { label: 'Lawyer review', icon: 'fact_check', hint: 'Stop until a lawyer approves' },
  output: { label: 'Output', icon: 'description', hint: 'Produce the final result' },
}

export const useLibrary = (p: {
  tab: LibraryTab; q?: string; practice_area?: string; jurisdiction?: string; creator?: string; sort?: LibrarySort
}) => {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'playbooks', 'library', p],
    queryFn: () => apiFetch<{ items: LibraryItem[]; facets: LibraryFacets }>(`/api/playbooks/library${qs({
      tab: p.tab, q: p.q || undefined, practice_area: p.practice_area || undefined,
      jurisdiction: p.jurisdiction || undefined, creator: p.creator || undefined, sort: p.sort,
    })}`),
    enabled: identityKey !== null,
  })
}

/** A proposal from the AI helper: never saved until the person saves it. */
export type Proposal = {
  kind: 'prompt' | 'instructions' | 'workflow'
  title: string | null; summary: string | null; practice_area: string | null; jurisdiction: string | null
  when_to_use: string | null; body_md: string | null; asks: PlaybookAsk[]; steps?: WorkflowStepDef[]
  warnings: string[]; changes?: string[]
  rules?: { rule: string; supported: boolean; evidence: { document: string; quote: string; verified: boolean }[] }[]
  sources?: { document_id: string; title: string }[]
}
export const draftResource = (body: {
  kind: Proposal['kind']; description?: string; document_ids?: string[]; session_id?: string
}) => apiFetch<Proposal>('/api/playbooks/assist/draft', json('POST', body))
export const improveResource = (body: {
  kind: Proposal['kind']; title?: string; summary?: string | null; when_to_use?: string | null; body_md?: string
  asks?: PlaybookAsk[]; steps?: WorkflowStepDef[]
}) => apiFetch<Proposal>('/api/playbooks/assist/improve', json('POST', body))

export type TryResult = {
  request: string; intent: string; text: string; problems_found: string[]; problems_left: string[]
  repaired: boolean; sources: { document_id: string; title: string }[]; missing_values: string[]
}
export const tryResource = (body: {
  kind: 'prompt' | 'instructions'; body_md: string; request?: string; values?: Record<string, string | string[]>
  document_ids?: string[]
}) => apiFetch<TryResult>('/api/playbooks/assist/try', json('POST', body))

export const recordUse = (id: string, surface: 'assistant' | 'library' | 'slash' | 'workflow' | 'suggestion') =>
  apiFetch(`/api/playbooks/${enc(id)}/use`, json('POST', { surface })).catch(() => undefined)
export const compareVersions = (id: string, a: number, b: number) =>
  apiFetch<{ from_version: number; to_version: number; instructions: string[]; changed: Record<string, { before: unknown; after: unknown }> }>(
    `/api/playbooks/${enc(id)}/compare${qs({ a, b })}`)
export const restoreVersion = (id: string, version: number) =>
  apiFetch(`/api/playbooks/${enc(id)}/versions/${version}/restore`, json('POST'))

/** The prompt as sent: each {{field}} replaced with the lawyer's value; a missing one stays visible. */
export function fillPrompt(template: string, values: Record<string, string>): string {
  return template.replace(/\{\{\s*([a-z][a-z0-9_]{0,39})\s*\}\}/g, (_, k: string) =>
    (values[k] ?? '').trim() || `[${k.replace(/_/g, ' ')}]`)
}

// ── workflow runs ──
export type WorkflowRun = {
  run_id: string; workflow_id: string; title: string; status: 'running' | 'completed' | 'error' | 'waiting'
  inputs: Record<string, string>; final_output: string; error_code: string | null
  step_outputs: Record<string, {
    order: number; title?: string; status?: string; answer?: string; output?: string; hit_count?: number
    document_ids?: string[]; approved_by?: string; note?: string; elapsed_ms?: number
  }>
  created_at: string; updated_at: string
}
export const runWorkflow = (workflow_id: string, inputs: Record<string, string>) =>
  apiFetch<WorkflowRun>('/api/workflows/run', json('POST', { workflow_id, inputs }))
export const continueWorkflow = (run_id: string, decision: 'approve' | 'retry', note = '') =>
  apiFetch<WorkflowRun>(`/api/workflows/runs/${enc(run_id)}/continue`, json('POST', { decision, note }))
export const getWorkflowRun = (run_id: string) => apiFetch<WorkflowRun>(`/api/workflows/runs/${enc(run_id)}`)
