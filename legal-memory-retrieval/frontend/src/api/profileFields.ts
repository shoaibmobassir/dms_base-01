import { useQuery } from '@tanstack/react-query'
import { useApp } from '@/context/AppContext'
import { apiFetch } from './client'

// Profile fields (server: app/firm/profile_fields.py): what a firm records about a matter, a document or a client.

export type ProfileScope = 'matter' | 'document' | 'client'
export type ProfileKind = 'text' | 'long_text' | 'number' | 'money' | 'date' | 'yes_no' | 'choice' | 'multi_choice' | 'person' | 'list'
export type ProfileValue = string | number | boolean | string[] | null

export type ProfileField = {
  scope: ProfileScope
  field_key: string
  label: string
  help: string
  kind: ProfileKind
  lookup_list_key: string | null
  section: string
  required: boolean
  /** Matter types this field applies to; empty = every matter. */
  applies_to: string[]
  show_in_list: boolean
  is_system: boolean
  active: boolean
  sort_order: number
}

/** A field with the record's value and the words to show for it (list labels and names resolved). */
export type ProfileEntry = ProfileField & { value: ProfileValue; display: ProfileValue }
export type ProfileSection = { section: string; fields: ProfileEntry[] }

export const KIND_LABELS: Record<ProfileKind, string> = {
  text: 'Short text',
  long_text: 'Long text',
  number: 'Number',
  money: 'Amount of money',
  date: 'Date',
  yes_no: 'Yes / no',
  choice: 'Pick one from a list',
  multi_choice: 'Pick several from a list',
  person: 'Someone in the firm',
  list: 'List of names',
}

export function useProfileFields(scope: ProfileScope, includeInactive = false) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'profile-fields', scope, includeInactive],
    queryFn: () =>
      apiFetch<{ items: ProfileField[] }>(`/api/profile-fields?scope=${scope}${includeInactive ? '&include_inactive=true' : ''}`).then((r) => r.items),
    enabled: identityKey !== null,
    staleTime: 60_000,
  })
}

const base = (scope: ProfileScope) => `/api/profile-fields/${scope}`

export const createProfileField = (
  scope: ProfileScope,
  body: { label: string; kind: ProfileKind; lookup_list_key?: string | null; section?: string; help?: string; required?: boolean },
) => apiFetch<ProfileField>(base(scope), { method: 'POST', body: JSON.stringify(body) })

export const patchProfileField = (
  scope: ProfileScope,
  key: string,
  changes: Partial<Pick<ProfileField, 'label' | 'help' | 'section' | 'required' | 'show_in_list' | 'active' | 'applies_to'>>,
) => apiFetch<ProfileField>(`${base(scope)}/${encodeURIComponent(key)}`, { method: 'PATCH', body: JSON.stringify(changes) })

export const deleteProfileField = (scope: ProfileScope, key: string) =>
  apiFetch<void>(`${base(scope)}/${encodeURIComponent(key)}`, { method: 'DELETE' })

export const reorderProfileFields = (scope: ProfileScope, keys: string[]) =>
  apiFetch<{ items: ProfileField[] }>(`${base(scope)}/order`, { method: 'PUT', body: JSON.stringify({ field_keys: keys }) })
