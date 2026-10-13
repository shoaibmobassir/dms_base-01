import { useQuery } from '@tanstack/react-query'
import { apiFetch, authHeaders } from './client'
import { useApp } from '@/context/AppContext'

// Mirrors app/access/walls.py (plan 21, S11c): client walls, lifting a screen with two people, the access report.

export type ClientScreen = { client_id: string; client_name: string; client_number: string | null; member_id: string; name: string; reason: string; created_at: string }
export type ScreenRemoval = {
  request_id: string; scope: 'matter' | 'client'; scope_id: string; scope_label: string | null; member_id: string; name: string
  reason: string; status: 'pending' | 'approved' | 'refused'; requested_by: string; requested_by_name: string | null; requested_at: string
  /** This person may be the second person (never the one who asked). */
  can_decide: boolean
}
export type AccessReport = {
  matter_id: string; from: string | null; to: string | null
  people: { member_id: string | null; name: string | null; role: string | null; actions: number; views: number; downloads: number; changes: number; denied: number; documents: number; first_at: string; last_at: string }[]
  denied: { occurred_at: string; member_id: string | null; name: string | null; action: string; object_type: string | null; object_id: string | null; reason: string | null }[]
}
/** What lifting a screen came to: done, or waiting for a second person. */
export type LiftResult = { lifted: boolean }

const enc = encodeURIComponent
const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) })

function useWalled<T>(key: string, fn: () => Promise<T>) {
  const { identityKey } = useApp()
  return useQuery({ queryKey: [identityKey, 'walls', key], queryFn: fn, enabled: Boolean(identityKey) })
}

export const useClientScreens = () => useWalled('client-screens', () => apiFetch<{ items: ClientScreen[] }>('/api/access/client-screens').then((r) => r.items))
export const useScreenRemovals = () => useWalled('removals', () => apiFetch<{ items: ScreenRemoval[] }>('/api/access/screen-removals').then((r) => r.items))

export const addClientScreen = (clientId: string, memberId: string, reason: string) =>
  apiFetch(`/api/access/clients/${enc(clientId)}/screens`, json('POST', { member_id: memberId, reason }))

/** DELETE answers 204 (lifted) or 202 (a second person must approve). */
async function lift(url: string, reason: string): Promise<LiftResult> {
  const res = await fetch(`${url}${reason ? `?reason=${enc(reason)}` : ''}`, { method: 'DELETE', headers: authHeaders(), credentials: 'same-origin' })
  if (res.status === 204) return { lifted: true }
  if (res.status === 202) return { lifted: false }
  const body = await res.text()
  let message = body
  try {
    const parsed = JSON.parse(body) as { detail?: string | { message?: string } }
    message = typeof parsed.detail === 'string' ? parsed.detail : parsed.detail?.message ?? body
  } catch { /* not JSON: show it as it came */ }
  throw new Error(message || `The screen was not lifted (HTTP ${res.status})`)
}
export const liftMatterScreen = (matterId: string, memberId: string, reason = '') => lift(`/api/access/matters/${enc(matterId)}/screens/${enc(memberId)}`, reason)
export const liftClientScreen = (clientId: string, memberId: string, reason = '') => lift(`/api/access/clients/${enc(clientId)}/screens/${enc(memberId)}`, reason)

export const decideRemoval = (requestId: string, approve: boolean) =>
  apiFetch(`/api/access/screen-removals/${enc(requestId)}/decision`, json('POST', { approve }))

export const reportUrl = (matterId: string, from: string, to: string, format: 'json' | 'csv' = 'json') =>
  `/api/access/matters/${enc(matterId)}/report?format=${format}${from ? `&from=${from}` : ''}${to ? `&to=${to}` : ''}`
export const getReport = (matterId: string, from: string, to: string) => apiFetch<AccessReport>(reportUrl(matterId, from, to))
