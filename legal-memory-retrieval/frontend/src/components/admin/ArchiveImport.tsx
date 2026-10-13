import { useEffect, useRef, useState } from "react";
import { ApiError, apiFetch, authHeaders } from "@/api/client";
import { firmError } from "@/api/firm";
import { Input } from "@/components/ui/input";
import { SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { useApp } from "@/context/AppContext";

type Candidate = { matter_id: string; matter_number: string | null; title: string; client_name: string | null; score: number; by: "number" | "name" };
type MatterName = { matter_number: string | null; title: string; client_name: string | null; status?: string | null };
type Folder = {
  folder: string; files: number; bytes: number; left_out_count: number; left_out: { path: string; reason: string }[]
  candidates: Candidate[]; matter_id: string | null; confident: boolean; matter: MatterName | null
};
type Found = MatterName & { matter_id: string };
type Result = { folder: string; matter_id: string; matter: MatterName | null; filed: number; already_there: number; failed: number; left_out: number; problems: { path: string; reason: string }[] };
type Import = {
  import_id: string; name: string; status: "planned" | "running" | "done" | "failed"; error: string | null
  folders: Folder[]; totals: { folders: number; files: number; left_out: number; matched: number }; report: Result[] | null
};

const size = (n: number) => (n > 1_048_576 ? `${(n / 1_048_576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

/**
 * Bring a firm's old documents in (plan 21, S15b): choose a zip of folders, one per matter. The plan shows where
 * each folder would go and what cannot be imported; nothing is filed until the mapping is confirmed and run.
 */
export function ArchiveImportSection() {
  const { toast } = useApp();
  const input = useRef<HTMLInputElement>(null);
  const [imp, setImp] = useState<Import | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // While it runs, look again every few seconds.
  const running = imp?.status === "running";
  const id = imp?.import_id;
  useEffect(() => {
    if (!running || !id) return;
    const timer = window.setInterval(() => {
      void apiFetch<Import>(`/api/archive-imports/${encodeURIComponent(id)}`).then(setImp).catch(() => undefined);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [running, id]);

  const plan = async (file: File) => {
    setBusy(true);
    setError(null);
    try {
      const body = new FormData();
      body.append("file", file);
      const res = await fetch("/api/archive-imports", { method: "POST", body, headers: authHeaders(), credentials: "same-origin" });
      if (!res.ok) throw new ApiError(res.status, await res.text());
      setImp((await res.json()) as Import);
    } catch (err) {
      setError(firmError(err));
    } finally {
      setBusy(false);
    }
  };
  const map = async (folder: string, matterId: string | null) => {
    if (!imp) return;
    try {
      setImp(await apiFetch<Import>(`/api/archive-imports/${encodeURIComponent(imp.import_id)}/mapping`, { method: "PUT", body: JSON.stringify({ folders: { [folder]: matterId } }) }));
    } catch (err) {
      toast(firmError(err));
    }
  };
  const run = async () => {
    if (!imp) return;
    setBusy(true);
    try {
      setImp(await apiFetch<Import>(`/api/archive-imports/${encodeURIComponent(imp.import_id)}/run`, { method: "POST" }));
      toast("The import has started. You can stay on this page or come back to it.");
    } catch (err) {
      toast(firmError(err));
    } finally {
      setBusy(false);
    }
  };

  const mapped = imp ? imp.folders.filter((f) => f.matter_id && f.files).length : 0;
  return (
    <section className="space-y-3 rounded-lg border border-border p-4" data-testid="archive-import">
      <SectionLabel>A document archive</SectionLabel>
      <p className="max-w-3xl text-xs text-muted-foreground">
        Choose a zip of folders, one folder per matter (sub-folders are kept). You will see where each folder would go, and what cannot be
        imported, before anything is filed. A folder is matched by a matter number or reference in its name, else by its name.
      </p>
      <input ref={input} type="file" accept=".zip" className="hidden" data-testid="archive-import-file"
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void plan(f); }} />
      {(!imp || imp.status === "done" || imp.status === "failed") && (
        <Button size="sm" variant="outline" disabled={busy} onClick={() => input.current?.click()} data-testid="archive-import-choose">
          {busy ? "Reading the zip…" : imp ? "Choose another zip" : "Choose a zip"}
        </Button>
      )}
      {error && <p className="text-sm text-destructive" role="alert" data-testid="archive-import-error">{error}</p>}

      {imp && imp.status === "planned" && (
        <>
          <p className="text-sm" data-testid="archive-import-totals">
            {imp.name}: {imp.totals.files} {imp.totals.files === 1 ? "file" : "files"} in {imp.totals.folders} {imp.totals.folders === 1 ? "folder" : "folders"}
            {imp.totals.left_out ? `; ${imp.totals.left_out} cannot be imported` : ""}. Nothing has been filed yet.
          </p>
          <table className="w-full text-sm" data-testid="archive-import-plan">
            <thead className="text-left text-xs text-muted-foreground"><tr><th className="py-1.5">Folder</th><th>Files</th><th>Goes to</th></tr></thead>
            <tbody className="divide-y divide-border">
              {imp.folders.map((f) => (
                <tr key={f.folder} data-testid="archive-import-folder" className="align-top">
                  <td className="py-2 pr-3">
                    <span className="block break-all font-medium">{f.folder}</span>
                    {f.left_out_count > 0 && (
                      <span className="block text-xs text-muted-foreground" title={f.left_out.map((x) => `${x.path}: ${x.reason}`).join("\n")}>
                        {f.left_out_count} left out ({[...new Set(f.left_out.map((x) => x.reason))].slice(0, 2).join("; ")})
                      </span>
                    )}
                  </td>
                  <td className="py-2 pr-3 text-muted-foreground">{f.files} · {size(f.bytes)}</td>
                  <td className="w-80 py-2">
                    <FolderMatter folder={f} onChoose={(id) => void map(f.folder, id)} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex items-center gap-3">
            <Button size="sm" disabled={busy || mapped === 0} onClick={() => void run()} data-testid="archive-import-run">
              Import {mapped} {mapped === 1 ? "folder" : "folders"}
            </Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => setImp(null)}>Cancel</Button>
          </div>
        </>
      )}

      {imp && imp.status === "running" && <p className="text-sm" data-testid="archive-import-running">Importing… {(imp.report ?? []).length} of {mapped} folders done.</p>}
      {imp && imp.status === "failed" && <p className="text-sm text-destructive" role="alert">The import stopped: {imp.error}. What was filed before that is listed below.</p>}
      {imp && (imp.status === "done" || imp.status === "failed" || imp.status === "running") && (imp.report ?? []).length > 0 && (
        <table className="w-full text-sm" data-testid="archive-import-report">
          <thead className="text-left text-xs text-muted-foreground"><tr><th className="py-1.5">Folder</th><th>Filed</th><th>Already there</th><th>Failed</th><th>Left out</th></tr></thead>
          <tbody className="divide-y divide-border">
            {(imp.report ?? []).map((r) => (
              <tr key={r.folder} data-testid="archive-import-result">
                <td className="py-1.5 break-all">{r.folder}<span className="block text-xs text-muted-foreground">{r.matter ? `${r.matter.matter_number ?? ""} · ${r.matter.title}` : ""}</span></td><td>{r.filed}</td><td>{r.already_there}</td>
                <td className={r.failed ? "text-destructive" : undefined} title={r.problems.map((x) => `${x.path}: ${x.reason}`).join("\n")}>{r.failed}</td>
                <td>{r.left_out}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

/**
 * Where one folder goes: the matter it is mapped to, by number and name, and a way to choose another or leave
 * the folder out. The search covers every matter of the firm: an import files into matters the administrator has
 * no place on.
 */
function FolderMatter({ folder, onChoose }: { folder: Folder; onChoose: (matterId: string | null) => void }) {
  const [choosing, setChoosing] = useState(false);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<Found[]>([]);
  const search = (text: string) => {
    setQ(text);
    if (text.trim().length < 2) { setFound([]); return; }
    void apiFetch<{ items: Found[] }>(`/api/archive-imports/matters?q=${encodeURIComponent(text.trim())}`).then((r) => setFound(r.items)).catch(() => setFound([]));
  };
  const name = (m: MatterName) => `${m.matter_number ? `${m.matter_number} · ` : ""}${m.title}`;
  if (choosing) {
    return (
      <div className="space-y-1" data-testid="archive-import-chooser">
        <Input autoFocus className="h-9" placeholder="Matter number, name or client" aria-label={`Matter for ${folder.folder}`} value={q}
          onChange={(e) => search(e.target.value)} data-testid="archive-import-search" />
        <ul className="max-h-48 overflow-y-auto rounded-md border border-border">
          {found.map((m) => (
            <li key={m.matter_id}>
              <button type="button" className="block w-full px-2 py-1.5 text-left hover:bg-secondary" data-testid="archive-import-option"
                onClick={() => { onChoose(m.matter_id); setChoosing(false); setQ(""); setFound([]); }}>
                <span className="block">{name(m)}</span>
                <span className="block text-xs text-muted-foreground">{[m.client_name, m.status].filter(Boolean).join(" · ")}</span>
              </button>
            </li>
          ))}
          {q.trim().length >= 2 && found.length === 0 && <li className="px-2 py-1.5 text-xs text-muted-foreground">No matter found.</li>}
        </ul>
        <button type="button" className="text-xs text-muted-foreground hover:underline" onClick={() => setChoosing(false)}>Cancel</button>
      </div>
    );
  }
  return (
    <div data-testid="archive-import-matter">
      {folder.matter ? (
        <span className="block font-medium">{name(folder.matter)}</span>
      ) : (
        <span className="block text-muted-foreground">{folder.matter_id ? "A matter you cannot name" : "Left out: no matter matched"}</span>
      )}
      {folder.matter_id && !folder.confident && <span className="block text-xs text-warning-ink">A guess from the folder's name: check it.</span>}
      <span className="mt-0.5 flex gap-3 text-xs">
        <button type="button" className="font-semibold text-wine hover:underline" onClick={() => setChoosing(true)} data-testid="archive-import-change">
          {folder.matter_id ? "Change" : "Choose a matter"}
        </button>
        {folder.matter_id && (
          <button type="button" className="text-muted-foreground hover:underline" onClick={() => onChoose(null)} data-testid="archive-import-leave-out">Leave this folder out</button>
        )}
      </span>
    </div>
  );
}

