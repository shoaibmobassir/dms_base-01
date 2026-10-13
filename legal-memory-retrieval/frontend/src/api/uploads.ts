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
export type UploadOutcome = { file: File; path: string; status: 'indexed' | 'duplicate' | 'failed'; documentId: string | null; error?: string }

/** Accepted file types (the server also checks the file's signature). */
const READ_TYPES = ['pdf', 'docx', 'doc', 'odt', 'rtf', 'txt', 'md', 'xlsx', 'xls', 'csv', 'pptx', 'ppt', 'eml', 'msg', 'png', 'jpg', 'jpeg', 'tif', 'tiff']
/** A zip is unpacked by the server: its files are filed under a folder named after it. */
const TYPES = [...READ_TYPES, 'zip']
export const ACCEPTED_TYPES = TYPES.map((t) => `.${t}`).join(',')
export const MAX_FILE_MB = 50
/** Said wherever files are chosen, so nobody finds the limits by failing. */
export const ACCEPTED_HINT = `PDF, Word, Excel, PowerPoint, email, scans and photos, text, or a zip of these, up to ${MAX_FILE_MB} MB each`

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
export function fileProblem(file: File): string | null {
  const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
  if (!TYPES.includes(ext)) return 'This kind of file cannot be uploaded. Accepted: PDF, Word, Excel, PowerPoint, email, scans and photos, text, or a zip of these.'
  if (file.size === 0) return 'The file is empty.'
  if (file.size > MAX_FILE_MB * 1024 * 1024) return `Larger than ${MAX_FILE_MB} MB.`
  return null
}

/**
 * Files documents into one matter: create the batch, run it, and wait until every file is
 * indexed, skipped as a duplicate or failed. `onProgress` is called with the files' live status.
 */
export async function uploadToMatter(
  matterId: string,
  files: File[],
  opts: { signal?: AbortSignal; onProgress?: (done: number, total: number) => void; profile?: Record<string, unknown> } = {},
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
  opts: { signal?: AbortSignal; onProgress?: (done: number, total: number) => void; folderPrefix?: string; profile?: Record<string, unknown> } = {},
): Promise<UploadOutcome[]> {
  const body = new FormData()
  body.append('container_kind', kind)
  if (kind === 'matter') body.append('matter_id', containerId)
  if (!(kind === 'library' && containerId === 'me')) body.append('container_id', containerId)
  if (opts.folderPrefix) body.append('folder_prefix', opts.folderPrefix)
  if (opts.profile && Object.keys(opts.profile).length) body.append('profile', JSON.stringify(opts.profile))
  for (const f of files) {
    body.append('files', f)
    body.append('relative_paths', pathOf(f))
  }
  const created = await fetch('/api/uploads/batches', { method: 'POST', headers: authHeaders(), body, signal: opts.signal, credentials: 'same-origin' })
  if (!created.ok) throw new Error(await readError(created))
  const batch = (await created.json()) as { batch_id: string; files?: BatchFile[]; left_out?: { path: string; reason: string; zip: string }[] }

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
    if (row.status === 'skipped') return { file, path, status: 'duplicate', documentId: row.document_id }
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
