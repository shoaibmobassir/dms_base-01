import { useQuery } from '@tanstack/react-query'
import { useApp } from '@/context/AppContext'
import { apiFetch, qs } from './client'

// ── Types (mirror app/api/routers/auth_router.py and keys.py) ────────────────

export type SignInConfig = {
  /** Whether the email (or address) points to an organization at all. */
  known: boolean
  auth_enabled: boolean
  oidc_enabled: boolean
  password_enabled: boolean
  mfa_required: boolean
  api_key_login: boolean
  firm: { name: string; slug: string } | null
}

export type PasswordStep =
  | { signed_in: true; member_id: string; next: string; recovery_codes: string[] }
  | { signed_in: false; code_required: true; challenge: string; enroll: { secret: string; uri: string } | null
      /** "email": the code was emailed (to sent_to); "totp": it comes from the authenticator app. */
      method?: 'totp' | 'email'; sent_to?: string | null; notice?: string | null }

export type SignedIn = { signed_in: true; member_id: string; next: string; recovery_codes: string[] }

export type MySession = {
  session_ref: string
  amr: 'sso' | 'pwd' | 'pwd+otp'
  created_at: string
  last_seen_at: string
  expires_at: string
  ip: string | null
  user_agent: string | null
  current: boolean
}

export type MfaStatus = { authenticator: boolean; since: string | null; recovery_codes_left: number; has_password: boolean }

export type KeyScope = 'full' | 'read' | 'mcp' | 'context' | 'sync'

export type ApiKey = {
  key_id: string
  member_id: string
  holder_name: string
  label: string
  kind: 'person' | 'service'
  scopes: KeyScope[]
  prefix: string | null
  created_at: string
  created_by: string | null
  expires_at: string | null
  revoked_at: string | null
  last_used_at: string | null
  expired: boolean
  is_service: boolean
}

/** A key as it is made: the only time its secret is ever shown. */
export type NewKey = { key_id: string; secret: string; label: string; scopes: KeyScope[]; expires_at: string | null; member_id: string }

export type FirmProvider = { issuer: string; client_id: string; scopes: string; updated_by: string | null; updated_at: string }

// ── Sign-in (before anyone is known) ─────────────────────────────────────────

export const fetchSignInConfig = (params: { firm?: string | null; email?: string | null } = {}) =>
  apiFetch<SignInConfig>(`/api/auth/config${qs({ firm: params.firm, email: params.email })}`)

export const signInWithPassword = (body: { email: string; password: string; firm?: string | null; next?: string }) =>
  apiFetch<PasswordStep>('/api/auth/password', { method: 'POST', body: JSON.stringify(body) })

export const sendCode = (challenge: string, code: string) =>
  apiFetch<SignedIn>('/api/auth/password/code', { method: 'POST', body: JSON.stringify({ challenge, code }) })

export const forgotPassword = (email: string, firm?: string | null) =>
  apiFetch<{ sent: string; method?: 'code' | 'link'; challenge?: string }>('/api/auth/password/forgot', { method: 'POST', body: JSON.stringify({ email, firm }) })

/** A new password, with the code emailed after "Forgot your password?". */
export const resetPasswordWithCode = (challenge: string, code: string, password: string) =>
  apiFetch<{ member_id: string; purpose: 'reset' }>('/api/auth/password/reset', { method: 'POST', body: JSON.stringify({ challenge, code, password }) })

/** The link in the emailed sign-in code's message came back with a Supabase access token. */
export const signInWithEmailLink = (challenge: string, access_token: string) =>
  apiFetch<SignedIn>('/api/auth/password/email-link', { method: 'POST', body: JSON.stringify({ challenge, access_token }) })

export const setPasswordWithLink = (token: string, password: string) =>
  apiFetch<{ member_id: string; purpose: 'invite' | 'reset' }>('/api/auth/password/set', {
    method: 'POST',
    body: JSON.stringify({ token, password }),
  })

// ── The signed-in person ─────────────────────────────────────────────────────

function useScoped<T>(key: unknown[], fn: () => Promise<T>, enabled = true) {
  const { identityKey } = useApp()
  return useQuery({ queryKey: [identityKey, ...key], queryFn: fn, enabled: enabled && identityKey !== null, retry: false })
}

export const useMySessions = (enabled = true) =>
  useScoped(['auth-sessions'], () => apiFetch<{ items: MySession[] }>('/api/auth/sessions').then((r) => r.items), enabled)

export const endMySession = (ref: string) => apiFetch(`/api/auth/sessions/${encodeURIComponent(ref)}`, { method: 'DELETE' })

export const useMyMfa = (enabled = true) => useScoped(['auth-mfa'], () => apiFetch<MfaStatus>('/api/auth/mfa'), enabled)

export const renewRecoveryCodes = () =>
  apiFetch<{ recovery_codes: string[] }>('/api/auth/mfa/recovery-codes', { method: 'POST' }).then((r) => r.recovery_codes)

export const changePassword = (current: string, next: string) =>
  apiFetch('/api/auth/password/change', { method: 'POST', body: JSON.stringify({ current, new: next }) })

// ── Keys ─────────────────────────────────────────────────────────────────────

export const useMyKeys = () => useScoped(['keys-mine'], () => apiFetch<{ items: ApiKey[] }>('/api/keys').then((r) => r.items))

export const useAllKeys = (includeRevoked: boolean, enabled = true) =>
  useScoped(
    ['keys-all', includeRevoked],
    () => apiFetch<{ items: ApiKey[] }>(`/api/keys/all${qs({ include_revoked: includeRevoked ? 'true' : undefined })}`).then((r) => r.items),
    enabled,
  )

export const createMyKey = (body: { label: string; scopes: KeyScope[]; expires_in_days: number | null }) =>
  apiFetch<NewKey>('/api/keys', { method: 'POST', body: JSON.stringify(body) })

export const createServiceAccount = (body: { purpose: 'sync'; name?: string; expires_in_days?: number | null }) =>
  apiFetch<NewKey>('/api/keys/service-accounts', { method: 'POST', body: JSON.stringify(body) })

export const revokeKey = (keyId: string) => apiFetch(`/api/keys/${encodeURIComponent(keyId)}`, { method: 'DELETE' })

export const rotateKey = (keyId: string) => apiFetch<NewKey>(`/api/keys/${encodeURIComponent(keyId)}/rotate`, { method: 'POST' })

// ── Administrators ───────────────────────────────────────────────────────────

export const useFirmProvider = (enabled = true) =>
  useScoped(
    ['sign-in-provider'],
    () => apiFetch<{ provider: FirmProvider | null; redirect_uri: string }>('/api/admin/sign-in/provider'),
    enabled,
  )

export const saveFirmProvider = (body: { issuer: string; client_id: string; client_secret?: string; scopes: string }) =>
  apiFetch<{ provider: FirmProvider }>('/api/admin/sign-in/provider', { method: 'PUT', body: JSON.stringify(body) })

export const removeFirmProvider = () => apiFetch('/api/admin/sign-in/provider', { method: 'DELETE' })

export const sendPasswordLink = (memberId: string) =>
  apiFetch<{ emailed: boolean; link?: string; expires_in_days: number }>(
    `/api/auth/members/${encodeURIComponent(memberId)}/password-invite`,
    { method: 'POST' },
  )

export const clearAuthenticator = (memberId: string) =>
  apiFetch(`/api/auth/members/${encodeURIComponent(memberId)}/mfa`, { method: 'DELETE' })

export const endAllSessions = (memberId: string) =>
  apiFetch<{ revoked: number }>(`/api/auth/members/${encodeURIComponent(memberId)}/revoke-sessions`, { method: 'POST' })

export const setTeamRoles = (teamId: string, roles: string[]) =>
  apiFetch<{ team_id: string; roles: string[] }>(`/api/admin/teams/${encodeURIComponent(teamId)}/roles`, {
    method: 'PUT',
    body: JSON.stringify({ roles }),
  })

export const SCOPE_WORDS: Record<KeyScope, string> = {
  full: 'Everything you may do',
  read: 'Read only',
  mcp: 'AI client only',
  context: 'AI agent (context API)',
  sync: 'Practice-system sync',
}

export const SIGN_IN_WORDS: Record<MySession['amr'], string> = {
  sso: 'Single sign-on',
  pwd: 'Password',
  'pwd+otp': 'Password and code',
}

// ── The organization and each person's sign-in (plan 26) ─────────────────────

export type Organization = {
  firm: { firm_id: string; name: string; slug: string; status: string; created_at: string }
  profile: { name?: string; descriptor?: string | null; office?: string | null }
  domains: string[]
  sign_in: { sso: boolean; sso_issuer: string | null; sso_is_firms_own: boolean; password: boolean; require_code: boolean; idle_minutes: number }
  counts: { people: number; active: number; service_accounts: number; signed_in_24h: number; live_keys: number }
}

export const useOrganization = (enabled = true) =>
  useScoped(['organization'], () => apiFetch<Organization>('/api/admin/organization'), enabled)

export const saveOrganizationProfile = (body: { name: string; descriptor: string | null; office: string | null }) =>
  apiFetch('/api/admin/organization', { method: 'PUT', body: JSON.stringify(body) })

export type PersonSignIn = {
  member_id: string
  name: string
  email: string | null
  active: boolean
  is_service: boolean
  password: { set: boolean; set_at: string | null; locked_until: string | null; failed_attempts: number }
  authenticator: { set_up: boolean; since: string | null; recovery_codes_left: number }
  sso: { issuer: string; email_at_link: string | null; linked_at: string; last_seen_at: string }[]
  sessions: { live: number; last_sign_in: string | null }
  keys: { live: number }
  pending_link: { purpose: 'invite' | 'reset'; expires_at: string } | null
}

export const usePersonSignIn = (memberId: string, enabled = true) =>
  useScoped(['person-sign-in', memberId], () => apiFetch<PersonSignIn>(`/api/admin/users/${encodeURIComponent(memberId)}/sign-in`), enabled && !!memberId)
