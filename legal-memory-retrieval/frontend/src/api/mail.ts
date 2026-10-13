import { useQuery } from '@tanstack/react-query'
import { apiFetch } from './client'
import { useApp } from '@/context/AppContext'

// Mirrors app/mail (plan 21, S13): email filed into a matter, read as conversations.

export type Person = { name: string; address: string }
export type EmailInfo = {
  document_id: string; doc_number: number | null; subject: string; from_name: string; from_address: string
  to: Person[]; cc: Person[]; bcc?: Person[]; sent_at: string | null; attachment_count: number; thread_key: string
  source: 'upload' | 'address' | 'sync' | 'api'; filed_by: string | null; filed_by_name: string | null; filed_at: string
  thread?: { document_id: string; doc_number: number | null; subject: string; from_name: string; from_address: string; sent_at: string | null; attachment_count: number }[]
}
export type Conversation = {
  thread_key: string; messages: number; first_at: string | null; last_at: string | null; attachments: number
  subject: string; latest_document_id: string; latest_from: string; senders: string[]
}
export type ThreadMessage = EmailInfo & { text: string }

const enc = encodeURIComponent

export function useMatterEmails(matterId: string, q: string) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'matter', matterId, 'emails', q],
    queryFn: () => apiFetch<{ total: number; messages: number; items: Conversation[] }>(`/api/matters/${enc(matterId)}/emails${q ? `?q=${enc(q)}` : ''}`),
    enabled: Boolean(identityKey),
  })
}

export function useThread(matterId: string, key: string | null) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'matter', matterId, 'email-thread', key],
    queryFn: () => apiFetch<{ items: ThreadMessage[] }>(`/api/matters/${enc(matterId)}/emails/thread?key=${enc(key ?? '')}`).then((r) => r.items),
    enabled: Boolean(identityKey) && Boolean(key),
  })
}

export const who = (p: { from_name?: string; from_address?: string }) => p.from_name || p.from_address || 'Unknown sender'
export const people = (list: Person[] | undefined) => (list ?? []).map((p) => p.name || p.address).join(', ')
