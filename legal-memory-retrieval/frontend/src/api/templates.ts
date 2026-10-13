import { useQuery } from '@tanstack/react-query'
import { useApp } from '@/context/AppContext'
import { apiFetch } from './client'

// Matter templates (server: app/firm/templates.py): the folder tree and starting values a new matter gets.

export type TemplateFolder = {
  path: string
  /** with_matter: made when the matter is created; optional: offered later. */
  creation: 'with_matter' | 'optional'
  purpose: 'documents' | 'email'
  /** Only whoever manages the matter can rename or remove it. */
  fixed: boolean
}

export type MatterTemplate = {
  template_id: string
  name: string
  description: string
  matter_types: string[]
  access_mode: 'open' | 'team' | 'restricted' | null
  default_profile: Record<string, unknown>
  is_system: boolean
  active: boolean
  folders: TemplateFolder[]
  matter_count: number
}

export type MatterTemplateState = {
  template: { template_id: string; name: string } | null
  /** Folders added to the template since this matter was made. */
  missing: string[]
  /** The template's optional folders this matter has not added. */
  optional: string[]
}

export function useMatterTemplates(matterType?: string | null, includeInactive = false) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'matter-templates', matterType ?? '', includeInactive],
    queryFn: () => {
      const q = new URLSearchParams()
      if (matterType) q.set('matter_type', matterType)
      if (includeInactive) q.set('include_inactive', 'true')
      return apiFetch<{ items: MatterTemplate[]; suggested: string | null }>(`/api/matter-templates?${q.toString()}`)
    },
    enabled: identityKey !== null,
    staleTime: 60_000,
  })
}

export function useMatterTemplateState(matterId: string, enabled = true) {
  const { identityKey } = useApp()
  return useQuery({
    queryKey: [identityKey, 'matter', matterId, 'template'],
    queryFn: () => apiFetch<MatterTemplateState>(`/api/matters/${encodeURIComponent(matterId)}/template`),
    enabled: enabled && identityKey !== null && !!matterId,
  })
}

type TemplateInput = Partial<Pick<MatterTemplate, 'name' | 'description' | 'matter_types' | 'access_mode' | 'active' | 'folders'>>

export const createTemplate = (body: TemplateInput & { name: string }) =>
  apiFetch<MatterTemplate>('/api/matter-templates', { method: 'POST', body: JSON.stringify(body) })

export const patchTemplate = (id: string, changes: TemplateInput) =>
  apiFetch<MatterTemplate>(`/api/matter-templates/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(changes) })

export const deleteTemplate = (id: string) => apiFetch<void>(`/api/matter-templates/${encodeURIComponent(id)}`, { method: 'DELETE' })

export const applyTemplate = (matterId: string, body: { template_id?: string | null; optional_folders?: string[] }) =>
  apiFetch<MatterTemplateState & { added: string[] }>(`/api/matters/${encodeURIComponent(matterId)}/template`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
