/**
 * "Compare" in the Word editor asks its host for the other document (`window.desktop.openDocx`). In Precentis the
 * natural other document is an earlier version of this one from the DMS, so the host offers those, newest first,
 * with a file from the lawyer's computer as the fallback. Built with plain DOM: it runs inside GenOffice's page.
 */
import type { OpenDocxResult } from "../../vendor/genoffice/apps/docs/src/shared/ipc";
import { apiFetch, authHeaders } from "@/api/client";

const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

interface Version { version_id: string; version_number: number; version_label?: string | null; author_name?: string | null;
                    created_at?: string | null; change_summary?: string | null }

export async function sha256(bytes: ArrayBuffer): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

export async function versionFile(documentId: string, v: Version, title: string): Promise<OpenDocxResult> {
  const res = await fetch(`/api/documents/${encodeURIComponent(documentId)}/download?version_id=${encodeURIComponent(v.version_id)}`,
                          { headers: authHeaders(), credentials: "same-origin" });
  if (!res.ok) throw new Error(`Version ${v.version_number} could not be read (${res.status}).`);
  const bytes = await res.arrayBuffer();
  return {
    path: `precentis-version:${documentId}/${v.version_id}`, // never the open document's path: nothing saves to it
    name: `${title.replace(/\.docx$/i, "")} (v${v.version_number}).docx`,
    dataUrl: URL.createObjectURL(new Blob([bytes], { type: DOCX })),
    hash: await sha256(bytes),
  };
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, style: string, text?: string): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  node.setAttribute("style", style);
  if (text) node.textContent = text;
  return node;
}

/** Ask which version to compare with. Resolves to the chosen version's file, "file" for a local file, or null. */
export async function pickVersion(documentId: string, currentVersionId: string | undefined, title: string):
    Promise<OpenDocxResult | "file" | null> {
  const { versions } = await apiFetch<{ versions: Version[] }>(`/api/documents/${encodeURIComponent(documentId)}/versions`);
  const earlier = versions.filter((v) => v.version_id !== currentVersionId);
  return new Promise((resolve) => {
    const shade = el("div", "position:fixed;inset:0;background:rgba(0,0,0,.35);z-index:100000;display:flex;align-items:center;justify-content:center");
    shade.setAttribute("data-precentis-compare", "");
    const box = el("div", "background:#fff;color:#222;border-radius:8px;min-width:420px;max-width:560px;max-height:70vh;overflow:auto;padding:18px 20px;font:14px system-ui,sans-serif;box-shadow:0 10px 30px rgba(0,0,0,.25)");
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-label", "Compare with a version");
    box.append(el("div", "font-weight:600;font-size:15px;margin-bottom:10px", "Compare with"));
    const done = (value: OpenDocxResult | "file" | null) => { shade.remove(); resolve(value); };
    if (!earlier.length) box.append(el("div", "color:#666;margin:8px 0", "This document has no earlier versions."));
    for (const v of earlier) {
      const row = el("button", "display:block;width:100%;text-align:left;border:1px solid #ddd;border-radius:6px;background:#fafafa;padding:8px 10px;margin:6px 0;cursor:pointer");
      row.append(el("div", "font-weight:600", `${v.version_label ?? `v${v.version_number}`}${v.author_name ? ` · ${v.author_name}` : ""}`));
      const when = v.created_at ? new Date(v.created_at).toLocaleString() : "";
      row.append(el("div", "color:#666;font-size:12px", [when, v.change_summary].filter(Boolean).join(" · ")));
      row.onclick = async () => {
        row.disabled = true;
        try { done(await versionFile(documentId, v, title)); } catch (err) { row.disabled = false; alertIn(box, err); }
      };
      box.append(row);
    }
    const foot = el("div", "display:flex;gap:8px;justify-content:flex-end;margin-top:12px");
    const local = el("button", "border:1px solid #ccc;border-radius:6px;background:#fff;padding:6px 12px;cursor:pointer", "A file from this computer…");
    local.onclick = () => done("file");
    const cancel = el("button", "border:1px solid #ccc;border-radius:6px;background:#fff;padding:6px 12px;cursor:pointer", "Cancel");
    cancel.onclick = () => done(null);
    foot.append(local, cancel);
    box.append(foot);
    shade.append(box);
    shade.onclick = (e) => { if (e.target === shade) done(null); };
    document.body.append(shade);
  });
}

function alertIn(box: HTMLElement, err: unknown): void {
  box.append(el("div", "color:#b00020;margin-top:8px", err instanceof Error ? err.message : String(err)));
}
