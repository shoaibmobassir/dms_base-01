// Caller identity. With AUTH_ENABLED=true the API needs X-Api-Key; in local dev
// (auth off) it trusts X-Member-Id so the persona switcher can demo the ethical wall.
// The Word pane (plan 38, phase 6) carries its own session as a bearer token instead of a cookie.
type Identity = { apiKey: string | null; memberId: string | null; bearer?: string | null }

const identity: Identity = { apiKey: null, memberId: null, bearer: null }

/** The member named in local development without sign-in (the persona switcher); null with real sign-in. */
export function devMemberId(): string | null {
  return identity.bearer || identity.apiKey ? null : identity.memberId
}

export function setIdentity(next: Partial<Identity>) {
  Object.assign(identity, next)
}

function cookie(name: string): string | null {
  const match = document.cookie.split('; ').find((c) => c.startsWith(`${name}=`))
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null
}

/**
 * Identity headers for a request. With firm sign-in the session travels in an
 * HttpOnly cookie the browser sends itself; we only echo the CSRF token.
 */
export function authHeaders(): Record<string, string> {
  const headers: Record<string, string> = {}
  const csrf = cookie('precentis_csrf')
  if (csrf) headers['X-CSRF-Token'] = csrf
  if (identity.bearer) headers['Authorization'] = `Bearer ${identity.bearer}`
  else if (identity.apiKey) headers['X-Api-Key'] = identity.apiKey
  else if (identity.memberId) headers['X-Member-Id'] = identity.memberId
  return headers
}

/** Fired when the API says the caller is no longer signed in (session expired or revoked). */
export const UNAUTHORIZED_EVENT = 'precentis:unauthorized'

/** Fired after any successful change, so what counts things for the person (bell, Updates, Home) refreshes. */
export const CHANGED_EVENT = 'precentis:changed'

export class ApiError extends Error {
  status: number
  body: string

  constructor(status: number, body: string) {
    super(ApiError.describe(status, body))
    this.status = status
    this.body = body
  }

  static describe(status: number, body: string) {
    try {
      const detail = (JSON.parse(body) as { detail?: unknown }).detail
      if (typeof detail === 'string') return `${detail} (HTTP ${status})`
      const message = detail && typeof detail === 'object' ? (detail as { message?: unknown }).message : null
      if (typeof message === 'string') return `${message} (HTTP ${status})`
    } catch {
      // not JSON
    }
    return `Request failed (HTTP ${status})`
  }
}

// ── Confirm it is you (plan 38, R8.3) ───────────────────────────────────────
// A sensitive action answers 403 {detail: {code: "step_up_required"}} when the session has not proved who it is
// recently. This client asks the person once (the handler registered by <StepUpPrompt>) and sends the same request
// again, so no screen handles it itself. Requests that hit it at the same moment share one prompt.

export type StepUpDetail = { code: 'step_up_required'; message: string; methods: string[]; minutes: number }
type StepUpHandler = (detail: StepUpDetail) => Promise<boolean>
let stepUpHandler: StepUpHandler | null = null
let pendingStepUp: Promise<boolean> | null = null

export function setStepUpHandler(handler: StepUpHandler | null) {
  stepUpHandler = handler
}

export function stepUpDetail(status: number, body: string): StepUpDetail | null {
  if (status !== 403) return null
  try {
    const detail = (JSON.parse(body) as { detail?: { code?: string } }).detail
    return detail && typeof detail === 'object' && detail.code === 'step_up_required' ? (detail as StepUpDetail) : null
  } catch {
    return null
  }
}

async function confirmIdentity(detail: StepUpDetail): Promise<boolean> {
  if (!stepUpHandler) return false
  if (!pendingStepUp) pendingStepUp = stepUpHandler(detail).finally(() => { pendingStepUp = null })
  return pendingStepUp
}

/** fetch with the caller's identity; after a step-up prompt the same request is sent once more. */
async function send(path: string, build: () => RequestInit): Promise<Response> {
  let res = await fetch(path, build())
  if (res.status === 403) {
    const body = await res.clone().text()
    const detail = stepUpDetail(res.status, body)
    if (detail && (await confirmIdentity(detail))) res = await fetch(path, build())  // fresh CSRF header too
  }
  return res
}

// ── Signed out in one tab, signed out in all ─────────────────────────────────
const AUTH_CHANNEL = 'precentis-auth'
let channel: BroadcastChannel | null = null
try {
  channel = typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel(AUTH_CHANNEL) : null
  channel?.addEventListener('message', (e: MessageEvent) => {
    if ((e.data as { type?: string } | null)?.type === 'signed-out') window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
  })
} catch {
  channel = null
}

/** Tell the other tabs of this browser that the session ended (sign-out, or a 401 seen here). */
export function announceSignedOut() {
  try {
    channel?.postMessage({ type: 'signed-out' })
  } catch {
    // the channel is a convenience; the next request in another tab gets its own 401
  }
}

export async function apiFetch<T = unknown>(path: string, options: RequestInit = {}): Promise<T> {
  const build = (): RequestInit => {
    const headers = new Headers(options.headers || {})
    if (!headers.has('Content-Type') && options.body && !(options.body instanceof FormData)) {
      headers.set('Content-Type', 'application/json')
    }
    for (const [k, v] of Object.entries(authHeaders())) headers.set(k, v)
    return { ...options, headers, credentials: 'same-origin' }
  }

  const res = await send(path, build)
  if (!res.ok) {
    if (res.status === 401) {
      announceSignedOut()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    }
    throw new ApiError(res.status, await res.text())
  }
  if ((options.method ?? 'GET').toUpperCase() !== 'GET' && !path.startsWith('/api/me/feed/seen')) {
    window.dispatchEvent(new Event(CHANGED_EVENT))
  }
  if (res.status === 204) return undefined as T
  const text = await res.text()
  if (!text) return undefined as T
  return JSON.parse(text) as T
}

export function qs(params: Record<string, string | number | undefined | null>) {
  const search = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') search.set(k, String(v))
  }
  const s = search.toString()
  return s ? `?${s}` : ''
}

/** Save a file the API serves (it needs the caller's identity, so a plain link would not work). */
export async function downloadFile(path: string, fallbackName: string): Promise<void> {
  const res = await send(path, () => ({ headers: authHeaders(), credentials: 'same-origin' }))
  if (!res.ok) {
    if (res.status === 401) {
      announceSignedOut()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    }
    throw new ApiError(res.status, await res.text())
  }
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(res.headers.get('Content-Disposition') ?? '')?.[1]
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = encoded ? decodeURIComponent(encoded) : fallbackName
  a.click()
  URL.revokeObjectURL(url)
}
