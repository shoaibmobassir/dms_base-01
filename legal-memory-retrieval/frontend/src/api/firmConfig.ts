import { useQuery } from '@tanstack/react-query'
import { useApp } from '@/context/AppContext'
import { apiFetch } from './client'

// ── Firm settings (server: app/firm/settings.py) ─────────────────────────────

export type SettingValue = boolean | number | string

export type FirmSetting = {
  key: string
  group: string
  kind: 'bool' | 'int' | 'text' | 'choice'
  label: string
  help: string
  value: SettingValue
  default: SettingValue
  changed: boolean
  choices: { value: string; label: string }[]
  minimum: number | null
  maximum: number | null
  max_length: number | null
}

export function useFirmSettings() {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'firm-settings'],
    queryFn: () => apiFetch<{ items: FirmSetting[] }>('/api/settings').then((r) => r.items),
    enabled: identityKey !== null,
  })
}

export const putSetting = (key: string, value: SettingValue) =>
  apiFetch<{ key: string; value: SettingValue }>(`/api/settings/${encodeURIComponent(key)}`, {
    method: 'PUT',
    body: JSON.stringify({ value }),
  })

export const resetSetting = (key: string) =>
  apiFetch<{ key: string; value: SettingValue }>(`/api/settings/${encodeURIComponent(key)}`, { method: 'DELETE' })

// ── Pick-lists (server: app/firm/lookups.py) ─────────────────────────────────

export type LookupValue = {
  value_key: string
  label: string
  parent_value_key: string | null
  sort_order: number
  active: boolean
  attrs: Record<string, unknown>
}

export type LookupList = {
  list_key: string
  name: string
  description: string
  is_system: boolean
  is_locked: boolean
  values: LookupValue[]
}

/** Every list. ``includeInactive`` adds retired values (the admin screen); pickers leave it off. */
export function useLookups(includeInactive = false) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'lookups', includeInactive],
    queryFn: () =>
      apiFetch<{ items: LookupList[] }>(`/api/lookups${includeInactive ? '?include_inactive=true' : ''}`).then((r) => r.items),
    enabled: identityKey !== null,
    staleTime: 60_000,
  })
}

/** The active values of one list, for a picker. */
export function useLookup(listKey: string): LookupValue[] {
  const all = useLookups()
  return all.data?.find((l) => l.list_key === listKey)?.values ?? []
}

const base = (listKey: string) => `/api/lookups/${encodeURIComponent(listKey)}`

export const createList = (body: { list_key: string; name: string; description?: string }) =>
  apiFetch<LookupList>('/api/lookups', { method: 'POST', body: JSON.stringify(body) })

export const deleteList = (listKey: string) => apiFetch<void>(base(listKey), { method: 'DELETE' })

export const addLookupValue = (listKey: string, body: { label: string; parent_value_key?: string | null }) =>
  apiFetch<LookupValue>(`${base(listKey)}/values`, { method: 'POST', body: JSON.stringify(body) })

export const patchLookupValue = (
  listKey: string,
  valueKey: string,
  changes: Partial<Pick<LookupValue, 'label' | 'active' | 'parent_value_key'>>,
) =>
  apiFetch<LookupValue>(`${base(listKey)}/values/${encodeURIComponent(valueKey)}`, {
    method: 'PATCH',
    body: JSON.stringify(changes),
  })

export const reorderLookup = (listKey: string, valueKeys: string[]) =>
  apiFetch<LookupList>(`${base(listKey)}/order`, { method: 'PUT', body: JSON.stringify({ value_keys: valueKeys }) })
