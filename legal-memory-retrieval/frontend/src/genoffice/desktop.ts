/**
 * GenOffice's Docs editor talks to its host only through `window.desktop` (DesktopApi). On the desktop that is
 * Electron; here it is Precentis: the document comes from the DMS and every save is a version (host.ts), the model
 * is the firm's, reached through the Precentis server (ai.ts), and anything that only makes sense on a desktop
 * (Zotero, the CLI, printers, other tabs, local folders) is switched off. Implementing the interface means the
 * compiler names every method the editor can call.
 */
import type {
  AiSettings,
  AiStreamChunk,
  DesktopApi,
  OpenDocxResult,
} from "../../vendor/genoffice/apps/docs/src/shared/ipc";
import { AI_PROVIDERS } from "@genoffice/ai-provider/browser";
import { DEFAULT_AI_PANEL_PREFS, type AiPanelPrefs } from "@genoffice/ui/ai-panel-prefs";
import { aiChat, aiStream, cancelAiStream, onAiChunk, endpoint } from "./ai";
import { SCHEME, type EditorHost } from "./host";
import { pickVersion } from "./pick-version";

const noop = () => {};
const unsubscribe = () => noop;
const DESKTOP_ONLY = "Not available in the browser editor.";

async function sha256(bytes: ArrayBuffer): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

function download(name: string, data: BlobPart, type: string): void {
  const url = URL.createObjectURL(new Blob([data], { type }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

function pickFile(accept: string): Promise<File | null> {
  return new Promise((resolve) => {
    const input = Object.assign(document.createElement("input"), { type: "file", accept });
    input.onchange = () => resolve(input.files?.[0] ?? null);
    input.oncancel = () => resolve(null);
    input.click();
  });
}

function base64Of(buffer: ArrayBuffer): string {
  let s = "";
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

/** The editor's AI settings: the firm's model through the Precentis server, never a key in the browser. */
export function precentisAiSettings(documentId: string, model: string): AiSettings {
  const providers = {} as AiSettings["providers"];
  for (const meta of AI_PROVIDERS) {
    providers[meta.id] = { apiKey: "", model: meta.defaultModel, baseUrl: meta.needsBaseUrl ? "" : undefined,
                           cliPath: meta.needsCliPath ? "" : undefined };
  }
  providers.custom = { apiKey: "", model, baseUrl: endpoint(documentId) };
  return { provider: "custom", providers, gskToolsEnabled: false } as AiSettings;
}

export function createPrecentisDesktop(host: EditorHost, opts: { authorName: string; aiModel: string; lang?: "en" }): DesktopApi {
  let pending: OpenDocxResult | null | undefined;
  let lastDraft = "";
  let panelPrefs: AiPanelPrefs = { ...DEFAULT_AI_PANEL_PREFS };
  const settings = precentisAiSettings(host.documentId, opts.aiModel);

  async function opened(): Promise<OpenDocxResult> {
    const s = host.state;
    if (!s) return null;
    return {
      path: host.path,
      name: s.model.title?.endsWith(".docx") ? s.model.title : `${s.model.title ?? s.documentId}.docx`,
      dataUrl: URL.createObjectURL(new Blob([s.bytes], { type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" })),
      hash: await sha256(s.bytes),
      recovered: s.fromDraft,
    };
  }

  const api: DesktopApi = {
    // -- appearance and identity --------------------------------------------------------------------------------
    getLanguage: async () => opts.lang ?? "en",
    getSystemLocale: async () => navigator.language || "en-GB",
    onLanguageChanged: unsubscribe,
    getTheme: async () => "light",
    onThemeChanged: unsubscribe,
    getDocumentTheme: async () => "follow",
    onDocumentThemeChanged: unsubscribe,
    // Drafts keep unsaved work; a version is made only when the lawyer saves.
    getAutoSaveDefault: async () => ({ on: true, updatedAt: 1 }),
    onAutoSaveDefaultChanged: unsubscribe,
    getAuthorName: async () => opts.authorName,
    onAuthorNameChanged: unsubscribe,
    getAiPanelPrefs: async () => panelPrefs,
    setAiPanelPrefs: async (patch) => (panelPrefs = { ...panelPrefs, ...patch }),
    onAiPanelPrefsChanged: unsubscribe,
    onChromePressed: unsubscribe,

    // -- Zotero, MCP, CLI, tabs, menus: desktop only --------------------------------------------------------------
    zoteroCommand: async () => ({ ok: false, error: DESKTOP_ONLY }) as never,
    onZoteroRequest: unsubscribe,
    respondToZotero: noop,
    onMcpCommand: unsubscribe,
    reportMcpResult: noop,
    signalMcpReady: noop,
    runCli: async () => ({ ok: false, code: -1, stdout: "", stderr: DESKTOP_ONLY }),
    skillsList: async () => [],
    skillText: async () => "",
    openNewTab: async () => undefined,
    openSourcePath: async () => undefined,
    listDocsTabs: async () => [],
    focusDocsTab: async () => undefined,
    onMenuCommand: unsubscribe,
    reportViewMenuState: noop,
    onTeardown: unsubscribe,
    getPathForFile: (file) => file.name,

    // -- opening ----------------------------------------------------------------------------------------------------
    // One page edits the one DMS document it was opened for; other files are opened from Precentis.
    // "Open" and Review → Compare ask for another document: an earlier DMS version of this one, or a local file
    openDocx: async () => {
      const s = host.state;
      if (!s) return null;
      const title = s.model.title ?? s.documentId;
      const chosen = await pickVersion(host.documentId, s.model.base_version_id, title);
      if (chosen !== "file") return chosen;
      const file = await pickFile(".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document");
      if (!file) return null;
      return { path: `local:${file.name}`, name: file.name, dataUrl: URL.createObjectURL(file), hash: await sha256(await file.arrayBuffer()) };
    },
    openDocxPath: async (path) => (path === host.path ? opened() : null),
    confirmDocumentReplace: async () => false,
    openDocxDecrypt: async () => ({ ok: false, reason: "unsupported" }),
    convertAltChunkHtml: async () => null,
    consumePendingOpenDocx: async () => {
      if (pending === undefined) pending = await opened();
      const out = pending;
      pending = null;
      return out;
    },
    consumeNewBlankDoc: async () => false,
    consumeAiDocContent: async () => null,
    consumeHeadlessExport: async () => null,
    headlessExportDone: noop,
    createDocument: async () => ({ ok: false, error: "New documents are created in Precentis." }),
    onOpenDocx: unsubscribe,
    onRenamedDocx: unsubscribe,

    // -- protection -------------------------------------------------------------------------------------------------
    setDocPassword: async () => ({ ok: false }),
    docPasswordIntentRevision: async () => 0,
    discardDocPasswordIntents: async () => ({ ok: true }),

    // -- saving: drafts while working, a version on Save ----------------------------------------------------------
    saveDocx: async (path, data, auto) => {
      if (!path.startsWith(SCHEME)) return { ok: false, error: "Only the open document is saved here." };
      if (!auto) return host.save(data);
      // AutoSave keeps a draft, not a version. Reported as "deferred to a manual save", so the editor stays dirty
      // and Save stays on; a plain ok would mark the document saved and the lawyer could never make the version.
      // an unchanged document (AutoSave also runs on every blur) is not uploaded again
      const hash = await sha256(data);
      const drafted = hash === lastDraft ? { ok: true } : await host.draft(data);
      if (drafted.ok) lastDraft = hash;
      return drafted.ok ? { ok: false, reason: "external-modified" as const } : drafted;
    },
    writeRecoveryCopy: async (_path, data) => ({ ok: (await host.draft(data)).ok }),
    saveDocxAs: async (defaultName, data) => {
      download(defaultName.endsWith(".docx") ? defaultName : `${defaultName}.docx`, data,
               "application/vnd.openxmlformats-officedocument.wordprocessingml.document");
      return { ok: true };
    },
    saveDocxNew: async (_name, data) => host.save(data),
    saveDocxTo: async () => ({ ok: false, error: DESKTOP_ONLY }),
    onCloseCheck: unsubscribe,
    reportCloseCheck: (state) => host.dirty(state.dirty),
    onCloseSaveRequest: unsubscribe,
    reportCloseSaveResult: noop,
    getRecentFiles: async () => [],

    // -- spelling: the browser's own checker --------------------------------------------------------------------
    respellKick: async () => undefined,
    spellDiag: noop,
    armContextMenu: noop,
    claimContextMenu: noop,
    onContextMenuRequest: unsubscribe,
    spellAddWord: async () => false,
    spellIgnoreWord: async () => false,
    spellReplace: async () => undefined,
    spellLanguages: async () => ({ active: [], available: [] }),
    spellSetLanguages: async () => ({ active: [], available: [] }),

    // -- pictures, merge, fonts -------------------------------------------------------------------------------------
    pickImage: async () => {
      const file = await pickFile("image/png,image/jpeg,image/gif");
      if (!file) return null;
      return { base64: base64Of(await file.arrayBuffer()), mime: file.type as "image/png" | "image/jpeg" | "image/gif", name: file.name };
    },
    fetchImage: async () => null,
    saveImageAs: async (src) => {
      const blob = await (await fetch(src)).blob();
      download("picture", blob, blob.type);
      return { ok: true };
    },
    onViewImage: unsubscribe,
    copyImageToClipboard: async () => false,
    pickMergeDataSource: async () => null,
    writeMergeOutput: async (request) => {
      for (const f of request.files) download(f.name, f.data, "application/vnd.openxmlformats-officedocument.wordprocessingml.document");
      return { ok: true, count: request.files.length };
    },
    fontMetrics: async () => null,
    fontAliases: async () => ({}),

    // -- printing and export ----------------------------------------------------------------------------------------
    print: async () => {
      window.print();
      return { ok: true };
    },
    listPrinters: async () => [],
    exportPdf: async () => {
      window.print(); // the browser's "Save as PDF"; a server-rendered PDF comes with the DMS export
      return { ok: true };
    },
    exportHtml: async (name, html) => {
      download(`${name}.html`, html, "text/html");
      return { ok: true };
    },
    exportMarkdown: async (name, markdown) => {
      download(`${name}.md`, markdown, "text/markdown");
      return { ok: true };
    },
    printPdfBuffer: async () => ({ ok: false, error: DESKTOP_ONLY }),
    saveMergedPdf: async () => ({ ok: false, error: DESKTOP_ONLY }),
    pickExportImagesTarget: async () => null,
    takeExportPdf: async () => ({ ok: false, error: DESKTOP_ONLY }),
    writeExportImage: async () => ({ ok: false, error: DESKTOP_ONLY }),

    // -- AI: the firm's model through the Precentis server -------------------------------------------------------
    getAiSettings: async () => settings,
    setAiSettings: async () => undefined,       // the firm chooses the model, not the editor
    onAiSettingsChanged: unsubscribe,
    openAiModelSettings: async () => undefined,
    openSkillsSettings: async () => undefined,
    aiChat: (request) => aiChat(host.documentId, request),
    aiStream: (request) => aiStream(host.documentId, request),
    aiStreamCancel: async (requestId) => cancelAiStream(requestId),
    onAiStream: (handler: (chunk: AiStreamChunk) => void) => onAiChunk(handler),
    aiGskStatus: async () => ({ loggedIn: false }) as never,
    aiGskLogin: async () => undefined,
    webSearch: async () => ({ results: [], method: "error", error: "Web search follows the firm's research settings." }),
    imageSearch: async () => ({ images: [], method: "error", error: "Image search is off." }),
    analyzeMedia: async () => ({ error: "Not available." }),
    aiGenerateImage: async () => ({ error: "Image generation is off." }),

    // -- attachments and the knowledge base -------------------------------------------------------------------------
    pickAttachments: async () => null,
    addAttachmentPaths: async () => ({ accepted: [], rejected: [DESKTOP_ONLY] }),
    addPastedImage: async () => ({ accepted: [], rejected: [DESKTOP_ONLY] }),
    readAttachment: async () => ({ ok: false, error: DESKTOP_ONLY }),
    readAttachmentImage: async () => ({ ok: false, error: DESKTOP_ONLY }),
    kbList: async () => [],
    kbSearch: async () => [],
    kbRead: async () => ({ text: "", totalChars: 0, offset: 0 }),
  };
  return api;
}
