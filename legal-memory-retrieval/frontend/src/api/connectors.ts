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
export type OwnKey = {
  key_id: string; label: string; scope: 'full' | 'read' | 'mcp' | 'addin'; created_at: string; expires_at: string | null
  revoked_at: string | null; last_used_at: string | null; live: boolean
}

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

export const useOwnKeys = () => useScopedQuery(['me', 'keys'], () => apiFetch<{ items: OwnKey[] }>('/api/me/keys').then((r) => r.items))
export const makeOwnKey = (body: { label: string; scope: 'mcp' | 'read'; days: number }) =>
  apiFetch<{ key_id: string; key: string; scope: string; expires_at: string }>('/api/me/keys', json('POST', body))
export const revokeOwnKey = (id: string) => apiFetch(`/api/me/keys/${enc(id)}`, json('DELETE'))
