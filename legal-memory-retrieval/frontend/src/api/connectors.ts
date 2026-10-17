import { apiFetch } from './client'
import { useScopedQuery } from './resources'

// Mirrors app/connectors/mailboxes.py and app/auth/keys.py (plan 25).

export type Provider = 'microsoft' | 'google'
export type Mailbox = {
  connection_id: string; provider: Provider; mailbox_address: string | null
  status: 'pending' | 'connected' | 'error' | 'disconnected'; error: string | null
  created_at: string; connected_at: string | null; links: number
}
export type MailFolder = { id: string; name: string; path: string; count: number | null }
export type FolderLink = {
  link_id: string; folder_id: string; folder_name: string; matter_id: string; created_by: string; created_by_name: string
  active: boolean; last_synced_at: string | null; last_error: string | null; filed_count: number; created_at: string
  provider: Provider; mailbox_address: string | null; connection_status: string; mine: boolean
}
export type SyncResult = { link_id: string; filed?: number; already_filed?: number; skipped?: number; held?: number; error?: string }
export type Consent = {
  status: 'not_requested' | 'requested' | 'granted' | 'refused'; tenant_id?: string | null; decided_at?: string | null
  requested_at?: string | null; requested_by?: string | null
}
export type ConsentStatus = { microsoft: Consent; google: Consent; microsoft_ready: boolean; nango_ready: boolean }
const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) })
const enc = encodeURIComponent

export const PROVIDER_LABEL: Record<Provider, string> = { microsoft: 'Outlook (Microsoft 365)', google: 'Gmail (Google Workspace)' }

export const useMailboxes = (enabled = true) =>
  useScopedQuery(['connectors', 'mailboxes'], () => apiFetch<{ items: Mailbox[]; nango: boolean }>('/api/connectors/mailboxes'), enabled)
export const startMailbox = (provider: Provider) =>
  apiFetch<{ connection_id: string; connect_link: string; expires_at: string }>('/api/connectors/mailboxes', json('POST', { provider }))
export const disconnectMailbox = (id: string) => apiFetch(`/api/connectors/mailboxes/${enc(id)}`, json('DELETE'))
export const useMailFolders = (connectionId: string | null) =>
  useScopedQuery(['connectors', 'folders', connectionId], () =>
    apiFetch<{ items: MailFolder[] }>(`/api/connectors/mailboxes/${enc(connectionId!)}/folders`).then((r) => r.items), !!connectionId)

export const useMatterFolderLinks = (matterId: string, enabled = true) =>
  useScopedQuery(['connectors', 'links', matterId], () =>
    apiFetch<{ items: FolderLink[] }>(`/api/connectors/matters/${enc(matterId)}/links`).then((r) => r.items), enabled)
export const linkFolder = (body: { connection_id: string; folder_id: string; folder_name: string; matter_id: string }) =>
  apiFetch<FolderLink>('/api/connectors/links', json('POST', body))
export const unlinkFolder = (id: string) => apiFetch(`/api/connectors/links/${enc(id)}`, json('DELETE'))
export const syncFolder = (id: string) => apiFetch<SyncResult>(`/api/connectors/links/${enc(id)}/sync`, json('POST'))

export const useConsent = (enabled = true) => useScopedQuery(['connectors', 'consent'], () => apiFetch<ConsentStatus>('/api/connectors/consent'), enabled)
export const microsoftConsentUrl = () => apiFetch<{ url: string }>('/api/connectors/microsoft/consent', json('POST'))
export const recordGoogleTrusted = (domain: string) => apiFetch<ConsentStatus>('/api/connectors/google/trusted', json('POST', { domain }))

// Mirrors app/connectors/catalog.py, hub.py and sources.py (connected systems).

export type CatalogUse = 'mail' | 'browse' | 'by_id' | 'soon' | 'elsewhere'
export type CatalogItem = {
  key: string; label: string; category: string; use: CatalogUse; blurb: string; verified: boolean
  ready: boolean | null; needs: string[]; scopes: string; route: string; nango_provider: string | null; guide: string | null; connected: number
}
export type Catalog = { nango: boolean; callback_url: string | null; categories: { key: string; label: string }[]; items: CatalogItem[] }
export type AppConnection = {
  connection_id: string; connector: string; label: string; use: CatalogUse; searchable: boolean
  status: 'pending' | 'connected' | 'error' | 'disconnected'; error: string | null; created_at: string; connected_at: string | null
}
export type SourceItem = { id: string; name: string; folder: boolean; importable: boolean; size: number | null; modified: string | null }
export type ImportOutcome = { id: string; outcome: 'imported' | 'already_imported' | 'failed' | 'refused'; name?: string; message?: string; document_id?: string }

export const useCatalog = (enabled = true) => useScopedQuery(['connectors', 'catalog'], () => apiFetch<Catalog>('/api/connectors/catalog'), enabled)
export const useApps = (enabled = true) =>
  useScopedQuery(['connectors', 'apps'], () => apiFetch<{ items: AppConnection[] }>('/api/connectors/apps').then((r) => r.items), enabled)
export const startApp = (connector: string) =>
  apiFetch<{ connection_id: string; connect_link: string; expires_at: string }>('/api/connectors/apps', json('POST', { connector }))
export const disconnectApp = (id: string) => apiFetch(`/api/connectors/apps/${enc(id)}`, json('DELETE'))
export const useBrowse = (connectionId: string, folder: string | null, q: string) =>
  useScopedQuery(['connectors', 'browse', connectionId, folder, q], () =>
    apiFetch<{ items: SourceItem[]; by_id: boolean }>(
      `/api/connectors/apps/${enc(connectionId)}/browse?${new URLSearchParams({ ...(folder ? { folder } : {}), ...(q ? { q } : {}) })}`))
export const importFromApp = (connectionId: string, matterId: string, items: string[]) =>
  apiFetch<{ matter_id: string; imported: number; items: ImportOutcome[] }>(
    `/api/connectors/apps/${enc(connectionId)}/import`, json('POST', { matter_id: matterId, items }))
