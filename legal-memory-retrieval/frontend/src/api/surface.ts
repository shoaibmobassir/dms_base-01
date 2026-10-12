import { useSystemInfo } from './resources'

/** Which parts of the product this deployment serves (server: app/api/surface.py). */
export type Surface = {
  ask: boolean
  assistant: boolean
  ai_review: boolean
  research: boolean
  word_editor: boolean
  projects: boolean
  knowledge: boolean
  mail_sync: boolean
  workbench: boolean
}

export type Feature = keyof Surface

// Until the server answers, show only what every build has, so a switched-off screen never flashes.
export const MVP_SURFACE: Surface = {
  ask: true,
  assistant: false,
  ai_review: false,
  research: false,
  word_editor: false,
  projects: false,
  knowledge: false,
  mail_sync: false,
  workbench: true,
}

export function useSurface(): Surface {
  const info = useSystemInfo()
  return { ...MVP_SURFACE, ...(info.data?.surface ?? {}) }
}

/** Keep the entries whose feature (if any) is switched on. */
export function onSurface<T extends { feature?: Feature }>(items: T[], surface: Surface): T[] {
  return items.filter((it) => !it.feature || surface[it.feature])
}
