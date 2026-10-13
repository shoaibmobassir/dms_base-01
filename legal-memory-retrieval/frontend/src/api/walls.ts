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

// Mirrors app/access/opposing.py (plan 23): a standing wall between two sides.
export type WallScope = { scope: 'client' | 'matter'; id: string }
export type WallSide = {
  label: string; matters: number
  scopes: { side: 'a' | 'b'; scope: 'client' | 'matter'; scope_id: string; label: string | null; number: string | null }[]
  people: { member_id: string; name: string; active: boolean; placed: boolean; placed_reason: string | null }[]
}
export type OpposingWall = {
  wall_id: string; name: string; reason: string; status: 'active' | 'ending' | 'ended'; screens: number
  created_at: string; created_by_name: string | null
  end_requested_by_name: string | null; end_reason: string | null; ended_at: string | null
  /** This person may be the second person who ends it (never the one who asked). */
  can_approve_end: boolean
  sides: { a: WallSide; b: WallSide }
}
export type WallPreview = {
  sides: { a: WallSide; b: WallSide }
  /** People found on both sides, with the matters that put them there. */
  on_both: { member_id: string; name: string; a: { matter_id: string; title: string }[]; b: { matter_id: string; title: string }[] }[]
}
export type WallBody = { name: string; reason: string; label_a: string; label_b: string; side_a: WallScope[]; side_b: WallScope[]; keep: Record<string, 'a' | 'b'> }

export const useOpposingWalls = (includeEnded = false) =>
  useWalled(`opposing:${includeEnded}`, () => apiFetch<{ items: OpposingWall[] }>(`/api/access/opposing-walls${includeEnded ? '?include_ended=true' : ''}`).then((r) => r.items))
export const previewOpposingWall = (body: WallBody) => apiFetch<WallPreview>('/api/access/opposing-walls/preview', json('POST', body))
export const createOpposingWall = (body: WallBody) => apiFetch<OpposingWall>('/api/access/opposing-walls', json('POST', body))
export const extendOpposingWall = (wallId: string, body: WallScope & { side: 'a' | 'b' }) =>
  apiFetch<OpposingWall>(`/api/access/opposing-walls/${enc(wallId)}/sides`, json('POST', body))
export const placeOnOpposingWall = (wallId: string, body: { member_id: string; side: 'a' | 'b'; reason: string }) =>
  apiFetch<OpposingWall>(`/api/access/opposing-walls/${enc(wallId)}/people`, json('POST', body))
/** Ends the wall, or (two-person rule) asks for it to end: `ended` says which. */
export const endOpposingWall = (wallId: string, body: { reason?: string; approve?: boolean }) =>
  apiFetch<{ ended: boolean; wall: OpposingWall }>(`/api/access/opposing-walls/${enc(wallId)}/end`, json('POST', body))
