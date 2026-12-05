/**
 * The Word editor page (/ui/editor/word.html?doc=<document id>): GenOffice's Docs editor with Precentis as its host.
 * Precentis shows it in an iframe for one document; the page opens that document (taking the edit lock), installs
 * `window.desktop`, then starts the editor, which reads the document through it.
 */
import { apiFetch } from "@/api/client";
import type { HostOptions } from "../../vendor/genoffice/apps/docs/src/renderer/host-options";
import { createPrecentisDesktop } from "./desktop";
import { createPrecentisSkill } from "./firm-skill";
import { listenForSuggestions } from "./suggest";
import { EditorHost, tell } from "./host";

// Precentis's name on the AI entry points (GenOffice's marks are not ours to show), law-firm practice (changes are
// tracked unless the document itself says otherwise), and the firm's tools for the editor's AI.
const HOST: HostOptions = {
  brandName: "Precentis",
  brandMark: ({ size }) => <img src="/ui/favicon.svg" width={size} height={size} alt="" />,
  trackChangesByDefault: true,
  skills: (context) => {
    listenForSuggestions(context); // the Assistant's edit cards in the page around this editor
    return [createPrecentisSkill({ getEditor: context.getEditor })];
  },
};

function status(text: string): void {
  const el = document.getElementById("precentis-editor-status");
  if (el) el.textContent = text;
}

async function start(): Promise<void> {
  let host: EditorHost;
  try {
    host = EditorHost.fromLocation();
    const [me] = await Promise.all([apiFetch<{ person: { name: string } }>("/api/people/me"), host.open()]);
    window.genofficeHost = HOST;
    (window as unknown as { desktop: unknown }).desktop = createPrecentisDesktop(host, {
      authorName: me.person.name,
      aiModel: "firm-default", // the server uses the firm's chosen model whatever the editor names
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    status(message);
    tell({ type: "precentis-editor:error", documentId: new URLSearchParams(location.search).get("doc") ?? "", message });
    return;
  }
  // Only now: the editor's own start-up reads window.desktop at import time.
  await import("../../vendor/genoffice/apps/docs/src/renderer/main");
}

void start();
