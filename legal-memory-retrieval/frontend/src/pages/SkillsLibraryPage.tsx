import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { apiFetch } from "@/api/client";
import type { Playbook } from "@/api/playbooks";
import {
  KIND_ICON, KIND_LABEL, recordUse, useLibrary,
  type LibraryItem, type LibrarySort, type LibraryTab, type Proposal, type WorkflowStepDef,
} from "@/api/library";
import { fieldControl } from "@/components/common/Field";
import { Action, Chip, EmptyState, Icon, PageHeader, SearchField, Skeleton } from "@/components/common/primitives";
import { CreateResource } from "@/components/library/CreateResource";
import { ResourceEditor, blankDraft, draftFromPlaybook, draftFromProposal, type Draft, type EditableKind } from "@/components/library/ResourceEditor";
import { ResourceSheet, ReviewChip, SCOPE_LABEL } from "@/components/library/ResourceSheet";
import { RunPromptDialog, RunWorkflowDialog, type RunnablePrompt, type RunnableWorkflow } from "@/components/library/RunDialogs";
import { usePageTitle } from "@/lib/use-page-title";
import { cn } from "@/lib/utils";

const TABS: { id: LibraryTab; label: string }[] = [
  { id: "all", label: "All" }, { id: "prompts", label: "Prompts" }, { id: "skills", label: "Skills" },
  { id: "workflows", label: "Workflows" }, { id: "mine", label: "My library" }, { id: "shared", label: "Shared with me" },
  { id: "firm", label: "Firm library" },
];
const EMPTY: Record<LibraryTab, string> = {
  all: "Nothing here yet.", prompts: "No prompts yet.", skills: "No skills yet.", workflows: "No workflows yet.",
  mine: "You have not made anything yet. Create a prompt, skill or workflow, or duplicate one from the firm library.",
  shared: "Nothing has been shared with you yet.", firm: "The firm has not published anything yet.",
};

type Full = Playbook & { steps?: WorkflowStepDef[]; when_to_use?: string | null };

/** Prompts, skills and workflows: one library with the same search, ownership and actions for all three (plan 43). */
export function SkillsLibraryPage() {
  usePageTitle("Prompts, skills & workflows");
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as LibraryTab) || "all";
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [practice, setPractice] = useState("");
  const [jurisdiction, setJurisdiction] = useState("");
  const [creator, setCreator] = useState("");
  const [sort, setSort] = useState<LibrarySort>("recommended");
  useEffect(() => { const t = setTimeout(() => setDebounced(q.trim()), 250); return () => clearTimeout(t); }, [q]);
  const lib = useLibrary({ tab, q: debounced, practice_area: practice, jurisdiction, creator, sort });

  const [selected, setSelected] = useState<LibraryItem | null>(null);
  const [creating, setCreating] = useState(params.get("create") === "1");
  const [editor, setEditor] = useState<{ draft: Draft; existing?: { playbook_id: string; row_version: number }; rules?: Proposal["rules"]; key: number } | null>(null);
  const [prompt, setPrompt] = useState<RunnablePrompt | null>(null);
  const [workflow, setWorkflow] = useState<RunnableWorkflow | null>(null);
  const sessionId = params.get("session") ?? undefined;

  const use = async (item: LibraryItem, full: Full | null) => {
    if (item.kind === "workflow") {
      setWorkflow({ playbook_id: item.playbook_id, title: item.title, summary: item.summary, asks: full?.asks ?? item.asks,
        steps: (full?.steps ?? item.steps) as WorkflowStepDef[] });
      return;
    }
    if (item.kind === "prompt") {
      const p = full ?? await apiFetch<Full>(`/api/playbooks/${encodeURIComponent(item.playbook_id)}`);
      setPrompt({ playbook_id: p.playbook_id, title: p.title, summary: p.summary, body_md: p.body_md, asks: p.asks });
      return;
    }
    void recordUse(item.playbook_id, "library");
    const s = new URLSearchParams({ skill: item.playbook_id, skillTitle: item.title, skillVersion: String(full?.version ?? item.version) });
    navigate(`/chat?${s.toString()}`);
  };

  const items = lib.data?.items ?? [];
  const facets = lib.data?.facets;
  const filtered = Boolean(debounced || practice || jurisdiction || creator);
  return (
    <div className="space-y-5" data-testid="skills-library-page">
      <PageHeader compact title="Prompts, skills & workflows"
        subtitle="Reusable ways of working. Prompts are requests with blanks to fill in, skills teach the Assistant how the firm does a task, and workflows run several steps with a lawyer's review before the result."
        actions={<Action primary icon="add" onClick={() => setCreating(true)} testId="library-create">Create</Action>} />

      <div className="flex flex-wrap gap-1 border-b border-border" role="tablist" aria-label="Library sections">
        {TABS.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} data-testid={`library-tab-${t.id}`}
            onClick={() => setParams((p) => { const n = new URLSearchParams(p); if (t.id === "all") n.delete("tab"); else n.set("tab", t.id); return n; })}
            className={cn("-mb-px border-b-2 px-3 py-2 text-sm", tab === t.id ? "border-wine font-semibold text-ink" : "border-transparent text-muted-foreground hover:text-foreground")}>
            {t.label}
          </button>
        ))}
      </div>

      <div className="grid gap-2 md:grid-cols-[1fr_auto_auto_auto_auto]">
        <SearchField value={q} onChange={setQ} placeholder="Search by name, description or practice area" testId="library-search" />
        <select className={cn(fieldControl, "md:w-40")} value={practice} onChange={(e) => setPractice(e.target.value)} aria-label="Practice area">
          <option value="">All practice areas</option>
          {(facets?.practice_areas ?? []).map((x) => <option key={x}>{x}</option>)}
        </select>
        <select className={cn(fieldControl, "md:w-36")} value={jurisdiction} onChange={(e) => setJurisdiction(e.target.value)} aria-label="Jurisdiction">
          <option value="">Any jurisdiction</option>
          {(facets?.jurisdictions ?? []).map((x) => <option key={x}>{x}</option>)}
        </select>
        <select className={cn(fieldControl, "md:w-36")} value={creator} onChange={(e) => setCreator(e.target.value)} aria-label="Made by">
          <option value="">Anyone</option>
          {(facets?.creators ?? []).map((c) => <option key={c.member_id} value={c.member_id}>{c.name}</option>)}
        </select>
        <select className={cn(fieldControl, "md:w-40")} value={sort} onChange={(e) => setSort(e.target.value as LibrarySort)} aria-label="Order">
          <option value="recommended">Approved and favourites first</option>
          <option value="recent">Recently used</option>
          <option value="popular">Most used</option>
          <option value="name">Name</option>
        </select>
      </div>

      {lib.isPending ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-36" />)}</div>
      ) : items.length === 0 ? (
        <EmptyState icon="auto_stories" title={filtered ? "Nothing matches" : EMPTY[tab]}
          description={filtered ? "Try other words or clear the filters." : "Describe what you want and Precentis drafts it for you to review."}
          action={<Action primary icon="add" onClick={() => setCreating(true)}>Create</Action>} />
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" data-testid="library-list">
          {items.map((it) => (
            <li key={it.playbook_id}>
              <div className="group flex h-full flex-col rounded-lg border border-border bg-card p-4 transition-colors hover:border-wine/40"
                data-testid="library-card">
                <button type="button" className="flex-1 text-left" onClick={() => setSelected(it)}>
                  <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    <Icon name={KIND_ICON[it.kind]} style={{ fontSize: 15 }} className="text-wine" />
                    {KIND_LABEL[it.kind]}{it.practice_area && <> · {it.practice_area}</>}
                    {it.pinned && <Icon name="star" style={{ fontSize: 14 }} className="ml-auto text-wine" aria-label="Favourite" />}
                  </div>
                  <h3 className="mt-1 font-display text-base text-ink group-hover:text-wine">{it.title}</h3>
                  {it.summary && <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">{it.summary}</p>}
                </button>
                <div className="mt-3 flex flex-wrap items-center gap-1.5">
                  <Chip>{SCOPE_LABEL(it)}</Chip>
                  {!it.builtin_workflow && it.review.status === "approved" && <ReviewChip review={it.review} />}
                  {it.owner_name && <span className="text-xs text-muted-foreground">by {it.owner_name}</span>}
                  <span className="ml-auto">
                    <button type="button" onClick={() => void use(it, null)} data-testid="library-card-use"
                      className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-semibold text-wine hover:bg-wine-soft">
                      {it.kind === "workflow" ? "Run" : it.kind === "prompt" ? "Use prompt" : "Use"}
                      <Icon name="arrow_forward" style={{ fontSize: 14 }} />
                    </button>
                  </span>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}

      <ResourceSheet item={selected} open={!!selected} onOpenChange={(o) => !o && setSelected(null)}
        onUse={(it, full) => void use(it, full)}
        onEdit={(full) => { setSelected(null); setEditor({ draft: draftFromPlaybook(full), existing: { playbook_id: full.playbook_id, row_version: full.row_version }, key: Date.now() }); }} />
      <CreateResource open={creating} onOpenChange={(o) => { setCreating(o); if (!o && (params.get("create") || sessionId)) setParams({}, { replace: true }); }}
        sessionId={sessionId} initialKind={(params.get("kind") as EditableKind) || undefined}
        onDraft={(kind, proposal) => {
          setCreating(false);
          setEditor({ draft: proposal ? draftFromProposal(proposal) : blankDraft(kind), rules: proposal?.rules, key: Date.now() });
        }} />
      {editor && (
        <ResourceEditor key={editor.key} open onOpenChange={(o) => !o && setEditor(null)} initial={editor.draft}
          existing={editor.existing} rules={editor.rules}
          onSaved={(id) => { setEditor(null); setParams((p) => { const n = new URLSearchParams(p); n.set("tab", "mine"); return n; }); void apiFetch<LibraryItem>(`/api/playbooks/${encodeURIComponent(id)}`).then((x) => setSelected({ ...x, owner_name: null, use_count: 0, my_last_used: null, shared_with_me: false, pinned: false, builtin_workflow: false, steps: x.steps ?? [], when_to_use: x.when_to_use ?? null })).catch(() => undefined); }} />
      )}
      <RunPromptDialog prompt={prompt} open={!!prompt} onOpenChange={(o) => !o && setPrompt(null)} />
      <RunWorkflowDialog workflow={workflow} open={!!workflow} onOpenChange={(o) => !o && setWorkflow(null)} />
    </div>
  );
}
