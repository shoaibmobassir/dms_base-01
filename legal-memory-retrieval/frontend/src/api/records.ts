import { useQuery } from '@tanstack/react-query'
import { ApiError, apiFetch, authHeaders } from './client'
import { useApp } from '@/context/AppContext'

// Mirrors app/records.py (plan 21, S14): retention, legal holds, declared records, disposal, client-file export.

export type Schedule = {
  schedule_id: string; name: string; description: string; years: number; starts_from: 'closed' | 'opened'; action: 'review' | 'destroy'
  matter_types: string[]; is_default: boolean; active: boolean; matters: number
}
export type Hold = {
  hold_id: string; name: string; reason: string; created_at: string; created_by_name: string | null; released_at: string | null
  matters: number; items?: { matter_id: string; matter_number: string | null; title: string; client_name: string | null; status: string | null }[]
}
export type DueMatter = {
  matter_id: string; matter_number: string | null; title: string; client_name: string | null; closed_date: string | null; retention_due: string
  schedule_name: string | null; action: string | null; documents: number; pending_disposition_id: string | null
}
export type Disposition = {
  disposition_id: string; matter_id: string; matter_number: string | null; matter_title: string; action: 'destroy' | 'keep'; status: string
  proposed_by_name: string | null; proposed_at: string; note: string; can_decide: boolean
  certificate: { documents: number; versions: number; sha256: string; destroyed_on: string } | null
}
export type MatterRecord = {
  status: string | null; retention_due: string | null; retention_fixed: boolean; disposition_status: 'none' | 'proposed' | 'destroyed'
  schedule_name: string | null; years: number | null; action: string | null; on_hold: boolean; holds: { hold_id: string; name: string }[]
  pending_disposition: { disposition_id: string; action: string; proposed_by_name: string | null } | null; is_due: boolean; can_manage: boolean
}
export type DocumentRecord = {
  is_record: boolean; record_at: string | null; record_by_name: string | null; record_reason: string | null
  on_hold: boolean; holds: string[]; can_declare: boolean; can_undeclare: boolean
}

const R = '/api/records'
const enc = encodeURIComponent
const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) })

function useRecords<T>(key: string, fn: () => Promise<T>, enabled = true) {
  const { identityKey } = useApp()
  return useQuery({ queryKey: [identityKey, 'records', key], queryFn: fn, enabled: Boolean(identityKey) && enabled })
}

export const useSchedules = () => useRecords('schedules', () => apiFetch<{ items: Schedule[] }>(`${R}/schedules`).then((r) => r.items))
export const useHolds = () => useRecords('holds', () => apiFetch<{ items: Hold[] }>(`${R}/holds`).then((r) => r.items))
export const useDue = () => useRecords('due', () => apiFetch<{ items: DueMatter[] }>(`${R}/due`).then((r) => r.items))
export const useDispositions = () => useRecords('dispositions', () => apiFetch<{ items: Disposition[] }>(`${R}/dispositions`).then((r) => r.items))

export const saveSchedule = (body: Partial<Schedule>, id?: string) =>
  apiFetch<Schedule>(id ? `${R}/schedules/${enc(id)}` : `${R}/schedules`, json(id ? 'PATCH' : 'POST', body))
export const deleteSchedule = (id: string) => apiFetch<void>(`${R}/schedules/${enc(id)}`, json('DELETE'))
export const createHold = (name: string, reason: string, matterIds: string[]) => apiFetch<Hold>(`${R}/holds`, json('POST', { name, reason, matter_ids: matterIds }))
export const addToHold = (id: string, matterIds: string[]) => apiFetch<Hold>(`${R}/holds/${enc(id)}/matters`, json('POST', { matter_ids: matterIds }))
export const releaseHold = (id: string, reason: string) => apiFetch<Hold>(`${R}/holds/${enc(id)}/release`, json('POST', { reason }))
export const propose = (matterId: string, action: 'destroy' | 'keep', note = '') =>
  apiFetch<Disposition>(`${R}/matters/${enc(matterId)}/disposition`, json('POST', { action, note }))
export const decide = (id: string, approve: boolean, note = '') =>
  apiFetch<Disposition>(`${R}/dispositions/${enc(id)}/decision`, json('POST', { approve, note }))
export const declareRecord = (documentId: string, reason: string) => apiFetch<DocumentRecord>(`${R}/documents/${enc(documentId)}/declare`, json('POST', { reason }))
export const undeclareRecord = (documentId: string, reason: string) => apiFetch<DocumentRecord>(`${R}/documents/${enc(documentId)}/undeclare`, json('POST', { reason }))

/** The matter's whole file as one zip; the browser saves it. ``allVersions`` adds every earlier version, a signed
 * MANIFEST.json of their hashes and the audit trail of the matter's documents (for hand-over and disputes, plan 38). */
export async function exportMatter(matterId: string, allVersions = false): Promise<void> {
  const res = await fetch(`${R}/matters/${enc(matterId)}/export.zip${allVersions ? '?all_versions=true' : ''}`, { headers: authHeaders(), credentials: 'same-origin' })
  if (!res.ok) throw new ApiError(res.status, await res.text())
  const name = /filename\*=UTF-8''([^;]+)/.exec(res.headers.get('content-disposition') ?? '')?.[1]
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = name ? decodeURIComponent(name) : `client-file-${matterId}.zip`
  a.click()
  URL.revokeObjectURL(url)
}
