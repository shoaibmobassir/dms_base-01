import { ApiError, apiFetch, authHeaders } from './client'

// Mirrors app/documents/editing.py and /api/editor (plan 16).

export type EditRun = { text: string; bold: boolean; italic: boolean; underline: boolean }
export type PendingAuthor = { author: string; types: string[]; count: number }
export type EditParagraph = {
  pid: number
  style: string
  text: string
  runs: EditRun[]
  /** Tracked changes still pending in this paragraph (Word review). */
  pending?: PendingAuthor[]
  /** Someone else's pending changes (or a pending deletion): accept/reject them before editing. */
  locked?: boolean
  locked_reason?: 'others' | 'deleted' | null
}
/** Formatting a paragraph asks for: its style, and its text split by bold/italic/underline. */
export type EditFormatting = { style?: string; runs?: EditRun[] }
export type EditOp =
  | ({ op: 'replace'; pid: number; text: string } & EditFormatting)
  | { op: 'delete'; pid: number }
  | ({ op: 'insert_after'; pid: number; text: string } & EditFormatting)
  | ({ op: 'format'; pid: number } & EditFormatting)

export type EditLock = { member_id: string; name: string; source: string; acquired_at?: string; expires_at: string; lock_token?: string }

export type EditModel = {
  document_id: string
  title: string
  matter_id: string
  mode: 'docx' | 'text' | 'pdf'
  editable: boolean
  base_version_id: string
  version_number: number | null
  has_revisions: boolean
  pending_changes?: number
  pending_people?: string[]
  paragraphs: EditParagraph[]
  /** Paragraph styles the editor may apply (those the Word file defines). */
  styles: string[]
  lock: EditLock | null
  draft: { base_version_id: string; ops: EditOp[]; updated_at: string } | null
}

export type SaveResult = { version_id: string; version_number: number; mode: 'tracked' | 'clean'; stats: Record<string, number> }

export type CompareBlock =
  | { op: 'equal'; count: number; from: number }
  | { op: 'replace'; old: string; new: string; segments: { t: 'eq' | 'ins' | 'del'; text: string }[] }
  | { op: 'delete'; old: string }
  | { op: 'insert'; new: string }

export type CompareResult = {
  document_id: string
  from: VersionMeta
  to: VersionMeta
  stats: { inserted: number; deleted: number; changed: number; unchanged: number; words_added?: number; words_removed?: number }
  blocks: CompareBlock[]
}

// ── versions as commits (plan 21, C2) ────────────────────────────────────────

/** One version in the document's log. The stored file is the clean document; what it changed is the diff to its parent. */
export type Commit = {
  version_id: string
  version_number: number
  version_label: string | null
  /** The commit message: what the editor wrote, "Imported 3 tracked changes from …", "Restored version 2". */
  message: string | null
  author_name: string | null
  created_by_member_id: string | null
  /** editor | upload | import | restore */
  kind: string
  created_at: string
  parent_version_id: string | null
  restored_from_version_id: string | null
  is_clean: boolean | null
  has_source_file: boolean
  /** The version the matter relies on (at most one per document). */
  is_official?: boolean
  /** Kept exactly as it is: cannot be deleted until unlocked. */
  locked_at?: string | null
  lock_reason?: string | null
  locked_by_name?: string | null
  is_current: boolean
  chars: number
  /** Size change against the parent (characters); null for the first version. */
  chars_delta: number | null
  /** The version's content was deleted for good (plan 22); the entry stays in the history. */
  deleted?: boolean
  delete_reason?: string | null
  deleted_by_name?: string | null
  /** Versions made by one piece of work (one Assistant turn) share this; the history shows them as one entry (plan 38). */
  revision_group?: string | null
  /** SHA-256 of the stored file's bytes; null when there is no file or it is not yet verifiable. */
  file_sha256?: string | null
  content_sha256?: string | null
  /** The document this version was copied from. Its details appear only for people who can open it. */
  copied_from?: { document_id: string; title: string | null; version_number: number | null; matter: string | null } | { hidden: true } | null
}

export type BlameParagraph = {
  pid: number
  text: string
  version_id: string
  version_number: number
  author: string | null
  at: string | null
  message: string | null
  /** True when the paragraph is older than the versions examined; it is credited to the oldest one. */
  before_window: boolean
}

export type RestoreResult = { version_id: string; version_number: number; restored_version_id: string; restored_version_number: number }
export type VersionMeta = { version_id: string; version_number: number; author: string | null; created_at: string; note: string | null }

export type DocEvent = { seq: number; action: string; version_id: string | null; member_id: string | null; name: string | null; detail: Record<string, unknown>; occurred_at: string }

const base = (id: string) => `/api/editor/documents/${encodeURIComponent(id)}`
const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) })

/** Error text from our `{detail: {message, ...}}` shape (or FastAPI's plain detail). */
export function editErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    try {
      const detail = (JSON.parse(err.body) as { detail?: unknown }).detail
      if (detail && typeof detail === 'object' && 'message' in detail) return String((detail as { message: unknown }).message)
      if (typeof detail === 'string') return detail
    } catch {
      // not JSON
    }
  }
  return err instanceof Error ? err.message : String(err)
}

export type LockConflictReason = 'held' | 'held_by_you_elsewhere' | 'superseded'
export type EditConflict = { lock?: EditLock | null; current_version_id?: string; reason?: LockConflictReason; can_take_over?: boolean }

export function editConflict(err: unknown): EditConflict | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null
  try {
    const detail = (JSON.parse(err.body) as { detail?: EditConflict }).detail
    return detail ?? {}
  } catch {
    return {}
  }
}

// ── the edit lock of this window ─────────────────────────────────────────────
// Each window holds its own lock token (sessionStorage survives a reload of the same
// window, not a second window) and sends it with every write, so a window that lost the
// lock to another window or person cannot overwrite anything.

const tokenKey = (id: string) => `precentis.editlock.${id}`
function lockToken(id: string): string | null {
  try {
    return sessionStorage.getItem(tokenKey(id))
  } catch {
    return null
  }
}
function setLockToken(id: string, token: string | null) {
  try {
    if (token) sessionStorage.setItem(tokenKey(id), token)
    else sessionStorage.removeItem(tokenKey(id))
  } catch {
    // storage unavailable: the lock still works for this page's lifetime via the server
  }
}
const lockHeaders = (id: string): Record<string, string> => {
  const token = lockToken(id)
  return token ? { 'X-Edit-Lock': token } : {}
}
const withLock = (id: string, init: RequestInit): RequestInit => ({ ...init, headers: { ...lockHeaders(id) } })

export const getEditModel = (id: string) => apiFetch<EditModel>(base(id))

export async function acquireLock(id: string, opts: { takeover?: boolean } = {}) {
  const lock = await apiFetch<EditLock>(`${base(id)}/lock${opts.takeover ? '?takeover=true' : ''}`, withLock(id, json('POST')))
  setLockToken(id, lock.lock_token ?? null)
  return lock
}
/** Who is editing the document now (null when nobody is); needs only read access. */
export const getLockStatus = (id: string) => apiFetch<{ lock: EditLock | null }>(`${base(id)}/lock`)
export const heartbeatLock = (id: string) => apiFetch<{ expires_at: string }>(`${base(id)}/lock/heartbeat`, withLock(id, json('POST')))
export async function releaseLock(id: string) {
  await apiFetch<void>(`${base(id)}/lock`, withLock(id, json('DELETE')))
  setLockToken(id, null)
}
/** Forget this window's token without releasing (the lock was taken over). */
export const forgetLock = (id: string) => setLockToken(id, null)

/** Release on page unload: keepalive lets the request outlive the page. The token stays in
 * sessionStorage so a reload of this window picks the lock up again if the release was lost. */
export function releaseLockOnUnload(id: string) {
  void fetch(`${base(id)}/lock`, {
    method: 'DELETE', headers: { ...authHeaders(), ...lockHeaders(id) }, keepalive: true, credentials: 'same-origin',
  })
}

export const putDraft = (id: string, baseVersionId: string, ops: EditOp[]) =>
  apiFetch<{ saved_at: string; ops: number }>(`${base(id)}/draft`, withLock(id, json('PUT', { base_version_id: baseVersionId, ops })))
export const deleteDraft = (id: string) => apiFetch<void>(`${base(id)}/draft`, json('DELETE'))

export const saveEdits = (id: string, body: { base_version_id: string; ops: EditOp[]; note: string; mode: 'tracked' | 'clean' }) =>
  apiFetch<SaveResult>(`${base(id)}/save`, withLock(id, json('POST', body)))

export const compareVersions = (id: string, from: string, to: string) =>
  apiFetch<CompareResult>(`${base(id)}/compare?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`)

export const listCommits = (id: string, limit = 100) =>
  apiFetch<{ items: Commit[] }>(`${base(id)}/commits?limit=${limit}`).then((r) => r.items)

/** Make an earlier version current again as a NEW version; history is not rewritten. */
export const restoreVersion = (id: string, body: { version_id: string; base_version_id: string; note?: string }) =>
  apiFetch<RestoreResult>(`${base(id)}/restore`, withLock(id, json('POST', body)))

export const getBlame = (id: string, versionId?: string) =>
  apiFetch<{ version_id: string; paragraphs: BlameParagraph[] }>(
    `${base(id)}/blame${versionId ? `?version_id=${encodeURIComponent(versionId)}` : ''}`,
  )

export const compareDocxUrl = (id: string, from: string, to: string) =>
  `${base(id)}/compare.docx?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`

export const documentHistory = (id: string) => apiFetch<{ items: DocEvent[] }>(`${base(id)}/history`).then((r) => r.items)

/** Upload a file as the document's next version (multipart; apiFetch would force JSON). */
export async function uploadVersion(id: string, file: File, opts: { baseVersionId?: string; note?: string; label?: string }) {
  const form = new FormData()
  form.append('file', file)
  if (opts.baseVersionId) form.append('base_version_id', opts.baseVersionId)
  if (opts.note) form.append('note', opts.note)
  if (opts.label) form.append('label', opts.label)
  const res = await fetch(`${base(id)}/versions`, { method: 'POST', body: form, headers: { ...authHeaders(), ...lockHeaders(id) }, credentials: 'same-origin' })
  if (!res.ok) throw new ApiError(res.status, await res.text())
  return (await res.json()) as { version_id: string; version_number: number }
}

/** The full Word editor's save (plan 22, W2b): the edited file becomes the next version; the server credits its new
 * changes to the signed-in member. */
export async function saveDocx(id: string, data: ArrayBuffer, opts: { baseVersionId: string; note?: string }) {
  const form = new FormData()
  form.append('file', new Blob([data], { type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' }), 'document.docx')
  form.append('base_version_id', opts.baseVersionId)
  if (opts.note) form.append('note', opts.note)
  const res = await fetch(`${base(id)}/save-docx`, { method: 'POST', body: form, headers: { ...authHeaders(), ...lockHeaders(id) }, credentials: 'same-origin' })
  if (!res.ok) throw new ApiError(res.status, await res.text())
  return (await res.json()) as { version_id: string; version_number: number; changes: number }
}

/** Autosave of the Word editor: this person's unsaved file, offered back when they reopen the editor. */
export async function putDocxDraft(id: string, data: ArrayBuffer, baseVersionId: string) {
  const form = new FormData()
  form.append('file', new Blob([data], { type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' }), 'draft.docx')
  form.append('base_version_id', baseVersionId)
  const res = await fetch(`${base(id)}/draft-docx`, { method: 'PUT', body: form, headers: { ...authHeaders(), ...lockHeaders(id) }, credentials: 'same-origin' })
  if (!res.ok) throw new ApiError(res.status, await res.text())
  return (await res.json()) as { saved_at: string; bytes: number }
}
export const getDocxDraftInfo = (id: string) =>
  apiFetch<{ draft: { base_version_id: string; size_bytes: number; updated_at: string; current: boolean } | null }>(`${base(id)}/draft-docx/info`).then((r) => r.draft)
export async function getDocxDraft(id: string): Promise<ArrayBuffer> {
  const res = await fetch(`${base(id)}/draft-docx`, { headers: authHeaders(), credentials: 'same-origin' })
  if (!res.ok) throw new ApiError(res.status, await res.text())
  return res.arrayBuffer()
}
export const deleteDocxDraft = (id: string) => apiFetch<void>(`${base(id)}/draft-docx`, { method: 'DELETE' })

// ── comments on the exact view (E6) ──────────────────────────────────────────

/** An area of a page, as fractions of its width and height (0..1). */
export type PageBox = { x0: number; y0: number; x1: number; y1: number }

export type DocComment = {
  comment_id: string
  version_id: string
  version_number: number | null
  parent_id: string | null
  page: number
  rects: PageBox[]
  quote: string
  body: string
  author_id: string | null
  author: string | null
  /** "word": came from the Word file (author may be outside the firm). */
  source?: 'precentis' | 'word'
  status: 'open' | 'resolved'
  resolved_by: string | null
  resolved_at: string | null
  created_at: string
}
/** ``carried``: an open thread started on an earlier version, re-found here by its quote. */
export type CommentThread = DocComment & { carried: boolean; replies: DocComment[] }
export type CommentList = {
  document_id: string
  version_id: string
  version_number: number
  is_current: boolean
  threads: CommentThread[]
  on_other_versions: number
}

export const listComments = (id: string, versionId?: string) =>
  apiFetch<CommentList>(`${base(id)}/comments${versionId ? `?version_id=${encodeURIComponent(versionId)}` : ''}`)
export const addComment = (id: string, body: { body: string; version_id?: string; page?: number; rects?: PageBox[]; quote?: string; parent_id?: string }) =>
  apiFetch<DocComment>(`${base(id)}/comments`, json('POST', body))
export const setCommentStatus = (id: string, commentId: string, status: 'open' | 'resolved') =>
  apiFetch<DocComment>(`${base(id)}/comments/${encodeURIComponent(commentId)}`, json('PATCH', { status }))
export const deleteComment = (id: string, commentId: string) =>
  apiFetch<void>(`${base(id)}/comments/${encodeURIComponent(commentId)}`, json('DELETE'))

// ── document privacy (plan 17, P1b) ──────────────────────────────────────────

export type Visibility = 'matter' | 'private' | 'restricted'
export type DocShare = { principal_type: 'member' | 'team'; principal_id: string; level: 'read' | 'edit'; name?: string | null }
export type DocPrivacy = {
  document_id: string
  visibility: Visibility
  owner: { member_id: string; name: string } | null
  shares: DocShare[]
  row_version: number
  can_change: boolean
  home_kind?: 'matter' | 'project' | 'library' | 'firm' | null
}
export type ShareTargets = {
  people: { member_id: string; name: string; role: string | null; office: string | null }[]
  teams: { team_id: string; name: string; members: number }[]
}

export const getPrivacy = (id: string) => apiFetch<DocPrivacy>(`${base(id)}/privacy`)
export const setPrivacy = (id: string, body: { visibility: Visibility; shares: DocShare[]; row_version: number }) =>
  apiFetch<DocPrivacy>(`${base(id)}/privacy`, json('PUT', body))
export const getShareTargets = (id: string) => apiFetch<ShareTargets>(`${base(id)}/share-targets`)

// ── Word review (plan 18) ────────────────────────────────────────────────────

export type ReviewChange = {
  id: string
  type: string
  author: string
  date: string | null
  last_date: string | null
  pid: number | null
  table: boolean
  keys: string[]
  texts: string[]
  detail: string
  context: string
  paragraph: boolean
}
export type ReviewPerson = {
  author: string
  member_id: string | null
  insertions: number
  deletions: number
  formats: number
  moves: number
  paragraphs: number
  words_added: number
  words_removed: number
  comments: number
  replies: number
  first_at: string | null
  last_at: string | null
}
export type ReviewData = {
  document_id: string
  version_id: string
  version_number: number
  is_current: boolean
  can_review: boolean
  word: boolean
  total: number
  changes: ReviewChange[]
  people: ReviewPerson[]
  outside_body: Record<string, number>
  properties: Record<string, string | null>
}
export type Contributor = {
  name: string
  member_id: string | null
  external: boolean
  word: { insertions: number; deletions: number; formats: number; moves: number; words_added: number; words_removed: number; comments: number; replies: number }
  precentis: Record<string, number>
  versions: number[]
  first_at: string | null
  last_at: string | null
}

export const getReview = (id: string) => apiFetch<ReviewData>(`${base(id)}/review`)
export const getContributors = (id: string) => apiFetch<{ people: Contributor[] }>(`${base(id)}/contributors`).then((r) => r.people)
export const applyReview = (
  id: string,
  body: { base_version_id: string; action: 'accept' | 'reject'; keys?: string[]; authors?: string[]; all?: boolean; note?: string },
) => apiFetch<{ version_id: string; version_number: number; changes: number; by_author: Record<string, number>; note: string }>(
  `${base(id)}/review`, withLock(id, json('POST', body)))
export const downloadWithCommentsUrl = (id: string) => `${base(id)}/download-with-comments`

/** Delete an earlier version's content for good; the history keeps a "deleted" entry (managers only). */
export const purgeVersion = (id: string, versionId: string, reason: string) =>
  apiFetch<{ version_id: string; version_number: number; files_removed: number }>(
    `${base(id)}/versions/${encodeURIComponent(versionId)}/purge`, { method: 'POST', body: JSON.stringify({ reason }) })

/** Make another document's content this document's next version; the other document is unchanged. */
export const copyContentFrom = (id: string, body: { source_document_id: string; base_version_id?: string; note?: string }) =>
  apiFetch<{ version_id: string; version_number: number; source: { title: string; note: string } }>(
    `${base(id)}/versions/copy-from`, { method: 'POST', body: JSON.stringify(body) })
