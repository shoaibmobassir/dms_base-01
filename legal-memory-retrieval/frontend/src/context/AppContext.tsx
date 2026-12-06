import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast as sonnerToast } from 'sonner'
import { announceSignedOut, ApiError, apiFetch, setIdentity, UNAUTHORIZED_EVENT } from '@/api/client'
import type { FirmProfile, Person } from '@/api/types'

const PERSONA_KEY = 'precentis.persona'
const API_KEY = 'precentis.apiKey'
const RETURN_PAGES: string[] = []

function readStore(store: 'local' | 'session', key: string): string | null {
  try {
    return (store === 'local' ? localStorage : sessionStorage).getItem(key)
  } catch {
    return null
  }
}

function writeStore(store: 'local' | 'session', key: string, value: string | null) {
  try {
    const s = store === 'local' ? localStorage : sessionStorage
    if (value === null) s.removeItem(key)
    else s.setItem(key, value)
  } catch {
    // storage unavailable (private mode) — identity lasts for this tab only
  }
}

type BootState =
  | { phase: 'loading' }
  | { phase: 'error'; message: string }
  | { phase: 'needs-key'; error?: string }  // signed out: offer firm sign-in and/or a dev API key
  | { phase: 'ready' }

export type AuthOptions = {
  oidc: boolean
  apiKey: boolean
  password: boolean
  mfaRequired: boolean
  firmSlug: string | null
  /** Sign-in is on but the firm is not known until an email is typed (several firms on this server). */
  anyFirmSignIn: boolean
}

export type AppContextValue = {
  boot: BootState
  /** Sign-in methods the server offers (when auth is on). */
  authOptions: AuthOptions
  firm: FirmProfile | null
  authEnabled: boolean
  /** The signed-in member (auth on) or the selected persona (dev). */
  me: Person | null
  /** Members offered in the dev persona switcher; empty when auth is on. */
  personas: Person[]
  /** Prefix for every query key; null until identity is known. */
  identityKey: string | null
  setPersona: (memberId: string) => void
  signIn: (apiKey: string) => Promise<void>
  /** After a password sign-in has set the session cookie: load the person and open the app. */
  adoptSession: () => Promise<void>
  signOut: () => void
  retryBoot: () => void
  /** A short message; ``action`` adds one button (e.g. "Open copy"). */
  toast: (msg: string, opts?: { action?: { label: string; onClick: () => void } }) => void
}

// Exported for the Word pane, which supplies a small value of its own (it has no app shell or persona switcher).
export const AppContext = createContext<AppContextValue | null>(null)

/** A firm's own address names it: vinvere.precentis.com → "vinvere". The service's shared addresses name none. */
export function firmFromHost(hostname: string): string | null {
  const parts = hostname.toLowerCase().split('.')
  if (parts.length < 3 || /^\d+$/.test(parts[0])) return null
  return ['app', 'www', 'api', 'staging', 'dev', 'demo'].includes(parts[0]) || parts.slice(1).join('.').endsWith('sslip.io') ? null : parts[0]
}

export function AppProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [boot, setBoot] = useState<BootState>({ phase: 'loading' })
  const [firm, setFirm] = useState<FirmProfile | null>(null)
  const [authEnabled, setAuthEnabled] = useState(false)
  const [authOptions, setAuthOptions] = useState<AuthOptions>({ oidc: false, apiKey: false, password: false, mfaRequired: false, firmSlug: null, anyFirmSignIn: false })
  const [personas, setPersonas] = useState<Person[]>([])
  const [me, setMe] = useState<Person | null>(null)
  const [identityKey, setIdentityKey] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  const toast = useCallback((msg: string, opts?: { action?: { label: string; onClick: () => void } }) => {
    sonnerToast(msg, opts?.action ? { action: opts.action } : undefined)
  }, [])

  const adoptIdentity = useCallback(async (key: string) => {
    const res = await apiFetch<{ person: Person }>('/api/people/me')
    setMe(res.person)
    setIdentityKey(key)
    setBoot({ phase: 'ready' })
  }, [])

  const signIn = useCallback(
    async (apiKey: string) => {
      setIdentity({ apiKey, memberId: null })
      try {
        await adoptIdentity(`key:${apiKey.slice(-6)}`)
        writeStore('session', API_KEY, apiKey)
      } catch (err) {
        setIdentity({ apiKey: null })
        writeStore('session', API_KEY, null)
        setBoot({
          phase: 'needs-key',
          error: err instanceof ApiError && err.status === 401 ? 'That key was not accepted.' : String(err),
        })
      }
    },
    [adoptIdentity],
  )

  useEffect(() => {
    let cancelled = false
    setBoot({ phase: 'loading' })
    void (async () => {
      try {
        // A firm can be named in the address (?firm=northgate) when several share this server.
        const firmSlug = new URLSearchParams(window.location.search).get('firm') ?? firmFromHost(window.location.hostname)
        const suffix = firmSlug ? `?firm=${encodeURIComponent(firmSlug)}` : ''
        const [config, firmProfile] = await Promise.all([
          apiFetch<{ auth_enabled: boolean; oidc_enabled: boolean; api_key_login: boolean; password_enabled?: boolean; mfa_required?: boolean; known?: boolean; deployment_sso?: boolean }>(
            `/api/auth/config${suffix}`,
          ),
          apiFetch<FirmProfile>(`/api/system/firm${suffix}`),
        ])
        if (cancelled) return
        setFirm(firmProfile)
        setAuthEnabled(config.auth_enabled)
        setAuthOptions({
          oidc: config.oidc_enabled || !!config.deployment_sso,
          apiKey: config.api_key_login,
          password: !!config.password_enabled,
          mfaRequired: !!config.mfa_required,
          firmSlug,
          anyFirmSignIn: config.auth_enabled && config.known === false,
        })

        if (config.auth_enabled) {
          // 1. An existing firm sign-in session (HttpOnly cookie).
          try {
            const session = await apiFetch<{ person: Person }>('/api/auth/session')
            if (cancelled) return
            setIdentity({ apiKey: null, memberId: null })
            setMe(session.person)
            setIdentityKey(`session:${session.person.member_id}`)
            setBoot({ phase: 'ready' })
            return
          } catch {
            // not signed in
          }
          // 2. Development only: a pasted API key.
          const saved = config.api_key_login ? readStore('session', API_KEY) : null
          if (saved) await signIn(saved)
          else {
            const failed = new URLSearchParams(window.location.search).get('signin') === 'failed'
            setBoot({ phase: 'needs-key', error: failed ? 'Sign-in did not complete. Try again or contact your administrator.' : undefined })
          }
          return
        }

        const people = (await apiFetch<{ items: Person[] }>(`/api/auth/dev-directory${suffix}`)).items
        if (cancelled) return
        setPersonas(people)
        const saved = readStore('local', PERSONA_KEY)
        const persona = people.find((p) => p.member_id === saved) ?? people[0]
        if (!persona) {
          setBoot({ phase: 'error', message: 'No members exist yet. Run scripts/ingest.py and scripts/seed_demo.py.' })
          return
        }
        // A remembered persona can have been deactivated or its firm suspended since: fall back to one that works
        // instead of leaving the page on "Connecting to the firm…".
        const order = [persona, ...people.filter((p) => p !== persona)]
        let lastErr: unknown = null
        for (const candidate of order) {
          setIdentity({ memberId: candidate.member_id, apiKey: null })
          try {
            await adoptIdentity(`member:${candidate.member_id}`)
            if (candidate !== persona) writeStore('local', PERSONA_KEY, candidate.member_id)
            return
          } catch (err) {
            lastErr = err
            if (cancelled) return
          }
        }
        throw lastErr
      } catch (err) {
        if (!cancelled) setBoot({ phase: 'error', message: err instanceof Error ? err.message : String(err) })
      }
    })()
    return () => {
      cancelled = true
    }
  }, [attempt, adoptIdentity, signIn])

  // Pages outside the SPA that send someone here to sign in and want them back afterwards. Exact paths only,
  // so ?return= cannot send anyone elsewhere.
  useEffect(() => {
    if (boot.phase !== 'ready') return
    const back = new URLSearchParams(window.location.search).get('return')
    if (back && RETURN_PAGES.includes(back)) window.location.replace(back)
  }, [boot.phase])

  const adoptSession = useCallback(async () => {
    const session = await apiFetch<{ person: Person }>('/api/auth/session')
    setIdentity({ apiKey: null, memberId: null })
    setMe(session.person)
    setIdentityKey(`session:${session.person.member_id}`)
    setBoot({ phase: 'ready' })
  }, [])

  const setPersona = useCallback(
    (memberId: string) => {
      const persona = personas.find((p) => p.member_id === memberId)
      if (!persona) return
      writeStore('local', PERSONA_KEY, memberId)
      setIdentity({ memberId })
      setMe(persona)
      setIdentityKey(`member:${memberId}`)
    },
    [personas],
  )

  const endSession = useCallback(
    (message?: string) => {
      setIdentity({ apiKey: null, memberId: null })
      writeStore('session', API_KEY, null)
      queryClient.clear()
      setMe(null)
      setIdentityKey(null)
      setBoot({ phase: 'needs-key', error: message })
    },
    [queryClient],
  )

  const signOut = useCallback(() => {
    // Revoke the server session (no-op for API-key mode), then forget local state and land on the sign-in page.
    void apiFetch('/api/auth/logout', { method: 'POST' })
      .catch(() => undefined)
      .finally(() => {
        announceSignedOut()   // every other tab of this browser signs out too
        window.history.replaceState(null, '', '/ui/login')
        endSession()
      })
  }, [endSession])

  // A 401 after sign-in means the session expired or was revoked by an administrator.
  useEffect(() => {
    if (!authEnabled || boot.phase !== 'ready') return
    const onUnauthorized = () => endSession('Your session has ended. Sign in again.')
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
  }, [authEnabled, boot.phase, endSession])

  const retryBoot = useCallback(() => setAttempt((n) => n + 1), [])

  const value = useMemo(
    () => ({
      boot,
      authOptions,
      firm,
      authEnabled,
      me,
      personas,
      identityKey,
      setPersona,
      signIn,
      signOut,
      adoptSession,
      retryBoot,
      toast,
    }),
    [boot, authOptions, firm, authEnabled, me, personas, identityKey, setPersona, signIn, signOut, adoptSession, retryBoot, toast],
  )

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>
}

export function useApp() {
  const ctx = useContext(AppContext)
  if (!ctx) throw new Error('useApp must be used within AppProvider')
  return ctx
}

export function initials(name: string) {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0])
    .join('')
    .toUpperCase()
}
