import { useApp } from "@/context/AppContext";
import { apiFetch } from "@/api/client";
import { useQuery } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { can, useMyAccess } from "@/api/access";
import { useLookups } from "@/api/firmConfig";
import {
  createDraft, openDraft, quickOpen, toMinor, useClientCard, useClientMatch, useCodePreview,
  useIntakeDraft, type IntakeDraft, type QuickOpenInput, type QuickOpenResult,
} from "@/api/ops";
import { useClient, usePeople } from "@/api/resources";
import { useSurface } from "@/api/surface";
import { ClientPicker } from "@/components/common/ClientPicker";
import { Facts, Page, PageBar, Panel, Pill, Tabs } from "@/components/ops/kit";
import { Field, fieldControl } from "@/components/common/Field";
import { Action, Icon } from "@/components/common/primitives";
import { matterPath, OpsMessage, QuietState, RecordLink, Section, Status, useOpsMutation } from "@/components/ops/shared";
import { Button } from "@/components/ui/button";
import { useDebounced } from "@/lib/use-debounced";

export const arrangements = [
  ["hourly", "Hourly"], ["fixed", "Fixed fee"], ["retainer", "Retainer"],
  ["capped", "Capped"], ["milestone", "Milestones"], ["success", "Success fee"],
] as const;

export function NewMatterPage() {
  const access = useMyAccess();
  const surface = useSurface();
  const [params] = useSearchParams();
  const { id = "" } = useParams();
  const [paste, setPaste] = useState(false);
  const [instruction, setInstruction] = useState("");
  const navigate = useNavigate();
  const extract = useOpsMutation((text: string) => createDraft(text));

  if (access.isPending) return <QuietState loading>Checking access…</QuietState>;
  if (access.isError) return <OpsMessage error={access.error} onRetry={() => void access.refetch()} />;
  if (!can(access.data, "matters.create")) return <QuietState>You don’t have permission to open matters.</QuietState>;

  return (
    <Page>
      <div data-testid="new-matter-page" className="space-y-4">
        <PageBar title={id ? "Review matter draft" : "Open a matter"}
          sub="The essentials first. The code is assigned the moment the firm’s checks allow."
          actions={<Action to="/ops/intake" icon="arrow_back">Intake</Action>} />
        {id ? <DraftReview id={id} canCreateClient={can(access.data, "clients.create")} canBill={can(access.data, "billing.manage")} /> : (
          <>
            {surface.ops_ai && (
              <Tabs label="Intake method" value={paste ? "paste" : "manual"} onChange={(v) => setPaste(v === "paste")}
                items={[{ key: "manual", label: "Enter details" }, { key: "paste", label: "From an email or instruction" }]} />
            )}
            <div className={paste ? "hidden" : undefined}>
              <IntakeForm clientId={params.get("client") ?? ""} canCreateClient={can(access.data, "clients.create")} canBill={can(access.data, "billing.manage")} />
            </div>
            {paste && (
              <Panel title="Paste the instruction" hint="Precentis suggests the fields; nothing is submitted until you confirm them.">
                <form className="space-y-3 p-4" onSubmit={async (e) => {
                  e.preventDefault();
                  const draft = await extract.mutateAsync(instruction.trim()).catch(() => null);
                  if (draft) navigate(`/ops/intake/${encodeURIComponent(draft.draft_id)}`);
                }}>
                  <textarea aria-label="Instruction" required className={`${fieldControl} min-h-44 text-[13px]`} value={instruction}
                    placeholder="Open a matter for ABC Solar Pvt. Ltd. regarding its dispute against XYZ DISCOM. Electricity regulatory. Fixed fee of ₹12 lakh. Assign Ali and Ameya."
                    onChange={(e) => setInstruction(e.target.value)} />
                  <OpsMessage error={extract.error} />
                  <Button disabled={!instruction.trim() || extract.isPending}>{extract.isPending ? "Reading…" : "Extract details"}</Button>
                </form>
              </Panel>
            )}
          </>
        )}
      </div>
    </Page>
  );
}

function DraftReview({ id, canCreateClient, canBill }: { id: string; canCreateClient: boolean; canBill: boolean }) {
  const draft = useIntakeDraft(id);
  if (draft.isPending) return <QuietState loading>Loading draft…</QuietState>;
  if (draft.isError) return <OpsMessage error={draft.error} onRetry={() => void draft.refetch()} />;
  if (draft.data.status !== "draft") return <QuietState>This draft has already been submitted or discarded.</QuietState>;
  return <IntakeForm key={id} draft={draft.data} canCreateClient={canCreateClient} canBill={canBill} />;
}

function IntakeForm({ draft, clientId = "", canCreateClient, canBill }: {
  draft?: IntakeDraft; clientId?: string; canCreateClient: boolean; canBill: boolean
}) {
  const initial = draft?.fields;
  const practiceOptions = useId();
  const surface = useSurface();
  const [selected, setSelected] = useState(draft?.client_match?.client_id ?? clientId);
  const [addingClient, setAddingClient] = useState(canCreateClient && !!initial?.client_name && !draft?.client_match);
  const [clientName, setClientName] = useState(initial?.client_name ?? "");
  const [confirmNew, setConfirmNew] = useState(false);
  const [title, setTitle] = useState(initial?.matter_title ?? "");
  const [practice, setPractice] = useState(initial?.practice_area ?? "");
  const [opposing, setOpposing] = useState(initial?.opposing_parties?.join("; ") ?? "");
  const [matterType, setMatterType] = useState(initial?.matter_type ?? "");
  const [office, setOffice] = useState(initial?.office ?? "");
  const [forum, setForum] = useState(initial?.forum ?? "");
  const [keyDate, setKeyDate] = useState<{ label: string; date: string } | null>(null);
  const [description, setDescription] = useState(initial?.description ?? "");
  const [lead, setLead] = useState(draft?.lead?.member_id ?? "");
  const [team, setTeam] = useState(() => draft?.team.filter((p) => p.member_id !== draft.lead?.member_id)
    .map((p) => ({ id: p.member_id, role: matterRole(p.role) })) ?? []);
  const [clearedCheck, setClearedCheck] = useState<{ clientId: string; checkId: string } | null>(null);
  const [arrangement, setArrangement] = useState(initial?.billing?.arrangement ?? "");
  const [amount, setAmount] = useState(initial?.billing?.amount == null ? "" : String(initial.billing.amount));
  const [result, setResult] = useState<QuickOpenResult | null>(null);
  const people = usePeople();
  const lookups = useLookups();
  const practices = lookups.data?.find((l) => l.list_key === "practice_area")?.values ?? [];
  const matches = useClientMatch(useDebounced(addingClient ? clientName.trim().slice(0, 200) : ""));
  const card = useClientCard(addingClient ? "" : selected);
  const preview = useCodePreview(addingClient ? undefined : selected || undefined, useDebounced(practice.trim()), useDebounced(office.trim()));
  const write = useOpsMutation((input: QuickOpenInput) => draft ? openDraft(draft.draft_id, input) : quickOpen(input),
    ["matters", "matter", "clients", "conflicts", "home", "my-work"]);
  const clientReady = addingClient ? clientName.trim() && confirmNew : selected;
  const feeLabel = ({ fixed: "Fixed fee", retainer: "Retainer per period", capped: "Fee cap", success: "Success fee" } as Record<string, string>)[arrangement];

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!clientReady || !title.trim() || !practice.trim() || write.isPending) return;
    const input = {
      client_id: addingClient ? "" : selected,
      client_name: addingClient ? clientName.trim() : "",
      confirm_new_client: addingClient && confirmNew,
      conflict_check_id: !addingClient && clearedCheck?.clientId === selected ? clearedCheck.checkId : undefined,
      title: title.trim(), practice_area: practice.trim(), matter_type: matterType.trim() || "General",
      opposing_parties: opposing.split(/[;\n]+/).map((value) => value.trim()).filter(Boolean),
      office: office.trim(), forum: forum.trim(), key_dates: keyDate?.label.trim() && keyDate.date ? [{ ...keyDate, label: keyDate.label.trim() }] : [],
      description: description.trim(), lead_member_id: lead,
      team: team.filter((member) => member.id !== lead).map(({ id: member_id, role }) => ({ member_id, role })),
      billing: canBill && arrangement ? { arrangement, ...(feeLabel && amount ? { amount_minor: toMinor(amount) } : {}), currency: initial?.billing?.currency } : {},
    };
    const out = await write.mutateAsync(input).catch(() => null);
    if (out) setResult(out);
  }

  if (result) return <OpenResult result={result} onResume={(clientId, checkId) => {
    setSelected(clientId);
    setAddingClient(false);
    setClearedCheck({ clientId, checkId });
    setResult(null);
  }} />;
  return (
    <form className="grid min-w-0 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_19rem]" onSubmit={submit}>
      <Panel>
        <fieldset disabled={write.isPending} className="min-w-0 space-y-3.5 p-4">
          {draft && (
            <details className="rounded-md border border-border px-3 py-2 text-sm">
              <summary className="cursor-pointer font-semibold">Original instruction</summary>
              <p className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap break-words text-muted-foreground">{draft.raw_text}</p>
            </details>
          )}
          {!addingClient ? <ClientPicker value={selected || null} onChange={(id) => setSelected(id ?? "")} testId="intake-client" /> : (
            <>
              <Field label="New client name">
                {(f) => <input {...f} className={fieldControl} maxLength={200} value={clientName} required
                  onChange={(e) => { setClientName(e.target.value); setConfirmNew(false); }} />}
              </Field>
              {matches.data?.items.length ? (
                <ul className="space-y-1 text-sm" aria-label="Possible existing clients">
                  {matches.data.items.slice(0, 5).map((item) => (
                    <li key={item.client_id}>
                      <Button type="button" variant="outline" size="sm" disabled={item.status !== "active"}
                        onClick={() => { setSelected(item.client_id); setAddingClient(false); }}>
                        {item.status === "active" ? `Use ${item.name}` : `${item.name} · ${item.status}`}
                      </Button>
                    </li>
                  ))}
                </ul>
              ) : null}
              <OpsMessage error={matches.error} onRetry={() => void matches.refetch()} />
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={confirmNew} onChange={(e) => setConfirmNew(e.target.checked)} />
                I’ve checked for an existing client record
              </label>
            </>
          )}
          {canCreateClient && <Button type="button" variant="ghost" size="sm"
            onClick={() => { setAddingClient((value) => !value); setConfirmNew(false); }}>
            {addingClient ? "Use an existing client" : "Add a new client"}
          </Button>}
          <Field label="Matter title">
            {(f) => <input {...f} required maxLength={300} className={fieldControl} value={title} onChange={(e) => setTitle(e.target.value)} />}
          </Field>
          <Field label="Practice area">
            {(f) => <input {...f} required maxLength={100} list={practiceOptions} className={fieldControl} value={practice} onChange={(e) => setPractice(e.target.value)} />}
          </Field>
          <datalist id={practiceOptions}>{practices.map((p) => <option key={p.value_key} value={p.label} />)}</datalist>
          <Field label="Opposing parties" hint="Separate names with semicolons so each can be checked.">
            {(f) => <input {...f} className={fieldControl} value={opposing} onChange={(e) => { setOpposing(e.target.value); setClearedCheck(null); }} />}
          </Field>
          <details className="rounded-md border border-border">
            <summary className="cursor-pointer px-3 py-2.5 text-sm font-semibold">Team, billing and optional details</summary>
            <div className="space-y-4 border-t border-border p-3">
              <Field label="Lead">
                {(f) => <select {...f} value={lead} className={fieldControl} onChange={(e) => setLead(e.target.value)}>
                  <option value="">Me</option>
                  {[...(people.data ?? [])].sort((a, b) => a.name.localeCompare(b.name)).map((p) => <option key={p.member_id} value={p.member_id}>{p.name}</option>)}
                </select>}
              </Field>
              <Field label="Add team member">
                {(f) => <select {...f} value="" className={fieldControl} onChange={(e) => {
                  const person = people.data?.find((p) => p.member_id === e.target.value);
                  if (person) setTeam((members) => [...members, { id: person.member_id, role: matterRole(person.role) }]);
                }}>
                  <option value="">Choose a person</option>
                  {[...(people.data ?? [])].sort((a, b) => a.name.localeCompare(b.name)).filter((p) => p.member_id !== lead && !team.some((member) => member.id === p.member_id))
                    .map((p) => <option key={p.member_id} value={p.member_id}>{p.name}</option>)}
                </select>}
              </Field>
              {team.some((member) => member.id !== lead) && <ul className="divide-y divide-border rounded-md border border-border px-3">
                {team.filter((member) => member.id !== lead).map(({ id, role }) => {
                  const name = people.data?.find((p) => p.member_id === id)?.name ?? draft?.team.find((p) => p.member_id === id)?.name;
                  if (!name) return null;
                  return <li key={id} className="flex flex-wrap items-center gap-2 py-2">
                    <span className="min-w-0 flex-1 break-words text-sm">{name}</span>
                    <select aria-label={`Matter role for ${name}`} className={`${fieldControl} w-auto`} value={role}
                      onChange={(e) => setTeam((members) => members.map((member) => member.id === id ? { ...member, role: e.target.value } : member))}>
                      {teamRoles.map((value) => <option key={value}>{value}</option>)}
                    </select>
                    <Button type="button" size="sm" variant="ghost" aria-label={`Remove ${name}`}
                      onClick={() => setTeam(team.filter((member) => member.id !== id))}><Icon name="close" style={{ fontSize: 16 }} /></Button>
                  </li>;
                })}
              </ul>}
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Matter type">{(f) => <input {...f} className={fieldControl} value={matterType} onChange={(e) => setMatterType(e.target.value)} />}</Field>
                <Field label="Office">{(f) => <input {...f} className={fieldControl} value={office} onChange={(e) => setOffice(e.target.value)} />}</Field>
                <Field label="Forum or court">{(f) => <input {...f} className={fieldControl} value={forum} onChange={(e) => setForum(e.target.value)} />}</Field>
                {canBill && <>
                  <Field label="Billing arrangement">
                    {(f) => <select {...f} className={fieldControl} value={arrangement} onChange={(e) => setArrangement(e.target.value)}>
                      <option value="">Use firm default</option>
                      {arrangements.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                    </select>}
                  </Field>
                  {feeLabel && <Field label={feeLabel}>
                    {(f) => <input {...f} type="number" min={arrangement === "success" ? "0" : "0.01"} required={arrangement !== "success"} step="0.01" className={fieldControl} value={amount} onChange={(e) => setAmount(e.target.value)} />}
                  </Field>}
                </>}
              </div>
              <Field label="Context">{(f) => <textarea {...f} className={fieldControl} value={description} onChange={(e) => setDescription(e.target.value)} />}</Field>
            </div>
          </details>
          {(keyDate || initial?.key_dates?.length) ? (
            <div className="space-y-2 rounded-md border border-border p-3">
              <p className="text-sm font-semibold">Key date</p>
              {initial?.key_dates?.length ? <div className="flex flex-wrap gap-2">
                {initial.key_dates.filter((item) => item.date).map((item, index) => <Button type="button" size="sm" variant="outline"
                  key={index} onClick={() => setKeyDate({ label: item.label, date: item.date })}>Use {item.label} · {item.date}</Button>)}
              </div> : null}
              {keyDate && <div className="grid gap-2 sm:grid-cols-2">
                <Field label="What falls due">{(f) => <input {...f} required className={fieldControl} value={keyDate.label} onChange={(e) => setKeyDate({ ...keyDate, label: e.target.value })} />}</Field>
                <Field label="Confirmed date">{(f) => <input {...f} required type="date" className={fieldControl} value={keyDate.date} onChange={(e) => setKeyDate({ ...keyDate, date: e.target.value })} />}</Field>
                <Button type="button" size="sm" variant="ghost" onClick={() => setKeyDate(null)}>Remove date</Button>
              </div>}
            </div>
          ) : <Button type="button" size="sm" variant="ghost" onClick={() => setKeyDate({ label: "", date: "" })}>Add a key date</Button>}
          <OpsMessage error={write.error} />
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
            <Link className="text-sm text-muted-foreground hover:text-wine hover:underline" to="/matters?new=1&advanced=1">
              Custom fields and templates
            </Link>
            <Button data-testid="new-matter-submit" disabled={!clientReady || !title.trim() || !practice.trim() || write.isPending}>
              {write.isPending ? "Submitting…" : "Check and submit"}
            </Button>
          </div>
        </fieldset>
      </Panel>
      <aside className="space-y-3 lg:sticky lg:top-0">
        <div className="rounded-[var(--radius-container)] border border-border bg-[var(--color-background-muted)] px-4 py-3.5" data-testid="code-preview">
          <p className="text-xs font-semibold text-muted-foreground">Matter code</p>
          <p className="mt-1 break-all font-mono-id text-[19px] leading-7 text-ink">{!clientReady ? "— — —" : preview.isFetching && practice ? "Checking…" : preview.data?.code ?? "— — —"}</p>
          <p className="mt-1.5 text-xs text-muted-foreground">{clientReady && preview.data?.code ? "Preview. Confirmed when the request is saved." : "Choose a client and practice area to preview it."}</p>
        </div>
        <Panel title="Before it can open">
          <ul className="divide-y divide-border/60 text-[13px]">
            {([["Client", !!clientReady], ["Matter title", !!title.trim()], ["Practice area", !!practice.trim()], ["Other side named for conflict search", !!opposing.trim()]] as const).map(([label, done]) => (
              <li key={label} className="flex items-center gap-2 px-3.5 py-1.5">
                <Icon name={done ? "check_circle" : "radio_button_unchecked"} className={done ? "text-success" : "text-muted-foreground"} style={{ fontSize: 17 }} />{label}
              </li>
            ))}
          </ul>
          <p className="border-t border-border px-3.5 py-2 text-xs text-muted-foreground">A possible match or a required review holds the matter as pending until someone authorised decides.</p>
        </Panel>
        <ConflictPreview names={[...(addingClient ? [clientName.trim()] : []), ...opposing.split(/[;\n]+/).map((v) => v.trim())].filter((v) => v.length >= 2)} />
        {card.data && !card.isError && (
          <Panel title="Existing client" hint={card.data.client.name} testId="client-history"
            action={<Pill tone="wine">{card.data.active_matters} active</Pill>}>
            <div className="px-3.5 py-2.5">
              <Facts items={[
                ["Matters", `${card.data.matters_visible} you can see`],
                ["Partners", card.data.partners.join(", ") || "—"],
                ["Practices", card.data.practice_areas.join(", ") || "—"],
                ["Previous work", `${card.data.previous_work_documents} documents`],
              ]} />
            </div>
            <RecordLink to={`/clients/${encodeURIComponent(card.data.client.client_id)}`} title="Open client record" />
            {surface.ask && <RecordLink to={card.data.previous_work_link} title="Search previous work" detail="Ask the Firm, scoped to this client" />}
          </Panel>
        )}
      </aside>
    </form>
  );
}

const teamRoles = ["Counsel", "Associate", "Junior", "Paralegal", "Knowledge Manager"];

function matterRole(personRole: string) {
  const name = personRole.toLowerCase();
  return teamRoles.find((role) => name === role.toLowerCase()) ??
    (name.includes("partner") || name.includes("counsel") ? "Counsel" : name.includes("trainee") ? "Junior" : "Associate");
}

function OpenResult({ result, onResume }: { result: QuickOpenResult; onResume: (clientId: string, checkId: string) => void }) {
  const waitingForClient = result.status === "awaiting_conflict_clearance";
  const client = useClient(waitingForClient ? result.client_id ?? "" : "");
  const cleared = waitingForClient && !client.isError && client.data?.status === "active";
  const opened = result.status === "opened";
  const warnings = result.steps.filter((s) => s.error);
  return (
    <Section title={opened ? "Matter active" : cleared ? "Client cleared" : "Awaiting conflict clearance"}>
      <div className="space-y-4 p-5" role="status">
        <Status tone={opened || cleared ? "success" : "warning"}>{opened ? "Active" : cleared ? "Cleared" : "Pending review"}</Status>
        {result.can_view && result.matter_code && <p className="break-all font-mono-id text-xl">{result.matter_code}</p>}
        <p className="text-sm text-muted-foreground">{opened
          ? "The authorized team can now record time against this matter."
          : cleared ? "Review the saved details and submit to open this matter." : "Risk must clear the request before the matter can become active."}</p>
        {waitingForClient && <OpsMessage error={client.error} onRetry={() => void client.refetch()} />}
        {warnings.map((step, index) => <p className="text-sm" key={index}>{step.step === "billing" ? "Billing terms" : "A deadline"} needs review.</p>)}
        <div className="flex flex-wrap gap-2">
          {result.matter_id && result.can_view && <Action primary to={matterPath(result.matter_id)}>View matter</Action>}
          {cleared && result.client_id && result.check_id && <Button onClick={() => onResume(result.client_id!, result.check_id!)}>Resume matter intake</Button>}
          {waitingForClient && !cleared && !client.isError && <Button variant="outline" disabled={client.isFetching} onClick={() => void client.refetch()}>
            {client.isFetching ? "Checking…" : "Refresh clearance"}
          </Button>}
          {!result.matter_id && result.client_id && <Action to={`/clients/${encodeURIComponent(result.client_id)}`}>View client</Action>}
          {result.pending_id && <Action to={`/time?new=1&pending=${encodeURIComponent(result.pending_id)}`} icon="schedule">Record pending time</Action>}
          <Action to="/matters">Back to matters</Action>
        </div>
      </div>
    </Section>
  );
}

type ConflictHit = { kind: "existing_client" | "adverse_party"; query: string; name?: string; client_id?: string; matter_id?: string;
  matter_code?: string; title?: string; opposing_party?: string; client_name?: string; status?: string; score: number; shared_word?: string };

const normName = (v: string) => v.toLowerCase().replace(/[^a-z0-9]+/g, " ").replace(/\b(pvt|private|ltd|limited|llp|pte|inc|co)\b/g, "").trim();
const sameName = (h: ConflictHit) => h.score >= 0.99 || normName(h.query) === normName(h.opposing_party ?? h.name ?? "");

/** What the firm's records say about the names on this request, before it is saved. Nothing is decided here. */
function ConflictPreview({ names }: { names: string[] }) {
  const { identityKey } = useApp();
  const key = useDebounced(names.join("|"), 400);
  const q = useQuery({
    queryKey: [identityKey, "ops", "conflict-preview", key],
    queryFn: () => apiFetch<{ hits: ConflictHit[] }>(`/api/ops/conflicts/preview?${key.split("|").filter(Boolean).map((n) => `name=${encodeURIComponent(n)}`).join("&")}`),
    enabled: !!identityKey && key.length > 1,
    retry: false,
  });
  if (!names.length) return null;
  const hits = q.data?.hits ?? [];
  return (
    <Panel title="Conflict search" hint="Clients and other sides in the firm's records" testId="conflict-preview">
      {q.isPending || q.isFetching ? <p className="px-3.5 py-2.5 text-xs text-muted-foreground">Searching…</p>
        : q.isError ? <p className="px-3.5 py-2.5 text-xs text-muted-foreground">The search will run when you submit.</p>
        : hits.length === 0 ? <p className="px-3.5 py-2.5 text-[13px]">No matches found in searched records.</p>
        : (
          <ul className="divide-y divide-border/60 text-[13px]">
            {hits.slice(0, 8).map((h, i) => (
              <li key={i} className="px-3.5 py-2">
                <span className="font-semibold">{h.query}</span>{" "}
                {h.kind === "adverse_party"
                  ? <>is the other side in <Link className="text-wine underline" to={`/matters/${encodeURIComponent(h.matter_id ?? "")}`}>{h.title}</Link> for {h.client_name ?? "a client"}</>
                  : <>matches existing client <Link className="text-wine underline" to={`/clients/${encodeURIComponent(h.client_id ?? "")}`}>{h.name}</Link></>}
                <span className="ml-1 text-xs text-muted-foreground">({sameName(h) ? "same name" : h.shared_word ? `shares “${h.shared_word}”` : "similar name"})</span>
              </li>
            ))}
          </ul>
        )}
      <p className="border-t border-border px-3.5 py-2 text-xs text-muted-foreground">A match holds the matter as pending until someone authorised decides. Nothing is cleared automatically.</p>
    </Panel>
  );
}
