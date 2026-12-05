import { useSyncExternalStore } from 'react'
import { apiFetch } from '@/api/client'
import {
  IN_PARTS_ABOVE, TOGETHER, pathOf, retryBatch, uploadToWorkspace, watchBatch,
  type RecentBatch, type UploadOutcome,
} from '@/api/uploads'

/**
 * Uploads run here, outside any page: closing the dialog or moving to another part of Precentis never stops them.
 * The upload tray (components/shell/UploadTray) shows them; a page that started one may follow it too.
 *
 * A job goes through three stages, worked out from what is known:
 *   sending  — bytes are on their way from this browser (closing the tab now would stop them)
 *   reading  — the server has the files; the worker scans, reads (OCR / the parsing model) and indexes them
 *   done / failed
 */
export type UploadJob = {
  id: string
  title: string
  href?: string
  /** Files in the job (a zip counts as one until the server reports what was inside). */
  total: number
  /** Files the worker has finished with. */
  done: number
  /** 0..1 of the bytes sent. */
  sent: number
  bytes: number
  state: 'active' | 'done' | 'failed'
  outcomes?: UploadOutcome[]
  error?: string
  startedAt: number
  finishedAt?: number
  /** Re-attached after a reload: only the server's side is known. */
  resumed?: boolean
  batchIds: string[]
  indexed?: number
  duplicates?: number
  failedFiles?: number
}

export type UploadStage = 'sending' | 'reading' | 'done' | 'failed'

export const stageOf = (j: UploadJob): UploadStage =>
  j.state !== 'active' ? j.state : j.resumed || j.sent >= 0.999 ? 'reading' : 'sending'

let jobs: UploadJob[] = []
const listeners = new Set<() => void>()
const finishers = new Set<(job: UploadJob) => void>()

function emit() {
  listeners.forEach((l) => l())
}

function patch(id: string, change: Partial<UploadJob> | ((j: UploadJob) => Partial<UploadJob>)) {
  jobs = jobs.map((j) => (j.id === id ? { ...j, ...(typeof change === 'function' ? change(j) : change) } : j))
  emit()
}

function finish(id: string, change: Partial<UploadJob>) {
  patch(id, { ...change, finishedAt: Date.now() })
  const job = jobs.find((j) => j.id === id)
  if (job) finishers.forEach((f) => f(job))
}

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => listeners.delete(l)
}

export function useUploadJobs(): UploadJob[] {
  return useSyncExternalStore(subscribe, () => jobs)
}

export function useUploadJob(id: string | null): UploadJob | undefined {
  return useSyncExternalStore(subscribe, () => (id ? jobs.find((j) => j.id === id) : undefined))
}

/** Called once for every job that finishes (the tray refreshes lists and says so). */
export function onUploadFinished(f: (job: UploadJob) => void): () => void {
  finishers.add(f)
  return () => finishers.delete(f)
}

export function dismissUpload(id: string) {
  jobs = jobs.filter((j) => j.id !== id)
  emit()
}

export function clearFinishedUploads() {
  jobs = jobs.filter((j) => j.state === 'active')
  emit()
}

/** True while bytes are still leaving this browser (leaving the page now would stop them). */
export const sendingNow = () => jobs.some((j) => stageOf(j) === 'sending')

const newId = () => (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`)

export type StartUpload = {
  kind: 'matter' | 'project' | 'library' | 'firm'
  containerId: string
  files: File[]
  folderPrefix?: string
  profile?: Record<string, unknown>
  /** Where they go, as the person knows it ("Smith v Jones", "My library"). */
  title: string
  href?: string
  onDone?: (outcomes: UploadOutcome[]) => void
}

/** Start an upload in the background; returns at once with the job's id. */
export function startUpload(u: StartUpload): string {
  const id = newId()
  const bytes = u.files.reduce((n, f) => n + f.size, 0) || 1
  // Each request reports its own progress: the files sent together, and each large file sent in parts.
  const share = new Map<string, number>()
  const together = u.files.filter((f) => f.size <= IN_PARTS_ABOVE).reduce((n, f) => n + f.size, 0)
  if (together) share.set(TOGETHER, together / bytes)
  for (const f of u.files.filter((f) => f.size > IN_PARTS_ABOVE)) share.set(pathOf(f), f.size / bytes)
  const progress = new Map<string, number>()

  jobs = [{ id, title: u.title, href: u.href, total: u.files.length, done: 0, sent: 0, bytes, state: 'active', startedAt: Date.now(), batchIds: [] }, ...jobs]
  emit()

  void (async () => {
    try {
      const outcomes = await uploadToWorkspace(u.kind, u.containerId, u.files, {
        folderPrefix: u.folderPrefix,
        profile: u.profile,
        patienceMs: 3 * 60 * 60 * 1000,
        onSending: (label, sent, total) => {
          progress.set(label, total ? sent / total : 1)
          let s = 0
          for (const [k, w] of share) s += (progress.get(k) ?? 0) * w
          patch(id, { sent: Math.min(1, s) })
        },
        onStored: (batchId) => {
          // The files sent together are all stored once their batch exists.
          if (share.has(TOGETHER)) progress.set(TOGETHER, 1)
          patch(id, (j) => ({ batchIds: [...j.batchIds, batchId], sent: share.size === 1 ? 1 : j.sent }))
        },
        onProgress: (done, total) => patch(id, (j) => ({ done, total: Math.max(total, j.total) })),
      })
      const failed = outcomes.filter((o) => o.status === 'failed').length
      finish(id, {
        state: 'done', sent: 1, outcomes, total: outcomes.length, done: outcomes.length,
        indexed: outcomes.filter((o) => o.status === 'indexed').length,
        duplicates: outcomes.filter((o) => o.status === 'duplicate').length, failedFiles: failed,
      })
      u.onDone?.(outcomes)
    } catch (err) {
      finish(id, { state: 'failed', error: err instanceof Error ? err.message : 'The upload failed.' })
    }
  })()
  return id
}

const hrefOf = (b: RecentBatch): string | undefined =>
  b.container_kind === 'project' && b.container_id ? `/projects/${b.container_id}`
    : b.container_kind === 'library' ? '/library'
    : b.matter_id ? `/matters/${b.matter_id}` : undefined

let resumed = false

/**
 * After a reload, uploads the server is still reading come back into the tray. A batch whose files arrived but which
 * was never started (the page closed in between) is started now: that is what the person asked for.
 */
export async function resumeServerUploads(): Promise<void> {
  if (resumed) return
  resumed = true
  let batches: RecentBatch[] = []
  try {
    batches = (await apiFetch<{ batches: RecentBatch[] }>('/api/uploads/batches?limit=15')).batches
  } catch {
    return
  }
  const known = new Set(jobs.flatMap((j) => j.batchIds))
  const recent = Date.now() - 12 * 60 * 60 * 1000
  for (const b of batches) {
    if (known.has(b.batch_id) || !['pending', 'queued', 'running'].includes(b.status) || Date.parse(b.created_at) < recent) continue
    const id = newId()
    jobs = [...jobs, {
      id, title: b.workspace_title || b.matter_title || 'Your upload', href: hrefOf(b), total: b.total_files,
      done: (b.indexed ?? 0) + (b.duplicates ?? 0) + (b.failed ?? 0), sent: 1, bytes: 0, state: 'active',
      startedAt: Date.parse(b.created_at), resumed: true, batchIds: [b.batch_id],
    }]
    emit()
    void (async () => {
      try {
        if (b.status === 'pending') await retryBatch(b.batch_id)
        const last = await watchBatch(b.batch_id, (p) => patch(id, { done: p.done, total: Math.max(p.total, 1) }))
        finish(id, { state: last.status === 'failed' ? 'failed' : 'done', indexed: last.indexed, duplicates: last.duplicates, failedFiles: last.failed,
          error: last.status === 'failed' ? 'The server could not read these files.' : undefined })
      } catch (err) {
        finish(id, { state: 'failed', error: err instanceof Error ? err.message : 'Lost track of this upload.' })
      }
    })()
  }
}
