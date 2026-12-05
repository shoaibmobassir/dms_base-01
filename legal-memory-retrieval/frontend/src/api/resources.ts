import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useApp } from '@/context/AppContext'
import { apiFetch, downloadFile, qs } from './client'
import type {
  ArgumentItem,
  ArgumentKind,
  ChatSession,
  ClientDetail,
  ClientItem,
  Deadline,
  DocumentBlock,
  DocumentChunk,
  DocumentDetail,
  DocumentItem,
  DocumentOutlineItem,
  DocVersion,
  HomeStats,
  Matter,
  MatterArgument,
  MatterDetail,
  Paged,
  Person,
  PersonDetail,
  RelatedMatter,
  SearchResult,
  SystemInfo,
  Team,
  TimelineEvent,
} from './types'

export const PAGE_SIZE = 50

const enc = encodeURIComponent

// Every query key starts with the caller so switching persona never shows
// another member's cached (ACL-filtered) data.
export function useScopedQuery<T>(
  key: unknown[],
  fn: () => Promise<T>,
  enabled = true,
  opts: { once?: boolean; fresh?: boolean; retry?: false } = {},
) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, ...key],
    queryFn: fn,
    enabled: enabled && identityKey !== null,
    // Lists keep showing the previous page while the next one loads. One-shot
    // queries (Ask runs the LLM) never refetch and never show stale answers.
    placeholderData: opts.once || opts.fresh ? undefined : keepPreviousData,
    staleTime: opts.once ? Infinity : undefined,
    retry: opts.once || opts.retry === false ? false : undefined,
    // A document can change under an open tab (the Assistant or a colleague saves a version): coming back to the tab
    // shows the current text.
    refetchOnWindowFocus: key[0] === 'document' ? 'always' : undefined,
    // A matter or document the person cannot open (404) is not asked for again by every part of the page that
    // mounts after the first answer: "not found" shows at once.
    retryOnMount: key[0] === 'matter' || key[0] === 'document' ? false : undefined,
  })
}

// ── Home ──────────────────────────────────────────────────────────────────
export const useHomeStats = () => useScopedQuery(['home'], () => apiFetch<HomeStats>('/api/home/stats'))

// ── Matters ───────────────────────────────────────────────────────────────
export type Sort = { key: string; dir: 'asc' | 'desc' }

export function useMatters(p: { q?: string; status?: string; mine?: boolean; sort?: Sort; page?: number; limit?: number }) {
  const limit = p.limit ?? PAGE_SIZE
  const offset = (p.page ?? 0) * limit
  return useScopedQuery(['matters', p.q, p.status, p.mine, p.sort?.key, p.sort?.dir, offset, limit], () =>
    apiFetch<Paged<Matter>>(
      `/api/matters${qs({ q: p.q, status: p.status, mine: p.mine ? 'true' : undefined, sort: p.sort?.key, dir: p.sort?.dir, limit, offset })}`,
    ),
  )
}

export const useMatter = (id: string) =>
  useScopedQuery(['matter', id], () => apiFetch<MatterDetail>(`/api/matters/${enc(id)}`), !!id)

export const useMatterTimeline = (id: string, enabled = true) =>
  useScopedQuery(['matter', id, 'timeline'], () =>
    apiFetch<{ timeline: TimelineEvent[] }>(`/api/matters/${enc(id)}/timeline`).then((r) => r.timeline),
    !!id && enabled,
  )

export const useMatterArguments = (id: string) =>
  useScopedQuery(['matter', id, 'arguments'], () =>
    apiFetch<{ arguments: MatterArgument[] }>(`/api/matters/${enc(id)}/arguments`).then((r) => r.arguments),
  )

/** What people did on a matter lately (uploads, new versions, edits, team and diary changes). */
export type MatterActivityItem = {
  seq: number
  occurred_at: string
  action: string
  object_type: string | null
  object_id: string | null
  member_id: string | null
  member_name: string | null
}

export const useMatterActivity = (id: string, enabled = true) =>
  useScopedQuery(['matter', id, 'activity'], () =>
    apiFetch<{ items: MatterActivityItem[] }>(`/api/matters/${enc(id)}/activity?limit=12`).then((r) => r.items),
    !!id && enabled,
  )

export const useMatterRelated = (id: string, enabled = true) =>
  useScopedQuery(['matter', id, 'related'], () =>
    apiFetch<{ related: RelatedMatter[] }>(`/api/matters/${enc(id)}/related`).then((r) => r.related),
    !!id && enabled,
  )

// ── Documents ─────────────────────────────────────────────────────────────
export function useDocuments(p: {
  q?: string; matter_id?: string; doc_type?: string; sort?: Sort; page?: number; limit?: number; enabled?: boolean
  /** Read q as plain language: dates, document types, clients, matters and people become filters. */
  natural?: boolean
  /** "all": every document the person may open, wherever it lives (projects, their library, templates). */
  homes?: 'matter' | 'all'; home_kind?: 'matter' | 'project' | 'library' | 'firm'
  /** Only documents checked out: by the viewer, or by anyone. */
  checked_out?: 'mine' | 'any'
  /** The viewer's own lists: documents they added, starred, or opened recently. */
  mine?: boolean; favourite?: boolean; recent?: boolean
}) {
  const limit = p.limit ?? PAGE_SIZE
  const offset = (p.page ?? 0) * limit
  return useScopedQuery(['documents', p.q, p.natural, p.matter_id, p.doc_type, p.sort?.key, p.sort?.dir, offset, limit, p.homes, p.home_kind, p.checked_out, p.mine, p.favourite, p.recent], () =>
    apiFetch<Paged<DocumentItem>>(
      `/api/documents${qs({ q: p.q, natural: p.natural ? 'true' : undefined, matter_id: p.matter_id, doc_type: p.doc_type, sort: p.sort?.key, dir: p.sort?.dir, limit, offset, homes: p.homes, home_kind: p.home_kind, checked_out: p.checked_out, mine: p.mine ? 'true' : undefined, favourite: p.favourite ? 'true' : undefined, recent: p.recent ? 'true' : undefined })}`,
    ),
    p.enabled ?? true,
  )
}

export const useDocument = (id: string, opts?: { q?: string; chunk_id?: string; lean?: boolean }) =>
  useScopedQuery(['document', id, opts?.q, opts?.chunk_id, opts?.lean ?? false], () =>
    apiFetch<DocumentDetail>(
      `/api/documents/${enc(id)}${qs({ q: opts?.q, chunk_id: opts?.chunk_id, lean: opts?.lean ? 'true' : undefined })}`,
    ),
    !!id,
  )

export const useDocumentVersions = (id: string) =>
  useScopedQuery(['document', id, 'versions'], () =>
    apiFetch<{ versions: DocVersion[] }>(`/api/documents/${enc(id)}/versions`).then((r) => r.versions),
  )

export function useDocumentOutline(documentId: string, versionId: string | undefined) {
  return useScopedQuery(
    ['document', documentId, 'outline', versionId],
    () =>
      apiFetch<{ outline: DocumentOutlineItem[]; outline_source: string | null }>(
        `/api/documents/${enc(documentId)}/versions/${enc(versionId!)}/outline`,
      ),
    !!documentId && !!versionId,
  )
}

export function useDocumentChunks(
  documentId: string,
  opts: { offset: number; limit: number; enabled?: boolean },
) {
  return useScopedQuery(
    ['document', documentId, 'chunks', opts.offset, opts.limit],
    () =>
      apiFetch<{ chunks: DocumentChunk[]; total: number; offset: number; limit: number }>(
        `/api/documents/${enc(documentId)}/chunks${qs({ offset: opts.offset, limit: opts.limit })}`,
      ),
    !!documentId && (opts.enabled ?? true),
  )
}

export function useDocumentBlocks(
  documentId: string,
  versionId: string | undefined,
  opts: { from: number; limit: number; enabled?: boolean },
) {
  return useScopedQuery(
    ['document', documentId, 'blocks', versionId, opts.from, opts.limit],
    () =>
      apiFetch<{ blocks: DocumentBlock[]; total: number; from: number; limit: number }>(
        `/api/documents/${enc(documentId)}/versions/${enc(versionId!)}/blocks${qs({
          from: opts.from,
          limit: opts.limit,
        })}`,
      ),
    !!documentId && !!versionId && (opts.enabled ?? true),
  )
}

export function compareVersions(documentId: string, versionId: string, compareWith: string) {
  return apiFetch<{ diff?: string }>(
    `/api/documents/${enc(documentId)}/versions/${enc(versionId)}/diff${qs({ compare_with: compareWith })}`,
  )
}

export function ingestDocument(body: { title: string; matter_id: string; body: string; document_type: string; visibility?: 'matter' | 'private' }) {
  return apiFetch<{ document_id?: string; chunks_indexed?: number }>('/api/documents/ingest', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

// ── Clients ───────────────────────────────────────────────────────────────
export function useClients(p: { q?: string; page?: number }) {
  const offset = (p.page ?? 0) * PAGE_SIZE
  return useScopedQuery(['clients', p.q, offset], () =>
    apiFetch<Paged<ClientItem>>(`/api/clients${qs({ q: p.q, limit: PAGE_SIZE, offset })}`),
  )
}

export const useClient = (id: string) =>
  useScopedQuery(['client', id], () => apiFetch<ClientDetail>(`/api/clients/${enc(id)}`), !!id)

// ── People ────────────────────────────────────────────────────────────────
export const usePeople = () =>
  useScopedQuery(['people'], () => apiFetch<{ items: Person[] }>('/api/people').then((r) => r.items))

export const usePerson = (id: string) =>
  useScopedQuery(['person', id], () => apiFetch<PersonDetail>(`/api/people/${enc(id)}`), !!id)

// ── Deadlines, arguments, teams ───────────────────────────────────────────
export const useDeadlines = (p: { status?: 'open' | 'done' | 'all'; matter_id?: string; limit?: number }) =>
  useScopedQuery(['deadlines', p.status, p.matter_id, p.limit], () =>
    apiFetch<{ items: Deadline[] }>(
      `/api/tasks${qs({ status: p.status, matter_id: p.matter_id, limit: p.limit ?? 100 })}`,
    ).then((r) => r.items),
  )

export function useArguments(p: { q?: string; kind?: string; page?: number }) {
  const offset = (p.page ?? 0) * PAGE_SIZE
  return useScopedQuery(['arguments', p.q, p.kind, offset], () =>
    apiFetch<Paged<ArgumentItem> & { kinds: Partial<Record<ArgumentKind, number>> }>(
      `/api/knowledge/arguments${qs({ q: p.q, kind: p.kind, limit: PAGE_SIZE, offset })}`,
    ),
  )
}

export const useDocumentFacets = () =>
  useScopedQuery(['documents', 'facets'], () =>
    apiFetch<{ document_types: { value: string; n: number }[] }>('/api/documents/facets'),
  )

export const useTeams = () =>
  useScopedQuery(['teams'], () => apiFetch<{ items: Team[] }>('/api/teams').then((r) => r.items))

// ── Search, ask, system ───────────────────────────────────────────────────
export const useSearch = (q: string) =>
  useScopedQuery(
    ['search', q],
    () => apiFetch<{ results: SearchResult[] }>(`/api/search${qs({ q, limit: 20 })}`).then((r) => r.results),
    q.trim().length >= 2,
  )

export type AskScopeType = 'matter' | 'client' | 'auto'

export const useSystemInfo = () => useScopedQuery(['system-info'], () => apiFetch<SystemInfo>('/api/system/info'))

// ── Pins & recent conversations (sidebar) ─────────────────────────────────
export type PinnedMatter = Pick<Matter, 'matter_id' | 'matter_code' | 'matter_number' | 'title' | 'client_name' | 'status' | 'restricted'>

export const usePinnedMatters = () =>
  useScopedQuery(['pinned-matters'], () =>
    apiFetch<{ items: PinnedMatter[] }>('/api/matters/pinned').then((r) => r.items),
  )

export function setPinned(matterId: string, pinned: boolean) {
  return apiFetch<void>(`/api/matters/${enc(matterId)}/pin`, { method: pinned ? 'PUT' : 'DELETE' })
}

// The Assistant is off in the MVP build (plan 21): don't call a service that isn't there.
export const useRecentConversations = () => {
  const assistant = useSystemInfo().data?.surface?.assistant ?? false
  return useScopedQuery(['chat-sessions'], () => apiFetch<ChatSession[]>('/api/chat/sessions?limit=50'), assistant)
}

// ── Find in document ──────────────────────────────────────────────────────
export type BlockMatch = { block_id: string; index: number; page_number: number | null; section_title: string | null; snippet: string }

export function useDocumentSearch(documentId: string, versionId: string | undefined, q: string) {
  return useScopedQuery(
    ['document', documentId, 'search', versionId, q],
    () =>
      apiFetch<{ matches: BlockMatch[]; total: number }>(
        `/api/documents/${encodeURIComponent(documentId)}/versions/${encodeURIComponent(versionId!)}/search${qs({ q })}`,
      ),
    Boolean(versionId) && q.length >= 2,
    // Never show the previous phrase's matches while a new phrase loads.
    { fresh: true },
  )
}

// ── Download the original file ────────────────────────────────────────────
/** Save the original file of a document version (the server records the download). ``forWord``: a Word file carries
 * which document and version it is, so the Word pane can save it back as the next version (plan 38, phase 6). */
export function downloadDocument(documentId: string, versionId?: string, forWord = false): Promise<void> {
  return downloadFile(`/api/documents/${encodeURIComponent(documentId)}/download${qs({ version_id: versionId, for_word: forWord ? "true" : undefined })}`, documentId)
}

// ── What changed between two versions ─────────────────────────────────────
export type VersionDiff = { added_lines: number; removed_lines: number; diff: string[] }

export function useVersionDiff(documentId: string, versionId: string, previousId: string | undefined, enabled: boolean) {
  return useScopedQuery(
    ['document', documentId, 'diff', versionId, previousId],
    () =>
      apiFetch<VersionDiff>(
        `/api/documents/${encodeURIComponent(documentId)}/versions/${encodeURIComponent(versionId)}/diff${qs({ compare_with: previousId })}`,
      ),
    enabled && Boolean(previousId),
  )
}
