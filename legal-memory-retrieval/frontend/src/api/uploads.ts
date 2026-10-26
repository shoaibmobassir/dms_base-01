import { useQuery } from '@tanstack/react-query'
import { apiFetch, authHeaders } from '@/api/client'

/** One file in an upload batch, as the server reports it. */
export type BatchFile = {
  relative_path?: string
  status: string
  document_id: string | null
  error?: string | null
}

/** One per stored file. `path` is the name it was filed under; a zip gives one outcome per file inside it. */
export type UploadOutcome = {
  file: File; path: string; status: 'indexed' | 'duplicate' | 'failed'; documentId: string | null; error?: string
  /** The copy already here is archived: it cannot be opened until a firm administrator restores it. */
  archived?: boolean
  /** Taken back out after filing (the undo). */
  withdrawn?: boolean
}

/** Accepted file types (the server also checks the file's signature). */
const READ_TYPES = ['pdf', 'docx', 'doc', 'odt', 'rtf', 'txt', 'md', 'xlsx', 'xls', 'csv', 'pptx', 'ppt', 'eml', 'msg', 'png', 'jpg', 'jpeg', 'tif', 'tiff']
/** A zip is unpacked by the server: its files are filed under a folder named after it. */
const TYPES = [...READ_TYPES, 'zip']
export const ACCEPTED_TYPES = TYPES.map((t) => `.${t}`).join(',')
export const MAX_FILE_MB = 50
/** Where documents are added to a matter or workspace, a larger file is sent in parts and can carry on after a break. */
export const MAX_LARGE_FILE_MB = 500
/** Said wherever files are chosen, so nobody finds the limits by failing. */
export const ACCEPTED_HINT = `PDF, Word, Excel, PowerPoint, email, scans and photos, text, or a zip of these, up to ${MAX_LARGE_FILE_MB} MB each`

const WAITING = new Set(['pending', 'queued', 'processing', 'running'])

async function readError(res: Response): Promise<string> {
  const text = await res.text()
  try {
    const detail = (JSON.parse(text) as { detail?: unknown }).detail
    if (typeof detail === 'string') return detail
  } catch {
    // not JSON
  }
  return text || `Upload failed (HTTP ${res.status})`
}

/** The name a file is filed under: its folder path when it came from a folder, else its name. */
export const pathOf = (f: File): string => (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name

export const isZip = (f: File): boolean => /\.zip$/i.test(f.name)

/** Why a file cannot be uploaded, or null when it can. */
export function fileProblem(file: File, opts: { large?: boolean } = {}): string | null {
  const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
  if (!TYPES.includes(ext)) return 'This kind of file cannot be uploaded. Accepted: PDF, Word, Excel, PowerPoint, email, scans and photos, text, or a zip of these.'
  if (file.size === 0) return 'The file is empty.'
  const limit = opts.large ? MAX_LARGE_FILE_MB : MAX_FILE_MB
  if (file.size > limit * 1024 * 1024) return `Larger than ${limit} MB.`
  return null
}

type Batch = { batch_id: string; files?: BatchFile[]; left_out?: { path: string; reason: string; zip: string }[] }
type Session = { session_id: string; status: string; part_size: number; parts: number; missing: number[] }
type Where = { kind: 'matter' | 'project' | 'library' | 'firm'; containerId: string; folderPrefix?: string; profile?: Record<string, unknown>; emailAccess?: 'inherit' | 'participants' | 'me' }
/** Files larger than this are sent in parts. */
const IN_PARTS_ABOVE = MAX_FILE_MB * 1024 * 1024
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms))

const remembered = {
  key: (w: Where, f: File) => `upload-in-parts:${w.kind}:${w.containerId}:${w.folderPrefix ?? ''}:${pathOf(f)}:${f.size}:${f.lastModified}`,
  get(key: string): string | null { try { return localStorage.getItem(key) } catch { return null } },
  set(key: string, id: string) { try { localStorage.setItem(key, id) } catch { /* private window: the upload still works, it just cannot resume after a reload */ } },
  clear(key: string) { try { localStorage.removeItem(key) } catch { /* nothing to clear */ } },
}

async function sha256Hex(data: ArrayBuffer): Promise<string | null> {
  if (!globalThis.crypto?.subtle) return null
  return [...new Uint8Array(await crypto.subtle.digest('SHA-256', data))].map((b) => b.toString(16).padStart(2, '0')).join('')
}

/**
 * Send one large file in parts. A part that fails is tried again; an upload interrupted altogether (a closed
 * window, a lost connection) carries on from the parts the server already has when the same file is added again.
 */
async function sendInParts(where: Where, file: File, opts: { signal?: AbortSignal; onSending?: (path: string, sent: number, total: number) => void }): Promise<Batch> {
  const key = remembered.key(where, file)
  const path = pathOf(file)
  let session: Session | null = null
  const known = remembered.get(key)
  if (known) {
    try {
      const found = await apiFetch<Session>(`/api/uploads/sessions/${encodeURIComponent(known)}`, { signal: opts.signal })
      if (found.status === 'open') session = found
    } catch { /* gone or expired: start again */ }
  }
  if (!session) {
    const body: Record<string, unknown> = { container_kind: where.kind, relative_path: path, size_bytes: file.size, folder_prefix: where.folderPrefix ?? '' }
    if (where.kind === 'matter') body.matter_id = where.containerId
    if (!(where.kind === 'library' && where.containerId === 'me')) body.container_id = where.containerId
    if (where.profile && Object.keys(where.profile).length) body.profile = where.profile
    if (where.emailAccess) body.email_access = where.emailAccess
    session = await apiFetch<Session>('/api/uploads/sessions', { method: 'POST', body: JSON.stringify(body), signal: opts.signal })
    remembered.set(key, session.session_id)
  }
  const url = `/api/uploads/sessions/${encodeURIComponent(session.session_id)}`
  const size = session.part_size
  let sent = (session.parts - session.missing.length) * size
  opts.onSending?.(path, Math.min(sent, file.size), file.size)
  for (const n of session.missing) {
    const data = await file.slice(n * size, (n + 1) * size).arrayBuffer()
    const hash = await sha256Hex(data)
    for (let attempt = 1; ; attempt++) {
      if (opts.signal?.aborted) throw new DOMException('Upload cancelled', 'AbortError')
      let problem: string
      try {
        const res = await fetch(`${url}/parts/${n}`, {
          method: 'PUT', body: data, signal: opts.signal, credentials: 'same-origin',
          headers: { ...authHeaders(), 'Content-Type': 'application/octet-stream', ...(hash ? { 'X-Part-Sha256': hash } : {}) },
        })
        if (res.ok) break
        problem = await readError(res)
        // The server said no for a reason that sending again will not change.
        if (res.status !== 422 && res.status < 500 && res.status !== 408 && res.status !== 429) { remembered.clear(key); throw new Error(problem) }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') throw err
        if (err instanceof Error && !(err instanceof TypeError) && attempt === 1 && !/damaged/.test(err.message)) throw err
        problem = err instanceof Error ? err.message : 'The connection was lost'
      }
      if (attempt >= 5) throw new Error(`${path}: the upload stopped (${problem}). Add the file again to carry on from where it stopped.`)
      await pause(Math.min(1000 * 2 ** attempt, 15000))
    }
    sent += data.byteLength
    opts.onSending?.(path, Math.min(sent, file.size), file.size)
  }
  const done = await fetch(`${url}/complete`, { method: 'POST', headers: authHeaders(), signal: opts.signal, credentials: 'same-origin' })
  if (!done.ok) {
    if (done.status !== 409) remembered.clear(key)
    throw new Error(await readError(done))
  }
  remembered.clear(key)
  return (await done.json()) as Batch
}

/**
 * Files documents into one matter: create the batch, run it, and wait until every file is
 * indexed, skipped as a duplicate or failed. `onProgress` is called with the files' live status.
 */
export async function uploadToMatter(
  matterId: string,
  files: File[],
  opts: {
    signal?: AbortSignal; onProgress?: (done: number, total: number) => void; profile?: Record<string, unknown>; emailAccess?: 'inherit' | 'participants' | 'me'
    onSending?: (path: string, sent: number, total: number) => void
    /** The folder the person was in when they chose Add documents. */
    folderPrefix?: string
  } = {},
): Promise<UploadOutcome[]> {
  return uploadToWorkspace('matter', matterId, files, opts)
}

/**
 * Files documents into a workspace (plan 22): a matter, a project, or the uploader's own library ("me"). They
 * become the workspace's own documents, in ``folderPrefix`` (the folder they were dropped into).
 */
export async function uploadToWorkspace(
  kind: 'matter' | 'project' | 'library' | 'firm',
  containerId: string,
  files: File[],
  // profile: what these files are ({document_type, status, doc_date, profile: {field: value}}), applied to each.
  opts: {
    signal?: AbortSignal; onProgress?: (done: number, total: number) => void; folderPrefix?: string; profile?: Record<string, unknown>
    emailAccess?: 'inherit' | 'participants' | 'me'
    /** A large file is on its way: how much of it has been sent. */
    onSending?: (path: string, sent: number, total: number) => void
  } = {},
): Promise<UploadOutcome[]> {
  const large = files.filter((f) => f.size > IN_PARTS_ABOVE)
  if (large.length) {
    const small = files.filter((f) => f.size <= IN_PARTS_ABOVE)
    const where: Where = { kind, containerId, folderPrefix: opts.folderPrefix, profile: opts.profile, emailAccess: opts.emailAccess }
    const out: UploadOutcome[] = small.length ? await uploadToWorkspace(kind, containerId, small, { ...opts, onProgress: (done) => opts.onProgress?.(done, files.length) }) : []
    for (const file of large) {
      try {
        const batch = await sendInParts(where, file, opts)
        out.push(...(await settle(batch, [file], { signal: opts.signal })))
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') throw err
        out.push({ file, path: pathOf(file), status: 'failed', documentId: null, error: err instanceof Error ? err.message : 'The upload failed.' })
      }
      opts.onProgress?.(out.length, files.length)
    }
    return out
  }
  const body = new FormData()
  body.append('container_kind', kind)
  if (kind === 'matter') body.append('matter_id', containerId)
  if (!(kind === 'library' && containerId === 'me')) body.append('container_id', containerId)
  if (opts.folderPrefix) body.append('folder_prefix', opts.folderPrefix)
  if (opts.profile && Object.keys(opts.profile).length) body.append('profile', JSON.stringify(opts.profile))
  if (opts.emailAccess) body.append('email_access', opts.emailAccess)
  for (const f of files) {
    body.append('files', f)
    body.append('relative_paths', pathOf(f))
  }
  const created = await fetch('/api/uploads/batches', { method: 'POST', headers: authHeaders(), body, signal: opts.signal, credentials: 'same-origin' })
  if (!created.ok) throw new Error(await readError(created))
  return settle((await created.json()) as Batch, files, opts)
}

/** Run a stored batch and wait until every file in it is indexed, skipped as a duplicate or failed. */
async function settle(batch: Batch, files: File[], opts: { signal?: AbortSignal; onProgress?: (done: number, total: number) => void }): Promise<UploadOutcome[]> {
  const ran = await fetch(`/api/uploads/batches/${encodeURIComponent(batch.batch_id)}/run`, {
    method: 'POST',
    headers: authHeaders(),
    signal: opts.signal,
    credentials: 'same-origin',
  })
  if (!ran.ok && ran.status !== 202) throw new Error(await readError(ran))

  let rows: BatchFile[] = ran.status === 202 ? [] : (((await ran.json()) as { batch?: { files?: BatchFile[] }; files?: BatchFile[] }).batch?.files ?? [])
  // Queue mode (and some responses) return no files: poll until the worker is done.
  for (let i = 0; i < 150 && (rows.length === 0 || rows.some((f) => WAITING.has(f.status))); i++) {
    if (opts.signal?.aborted) throw new DOMException('Upload cancelled', 'AbortError')
    await new Promise((r) => setTimeout(r, 2000))
    const polled = await apiFetch<{ batch: { files: BatchFile[] } }>(`/api/uploads/batches/${encodeURIComponent(batch.batch_id)}`, { signal: opts.signal })
    rows = polled.batch.files
    opts.onProgress?.(rows.filter((f) => !WAITING.has(f.status)).length, files.length)
  }
  opts.onProgress?.(files.length, files.length)

  const outcome = (file: File, path: string, row: BatchFile | undefined): UploadOutcome => {
    if (!row) return { file, path, status: 'failed', documentId: null, error: 'No result was reported for this file.' }
    if (row.status === 'indexed') return { file, path, status: 'indexed', documentId: row.document_id }
    if (row.status === 'skipped') return { file, path, status: 'duplicate', documentId: row.document_id, archived: /archived/.test(row.error ?? '') }
    return { file, path, status: 'failed', documentId: row.document_id, error: row.error || 'The file could not be indexed.' }
  }
  const anyZip = files.some(isZip)
  return files.flatMap((file, i): UploadOutcome[] => {
    const path = pathOf(file)
    if (!isZip(file)) return [outcome(file, path, rows.find((r) => r.relative_path === path) ?? (anyZip ? undefined : rows[i]))]
    // The server unpacked it under a folder named after the zip: report each file inside, and what it left out.
    const under = path.replace(/\.zip$/i, '') + '/'
    return [
      ...rows.filter((r) => (r.relative_path ?? '').startsWith(under)).map((r) => outcome(file, r.relative_path ?? under, r)),
      ...(batch.left_out ?? []).filter((s) => s.zip === path).map((s): UploadOutcome => (
        { file, path: `${under}${s.path}`, status: 'failed', documentId: null, error: `Left out: ${s.reason}.` })),
    ]
  })
}

export type RecentBatch = {
  batch_id: string; matter_id: string | null; matter_title: string | null; status: string; total_files: number; created_at: string
  container_kind?: 'matter' | 'project' | 'library'; container_id?: string | null; workspace_title?: string | null
  indexed: number; duplicates: number; failed: number; retryable: boolean
  files: { relative_path: string; status: string; document_id: string | null; error: string | null }[]
}

export const useRecentUploads = () =>
  useQuery({ queryKey: ['recent-uploads'], queryFn: () => apiFetch<{ batches: RecentBatch[] }>('/api/uploads/batches?limit=8').then((r) => r.batches) })

/** Process a batch again: files already indexed are skipped, failed ones are tried once more. */
export const retryBatch = (batchId: string) =>
  apiFetch(`/api/uploads/batches/${encodeURIComponent(batchId)}/run`, { method: 'POST' })
