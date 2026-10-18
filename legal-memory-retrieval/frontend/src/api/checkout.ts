import { useQuery } from '@tanstack/react-query'
import { ApiError, apiFetch, authHeaders } from './client'
import { useApp } from '@/context/AppContext'

// Mirrors app/documents/checkout.py (plan 21, S9): a person's claim on a document while they work on it
// outside the system, and the marks a version can carry.

export type Checkout = { member_id: string; name: string; note: string; checked_out_at: string; due_at: string; overdue: boolean }
export type CheckoutStatus = {
  checkout: Checkout | null
  mine: boolean
  can_check_out: boolean
  can_release: boolean
  can_edit: boolean
  /** can_edit, and nobody else has it checked out. */
  can_edit_now?: boolean
  can_manage: boolean
  /** Readable only through Risk & compliance's oversight of private files; every opening is recorded. */
  oversight?: boolean
  /** The firm's rule: a new version must say what changed. */
  note_required: boolean
}
export type CheckedOutRow = Checkout & {
  document_id: string; title: string; doc_number: number | null; matter_id: string | null; matter_number: string | null; matter_title: string | null
}

const base = (id: string) => `/api/editor/documents/${encodeURIComponent(id)}`
const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) })

export const checkoutKey = (identityKey: string | null, id: string) => [identityKey, 'doc-checkout', id]

export function useCheckout(documentId: string) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: checkoutKey(identityKey, documentId),
    queryFn: () => apiFetch<CheckoutStatus>(`${base(documentId)}/checkout`),
    enabled: Boolean(identityKey),
    refetchOnWindowFocus: 'always',
  })
}

export const checkOut = (id: string, note: string) => apiFetch<CheckoutStatus>(`${base(id)}/checkout`, json('POST', { note }))
export const cancelCheckout = (id: string) => apiFetch<CheckoutStatus>(`${base(id)}/checkout`, json('DELETE'))
export const releaseCheckout = (id: string, reason: string) => apiFetch<CheckoutStatus>(`${base(id)}/checkout/release`, json('POST', { reason }))

/** Hand a checked-out document back (or, when it is not checked out, simply add the next version). */
export async function sendVersion(id: string, file: File, opts: { note: string; keep?: boolean; checkedOut: boolean }) {
  const form = new FormData()
  form.append('file', file)
  if (opts.note) form.append('note', opts.note)
  if (opts.checkedOut && opts.keep) form.append('keep_checked_out', 'true')
  const res = await fetch(`${base(id)}/${opts.checkedOut ? 'checkin' : 'versions'}`, { method: 'POST', body: form, headers: authHeaders(), credentials: 'same-origin' })
  if (!res.ok) throw new ApiError(res.status, await res.text())
  return (await res.json()) as { version_id: string; version_number: number }
}

export const listCheckedOut = (scope: 'mine' | 'all', overdue = false) =>
  apiFetch<{ items: CheckedOutRow[] }>(`/api/editor/checked-out?scope=${scope}${overdue ? '&overdue=true' : ''}`).then((r) => r.items)

export const setOfficial = (id: string, versionId: string | null) =>
  versionId
    ? apiFetch(`${base(id)}/versions/${encodeURIComponent(versionId)}/official`, json('PUT'))
    : apiFetch(`${base(id)}/official`, json('DELETE'))
export const lockVersion = (id: string, versionId: string, reason: string) =>
  apiFetch(`${base(id)}/versions/${encodeURIComponent(versionId)}/lock`, json('POST', { reason }))
export const unlockVersion = (id: string, versionId: string, reason: string) =>
  apiFetch(`${base(id)}/versions/${encodeURIComponent(versionId)}/unlock`, json('POST', { reason }))
