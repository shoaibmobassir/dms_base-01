import { useSystemInfo } from './resources'

/** Which parts of the product this deployment serves (server: app/api/surface.py). */
export type Surface = {
  ask: boolean
  assistant: boolean
  ai_review: boolean
  research: boolean
  word_editor: boolean
  /** the Word editor is on (always GenOffice's Docs editor, src/genoffice); the same as word_editor */
  genoffice_editor: boolean
  projects: boolean
  knowledge: boolean
  mcp: boolean
  context_api: boolean
  agent_protocol: boolean
  agent_oauth: boolean
  agent_oauth_desktop: boolean
  workbench: boolean
  matter_ops: boolean
  ops_ai: boolean
  ops_assistant: boolean
}

export type Feature = keyof Surface

// Until the server answers, show only what every build has, so a switched-off screen never flashes.
export const MVP_SURFACE: Surface = {
  ask: true,
  assistant: false,
  ai_review: false,
  research: false,
  word_editor: false,
  genoffice_editor: false,
  projects: false,
  knowledge: false,
  mcp: false,
  context_api: true,
  agent_protocol: true,
  agent_oauth: false,
  agent_oauth_desktop: false,
  workbench: true,
  matter_ops: false,
  ops_ai: false,
  ops_assistant: false,
}

export function useSurface(): Surface {
  const info = useSystemInfo()
  return { ...MVP_SURFACE, ...(info.data?.surface ?? {}) }
}

/**
 * True once the server has said which features it serves (or could not be asked). Routes wait for this:
 * deciding them on the placeholder surface would bounce a direct link to a switched-on screen (the Assistant,
 * the editor) back to Home before the answer arrives.
 */
export function useSurfaceReady(): boolean {
  const info = useSystemInfo()
  return info.isSuccess || info.isError
}

/** Keep the entries whose feature (if any) is switched on. */
export function onSurface<T extends { feature?: Feature; unless?: Feature }>(items: T[], surface: Surface): T[] {
  return items.filter((it) => (!it.feature || surface[it.feature]) && !(it.unless && surface[it.unless]))
}
