import { useCallback, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { firmError } from "@/api/firm";
import { ACCEPTED_TYPES, MAX_FILE_MB, fileProblem, pathOf } from "@/api/uploads";
import { startUpload } from "@/lib/uploadCenter";
import { checkDuplicates, linkDocument, sha256Hex, type DuplicateMatch, type WorkspaceKind } from "@/api/workspaces";
import { useApp } from "@/context/AppContext";
import { DuplicatesDialog, type DuplicateDecision } from "./dialogs";

const WHERE: Record<WorkspaceKind, string> = { matter: "Matter", project: "Project", library: "My library", firm: "Firm templates" };
const HREF: Record<WorkspaceKind, (id: string) => string> = {
  matter: (id) => `/matters/${id}`, project: (id) => `/projects/${id}`, library: () => "/library", firm: () => "/templates",
};

type Pending = { files: File[]; folder: string; dupes: { name: string; sha: string; matches: DuplicateMatch[]; file: File }[] };

/** What the upload is doing now, for a progress line ("Checking 3 files…", "Uploading 2 of 5…"). */
export type UploadProgress = { phase: "checking" | "uploading"; done: number; total: number; sending?: string } | null;

/**
 * Upload into a workspace folder. Files that already exist as documents the person can read are offered as a link
 * to the existing document (one copy, one history) instead of a second upload.
 */
export function useWorkspaceUpload(kind: WorkspaceKind, id: string, onDone?: (documentIds: string[]) => void, testId = "workspace-upload-input") {
  const queryClient = useQueryClient();
  const { toast } = useApp();
  const input = useRef<HTMLInputElement | null>(null);
  const folderRef = useRef("");
  const [progress, setProgress] = useState<UploadProgress>(null);
  const [pending, setPending] = useState<Pending | null>(null);

  const refresh = useCallback(
    () => queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("workspace") || q.queryKey.includes("projects") }),
    [queryClient],
  );

  const finish = useCallback(
    async (files: File[], folder: string, links: DuplicateMatch[]) => {
      try {
        const ids: string[] = [];
        if (links.length) {
          setProgress({ phase: "uploading", done: 0, total: links.length });
          for (const m of links) {
            await linkDocument(m.document_id, { kind, id, folder });
            ids.push(m.document_id);
          }
          await refresh();
          toast(`${links.length} added from where ${links.length === 1 ? "it lives" : "they live"}`);
        }
        if (!files.length) {
          onDone?.(ids);
          return;
        }
        // Sending, reading (OCR) and indexing run in the upload center; the tray shows them, and nothing here waits.
        const where = folder ? folder.split("/").pop() ?? folder : WHERE[kind];
        startUpload({
          kind, containerId: id, files, folderPrefix: folder, title: where, href: HREF[kind](id),
          onDone: (outcomes) => {
            void refresh();
            onDone?.([...ids, ...outcomes.flatMap((o) => (o.documentId && o.status !== "failed" ? [o.documentId] : []))]);
          },
        });
      } catch (err) {
        toast(firmError(err));
      } finally {
        setProgress(null);
      }
    },
    [kind, id, refresh, toast, onDone],
  );

  const start = useCallback(
    async (files: File[], folder: string) => {
      const bad = files.map((f) => [f, fileProblem(f, { large: true })] as const).filter(([, p]) => p);
      if (bad.length) toast(`${bad.length} file${bad.length === 1 ? "" : "s"} skipped: ${bad[0][1]}`);
      const good = files.filter((f) => !fileProblem(f, { large: true }));
      if (!good.length) return;
      setProgress({ phase: "checking", done: 0, total: good.length });
      try {
        // One file at a time, so a large batch never holds every file in memory at once.
        const hashed: { file: File; sha: string }[] = [];
        for (const f of good) {
          if (f.size <= MAX_FILE_MB * 1024 * 1024) hashed.push({ file: f, sha: await sha256Hex(f) });
          setProgress({ phase: "checking", done: Math.min(good.indexOf(f) + 1, good.length), total: good.length });
        }
        const { matches } = await checkDuplicates(kind, id, hashed.map((h) => h.sha));
        const dupes = hashed
          .filter((h) => matches[h.sha]?.length)
          .map((h) => ({ name: pathOf(h.file), sha: h.sha, matches: matches[h.sha], file: h.file }));
        if (dupes.length) {
          setPending({ files: good, folder, dupes });
          setProgress(null);
          return;
        }
        await finish(good, folder, []);
      } catch (err) {
        toast(firmError(err));
        setProgress(null);
      }
    },
    [kind, id, finish, toast],
  );

  const pick = useCallback((folder: string) => {
    folderRef.current = folder;
    input.current?.click();
  }, []);

  const resolve = (decision: DuplicateDecision) => {
    if (!pending) return;
    const skipFiles = new Set<File>();
    const links: DuplicateMatch[] = [];
    for (const d of pending.dupes) {
      const choice = decision[d.sha]?.choice ?? "skip";
      if (choice === "upload") continue;
      skipFiles.add(d.file);
      if (choice === "link" && !d.matches.some((m) => m.already_here)) {
        links.push(d.matches.find((m) => m.document_id === decision[d.sha]?.documentId) ?? d.matches[0]);
      }
    }
    const files = pending.files.filter((f) => !skipFiles.has(f));
    const folder = pending.folder;
    setPending(null);
    if (!files.length && !links.length) return;
    void finish(files, folder, links);
  };

  const element = (
    <>
      <input
        ref={input}
        type="file"
        multiple
        accept={ACCEPTED_TYPES}
        className="hidden"
        data-testid={testId}
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          e.target.value = "";
          if (files.length) void start(files, folderRef.current);
        }}
      />
      <DuplicatesDialog
        open={!!pending}
        files={pending?.dupes ?? []}
        onCancel={() => setPending(null)}
        onConfirm={resolve}
      />
    </>
  );

  return { pick, upload: start, busy: progress !== null, progress, element };
}
