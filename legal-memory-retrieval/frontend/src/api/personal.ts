import { useQuery, useQueryClient } from '@tanstack/react-query'
import { apiFetch } from './client'
import { useApp } from '@/context/AppContext'

// Mirrors app/personal.py (plan 21, S10): a person's own lists, and links between related documents.

export type PersonalDoc = {
  document_id: string; doc_number: number | null; title: string; document_type: string | null; status: string | null
  doc_date: string | null; matter_id: string | null; matter_number: string | null; matter_title: string | null
  last_at?: string; is_favourite?: boolean
}
export type RecentMatter = { matter_id: string; matter_number: string | null; matter_code: string | null; title: string; client_name: string | null; status: string | null; last_at: string }
export type SavedSearch = {
  search_id: string; name: string; kind: 'documents' | 'matters' | 'search'; params: Record<string, string>; shared: boolean
  mine: boolean; owner_name: string
}
export type RelatedDoc = PersonalDoc & { relation: string; relation_label: string; note: string }

const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) })
const enc = encodeURIComponent

export function useRecentDocuments(limit = 6) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'me-recent-documents', limit],
    queryFn: () => apiFetch<{ items: PersonalDoc[] }>(`/api/me/recents?type=document&limit=${limit}`).then((r) => r.items),
    enabled: Boolean(identityKey),
  })
}

export function useRecentMatters(limit = 6) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'me-recent-matters', limit],
    queryFn: () => apiFetch<{ items: RecentMatter[] }>(`/api/me/recents?type=matter&limit=${limit}`).then((r) => r.items),
    enabled: Boolean(identityKey),
  })
}

export const setFavourite = (documentId: string, on: boolean) =>
  apiFetch<{ is_favourite: boolean }>(`/api/me/favourites/document/${enc(documentId)}`, json(on ? 'PUT' : 'DELETE'))

export function useSavedSearches(kind: SavedSearch['kind']) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'me-saved-searches', kind],
    queryFn: () => apiFetch<{ items: SavedSearch[] }>(`/api/me/saved-searches?kind=${kind}`).then((r) => r.items),
    enabled: Boolean(identityKey),
  })
}
export const saveSearch = (name: string, kind: SavedSearch['kind'], params: Record<string, string>, shared = false) =>
  apiFetch<SavedSearch>('/api/me/saved-searches', json('POST', { name, kind, params, shared }))
export const deleteSearch = (id: string) => apiFetch<void>(`/api/me/saved-searches/${enc(id)}`, json('DELETE'))

export function useRelated(documentId: string) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'doc-related', documentId],
    queryFn: () => apiFetch<{ items: RelatedDoc[]; relations: { value: string; label: string }[] }>(`/api/documents/${enc(documentId)}/related`),
    enabled: Boolean(identityKey),
  })
}
export const relate = (documentId: string, other: string, relation: string) =>
  apiFetch<{ items: RelatedDoc[] }>(`/api/documents/${enc(documentId)}/related`, json('POST', { document_id: other, relation }))
export const unrelate = (documentId: string, other: string) =>
  apiFetch<{ items: RelatedDoc[] }>(`/api/documents/${enc(documentId)}/related/${enc(other)}`, json('DELETE'))

/** After a personal list changes, refresh the lists and pages that show it. */
export function useRefreshPersonal() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({
    predicate: (q) => q.queryKey.some((k) => typeof k === 'string' && (k.startsWith('me-') || k === 'documents' || k === 'document' || k === 'doc-related')),
  })
}
