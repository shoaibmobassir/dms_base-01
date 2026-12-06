import { useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { AskResult, MatterCard, MatterDetail, TimelineEvent } from "@/api/types";
import { useMatter, useMatterActivity, useMatterRelated, useMatterTimeline, type MatterActivityItem } from "@/api/resources";
import { AIAnswer, AnswerActions, answerDocumentIds, useOpenCitedDocument } from "@/components/ai/AIAnswer";
import { Icon } from "@/components/common/primitives";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

/**
 * Ask the Firm result: one question, one page. The checked answer comes first; around it, every record the answer
 * rests on, each in its own section and each row a link to that record's page: the matter, its documents (cited ones
 * first, opening on the cited words), the parties and people, the dates that matter, related matters and what the
 * team did lately. Sections with nothing to show are left out rather than shown empty.
 */

type Doc = NonNullable<AskResult["panel"]>["documents"][number];

function Section({
  title,
  subtitle,
  action,
  children,
  testId,
  className,
}: {
  title: string;
  subtitle?: string;
  action?: ReactNode;
  children: ReactNode;
  testId: string;
  className?: string;
}) {
  return (
    <section className={cn("min-w-0 rounded-lg border border-border bg-card", className)} data-testid={testId}>
      <header className="flex items-start justify-between gap-3 px-5 pb-2 pt-4">
        <div className="min-w-0">
          <h2 className="font-display text-lg leading-tight text-ink">{title}</h2>
          {subtitle && <p className="mt-0.5 text-xs text-muted-foreground">{subtitle}</p>}
        </div>
        {action}
      </header>
      <div className="px-5 pb-4">{children}</div>
    </section>
  );
}

function SectionLink({ to, children, testId }: { to: string; children: ReactNode; testId?: string }) {
  return (
    <Link to={to} className="shrink-0 text-xs font-medium text-wine hover:underline" data-testid={testId}>
      {children}
    </Link>
  );
}

/** The first `first` rows, the rest behind one button. */
function More<T>({ items, first, render, noun, testId }: { items: T[]; first: number; render: (item: T, i: number) => ReactNode; noun: string; testId?: string }) {
  const [all, setAll] = useState(false);
  const shown = all ? items : items.slice(0, first);
  return (
    <>
      <ul className="divide-y divide-border/70">{shown.map(render)}</ul>
      {items.length > first && (
        <button
          type="button"
          onClick={() => setAll((v) => !v)}
          className="mt-2 w-full rounded-md border border-border py-1.5 text-xs font-medium text-foreground hover:bg-secondary"
          data-testid={testId}
        >
          {all ? "Show fewer" : `Show ${items.length - first} more ${noun}`}
        </button>
      )}
    </>
  );
}

function Pill({ children, tone = "muted" }: { children: ReactNode; tone?: "muted" | "wine" | "ok" }) {
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center rounded-full px-2 py-0.5 text-[11px] font-medium",
        tone === "wine" ? "bg-wine-soft text-wine" : tone === "ok" ? "bg-success-soft text-success-ink" : "bg-secondary text-muted-foreground",
      )}
    >
      {children}
    </span>
  );
}

function initials(name: string) {
  return name
    .split(/\s+/)
    .filter((w) => /^[A-Za-z]/.test(w))
    .slice(0, 2)
    .map((w) => w[0]!.toUpperCase())
    .join("");
}

function Avatar({ name }: { name: string }) {
  return (
    <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-wine-soft text-xs font-semibold text-wine" aria-hidden>
      {initials(name) || "?"}
    </span>
  );
}

// ── the matter the answer is about ────────────────────────────────────────────

/** What the answer rests on. Once it cites documents, the page lists those documents, their matters and the people on
 *  those matters, not everything retrieval looked at on the way (a firm-wide question would otherwise list matters
 *  and documents the answer never uses). The matter the question was asked about always stays. */
function focusOnCited(result: AskResult): AskResult {
  const panel = result.panel;
  if (!panel || result.abstained) return result;
  const cited = answerDocumentIds(result);
  const documents = panel.documents.filter((d) => d.cited || cited.has(d.document_id.toUpperCase()));
  if (!documents.length) return result;
  const matterIds = new Set(documents.map((d) => d.matter_id).filter(Boolean) as string[]);
  for (const m of panel.matters) if (m.relation === "asked") matterIds.add(m.matter_id);
  const onMatters = <T extends { matter_id: string }>(rows: T[]) => (matterIds.size ? rows.filter((r) => matterIds.has(r.matter_id)) : rows);
  // A person with no matter here stays when they wrote a cited document ("author of …").
  const titles = documents.map((d) => d.title).filter((t): t is string => !!t);
  const authorOfCited = (why?: string | null) => !!why && titles.some((t) => why.includes(t));
  return {
    ...result,
    matter_cards: result.matter_cards ? onMatters(result.matter_cards) : result.matter_cards,
    people: [],
    panel: {
      ...panel,
      // Matters linked to the one asked about stay for Related matters; they carry no cited documents.
      matters: panel.matters.filter((m) => matterIds.has(m.matter_id) || m.relation === "related"),
      documents,
      // Each person with only the matters shown here (the panel also counts the runners-up it looked at).
      people: matterIds.size
        ? panel.people
            .map((p) => ({ ...p, on_matters: p.on_matters.filter((m) => matterIds.has(m.matter_id)) }))
            .filter((p) => p.on_matters.length || authorOfCited(p.why))
        : panel.people,
    },
  };
}

function plural(n: number, noun: string) {
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

/** Cited documents per matter, for a page whose answer draws on several matters. */
function citedPerMatter(result: AskResult): Map<string, number> {
  const counts = new Map<string, number>();
  for (const d of result.panel?.documents ?? []) if (d.cited && d.matter_id) counts.set(d.matter_id, (counts.get(d.matter_id) ?? 0) + 1);
  return counts;
}

/** The matters the answer draws on; linked ones are listed under Related matters instead. */
function shownMatters(result: AskResult) {
  return (result.panel?.matters ?? []).filter((m) => m.relation !== "related");
}

function primaryMatter(result: AskResult): { id: string; card: MatterCard | null } | null {
  const cards = result.matter_cards ?? [];
  if (cards.length === 1) return { id: cards[0].matter_id, card: cards[0] };
  const matters = shownMatters(result);
  const asked = matters.filter((m) => m.relation === "asked");
  // The matter asked about, else the one matter every cited document belongs to.
  const one = asked.length === 1 ? asked[0] : !asked.length && matters.length === 1 ? matters[0] : null;
  if (one) return { id: one.matter_id, card: cards.find((c) => c.matter_id === one.matter_id) ?? null };
  return null;
}

/** The matter record in the card's shape, for a matter the answer did not carry a card for. */
function cardFromRecord(d: MatterDetail | undefined): MatterCard | null {
  if (!d) return null;
  const m = d.matter;
  return {
    matter_id: m.matter_id,
    matter_code: m.matter_code,
    matter_number: m.matter_number,
    title: m.title,
    client_name: m.client_name,
    opposing_party: m.opposing_party,
    practice_area: m.practice_area,
    status: m.status,
    court: m.court,
    opened_date: m.opened_date,
    claim_amount: m.claim_amount == null ? null : String(m.claim_amount),
    facts: m.facts,
    legal_issues: m.legal_issues,
    team: d.team.filter((t) => t.active !== false),
  };
}

function amount(v: unknown): string | null {
  if (v == null || v === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n.toLocaleString() : String(v);
}

function MatterSection({ result, matterId, card }: { result: AskResult; matterId: string | null; card: MatterCard | null }) {
  const detail = useMatter(matterId ?? "");
  const matters = shownMatters(result);
  if (!matterId) {
    // A client or firm-wide question: the matters it covers.
    const listed = matters.length ? matters : (result.matter_cards ?? []).map((c) => ({ ...c, relation: "asked", why: "" }));
    if (!listed.length) return null;
    const cited = citedPerMatter(result);
    return (
      <Section
        title={`Matters (${listed.length})`}
        subtitle={cited.size ? "The matters the cited documents belong to" : "The matters this answer draws on"}
        testId="ask-matters"
      >
        <More
          items={listed}
          first={5}
          noun="matters"
          render={(m) => (
            <li key={m.matter_id} className="py-2.5" data-testid="ask-matter">
              <Link to={`/matters/${m.matter_id}`} className="block text-sm font-medium text-foreground hover:text-wine">
                {m.title}
              </Link>
              <p className="text-xs text-muted-foreground">
                {[m.matter_code, m.client_name, m.status, cited.get(m.matter_id) ? plural(cited.get(m.matter_id)!, "cited document") : m.why]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </li>
          )}
        />
      </Section>
    );
  }
  const m = detail.data?.matter;
  const title = card?.title ?? m?.title ?? matterId;
  const facts = [...(card?.facts ?? m?.facts ?? [])].slice(0, 3);
  const issues = [...(card?.legal_issues ?? m?.legal_issues ?? [])].slice(0, 3);
  const rows: [string, ReactNode][] = [
    ["Client", m?.client_id ? <Link to={`/clients/${m.client_id}`} className="hover:text-wine">{card?.client_name ?? m.client_name}</Link> : card?.client_name],
    ["Against", card?.opposing_party ?? m?.opposing_party],
    ["Forum", card?.court ?? m?.court],
    ["Practice", card?.practice_area ?? m?.practice_area],
    ["Opened", card?.opened_date ? formatDate(card.opened_date) : m?.opened_date ? formatDate(m.opened_date) : null],
    ["Claim", amount(card?.claim_amount ?? m?.claim_amount)],
  ];
  return (
    <Section
      title="Matter"
      subtitle={[card?.matter_code ?? m?.matter_code, card?.status ?? m?.status].filter(Boolean).join(" · ")}
      action={<SectionLink to={`/matters/${matterId}`} testId="ask-open-matter">Open matter</SectionLink>}
      testId="ask-matter-summary"
    >
      <Link to={`/matters/${matterId}`} className="block font-display text-[17px] leading-snug text-ink hover:text-wine" data-testid="ask-matter">
        {title}
      </Link>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2">
        {rows.filter(([, v]) => v != null && v !== "").map(([label, value]) => (
          <div key={label} className="min-w-0">
            <dt className="text-[11px] uppercase tracking-wider text-muted-foreground">{label}</dt>
            <dd className="truncate text-sm text-foreground">{value}</dd>
          </div>
        ))}
      </dl>
      {(facts.length > 0 || issues.length > 0) && (
        <ul className="mt-3 space-y-1 border-t border-border/70 pt-3 text-sm text-foreground/85">
          {[...facts, ...issues].slice(0, 4).map((f) => (
            <li key={f} className="flex gap-2">
              <span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-muted-foreground" />
              <span className="line-clamp-2">{f}</span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

// ── documents ─────────────────────────────────────────────────────────────────

function DocumentsSection({ result, matterId, preliminary = false }: {
  result: AskResult;
  matterId: string | null;
  preliminary?: boolean;
}) {
  const open = useOpenCitedDocument(result);
  const refsByDoc = new Map<string, number[]>();
  for (const c of result.span_citations ?? []) {
    const id = String(c.document_id ?? "").toUpperCase();
    if (id && typeof c.ref === "number") refsByDoc.set(id, [...(refsByDoc.get(id) ?? []), c.ref]);
  }
  const citedIds = result.abstained ? new Set<string>() : answerDocumentIds(result);
  const docs: Doc[] = [...(result.panel?.documents ?? [])];
  if (!docs.length) {
    for (const s of result.sources ?? []) {
      const id = String(s.document_id ?? "");
      if (id && !docs.some((d) => d.document_id === id))
        docs.push({ document_id: id, title: String(s.title ?? id), document_type: (s.document_type as string) ?? null, why: "", cited: citedIds.has(id.toUpperCase()) });
    }
  }
  if (!docs.length) return null;
  const matterOrder = new Map((result.panel?.matters ?? []).map((m, i) => [m.matter_id, i]));
  const manyMatters = !matterId && new Set(docs.map((d) => d.matter_id).filter(Boolean)).size > 1;
  docs.sort(
    (a, b) =>
      Number(b.cited) - Number(a.cited) ||
      (manyMatters ? (matterOrder.get(a.matter_id ?? "") ?? 99) - (matterOrder.get(b.matter_id ?? "") ?? 99) : 0),
  );
  const cited = docs.filter((d) => d.cited).length;
  return (
    <Section
      title={preliminary ? "Candidate documents" : "Documents"}
      subtitle={
        preliminary
          ? "Retrieved while the answer is being checked"
          : cited
          ? `${cited} cited in the answer${manyMatters ? ", across several matters" : ""} · opens on the cited words`
          : "Found for this question"
      }
      action={matterId ? <SectionLink to={`/matters/${matterId}?tab=documents`}>All documents</SectionLink> : undefined}
      testId="ask-documents"
    >
      <More
        items={docs}
        first={6}
        noun="documents"
        testId="ask-more-documents"
        render={(d) => {
          const refs = refsByDoc.get(d.document_id.toUpperCase()) ?? [];
          return (
            <li key={d.document_id} className="flex items-start gap-3 py-2.5" data-testid="ask-document">
              <Icon name="description" className="mt-0.5 text-muted-foreground" style={{ fontSize: 18 }} aria-hidden />
              <div className="min-w-0 flex-1">
                <button
                  type="button"
                  onClick={() => open(d.document_id, d.title ?? undefined)}
                  className="block w-full truncate text-left text-sm font-medium text-foreground hover:text-wine"
                  title={d.title ?? d.document_id}
                >
                  {d.title ?? d.document_id}
                </button>
                <p className="truncate text-xs text-muted-foreground">
                  {manyMatters && d.matter_id && (
                    <>
                      <Link to={`/matters/${d.matter_id}`} className="font-medium text-foreground/80 hover:text-wine">
                        {d.matter_code ?? d.matter_id}
                      </Link>
                      {" · "}
                    </>
                  )}
                  {[d.doc_number ? `#${d.doc_number}` : null, d.document_type,
                    d.doc_date ? formatDate(d.doc_date) : null, d.author_name].filter(Boolean).join(" · ")}
                </p>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                {d.cited ? <Pill tone="wine">{refs.length ? `Cited ${refs.map((r) => `[${r}]`).join(" ")}` : "Cited"}</Pill> : null}
                <Link
                  to={`/documents/${encodeURIComponent(d.document_id)}`}
                  className="rounded p-1 text-muted-foreground hover:bg-secondary hover:text-foreground"
                  title="Open the document page"
                  aria-label={`Open ${d.title ?? d.document_id}`}
                >
                  <Icon name="open_in_new" style={{ fontSize: 16 }} />
                </Link>
              </div>
            </li>
          );
        }}
      />
    </Section>
  );
}

// ── people and parties ────────────────────────────────────────────────────────

type PersonRow = { member_id: string; name: string; role?: string | null; detail?: string | null; tag?: string | null };

function PeopleSection({ result, card, matterId }: { result: AskResult; card: MatterCard | null; matterId: string | null }) {
  const people = new Map<string, PersonRow>();
  // The same matter label the Matters list and the document rows use.
  const label = new Map((result.panel?.matters ?? []).map((m) => [m.matter_id, m.matter_code]));
  for (const t of card?.team ?? []) people.set(t.member_id, { member_id: t.member_id, name: t.name, role: t.role, detail: t.office, tag: t.role_on_matter });
  for (const p of result.panel?.people ?? []) {
    if (!people.has(p.member_id))
      people.set(p.member_id, {
        member_id: p.member_id,
        name: p.name,
        role: p.role,
        detail: card || !p.on_matters.length ? p.why : p.on_matters.map((m) => label.get(m.matter_id) ?? m.matter_code).join(", "),
        tag: p.on_matters[0]?.role_on_matter,
      });
  }
  for (const p of (result.people as PersonRow[] | undefined) ?? []) {
    if (p?.member_id && !people.has(p.member_id)) people.set(p.member_id, { member_id: p.member_id, name: p.name, role: p.role });
  }
  const rows = [...people.values()].sort((a, b) => Number(/lead/i.test(b.tag ?? "")) - Number(/lead/i.test(a.tag ?? "")));
  const parties = [
    card?.client_name ? { name: card.client_name, tag: "Client" } : null,
    card?.opposing_party ? { name: card.opposing_party, tag: "Opposing party" } : null,
  ].filter(Boolean) as { name: string; tag: string }[];
  if (!rows.length && !parties.length) return null;
  return (
    <Section
      title="People and parties"
      subtitle={card ? "Who the matter involves and who works on it" : "Who works on the matters the answer cites"}
      action={matterId ? <SectionLink to={`/matters/${matterId}?tab=people`}>Team</SectionLink> : undefined}
      testId="ask-people"
    >
      {parties.length > 0 && (
        <ul className="divide-y divide-border/70 border-b border-border/70" data-testid="ask-parties">
          {parties.map((p) => (
            <li key={p.tag} className="flex items-center gap-3 py-2.5">
              <Avatar name={p.name} />
              <span className="min-w-0 flex-1 truncate text-sm font-medium text-foreground">{p.name}</span>
              <Pill>{p.tag}</Pill>
            </li>
          ))}
        </ul>
      )}
      <More
        items={rows}
        first={5}
        noun="people"
        render={(p) => (
          <li key={p.member_id} data-testid="ask-person">
            <Link to={`/people/${p.member_id}`} className="group flex items-center gap-3 py-2.5">
              <Avatar name={p.name} />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium text-foreground group-hover:text-wine">{p.name}</span>
                <span className="block truncate text-xs text-muted-foreground">{[p.role, p.detail].filter(Boolean).join(" · ")}</span>
              </span>
              {p.tag && <Pill tone={/lead/i.test(p.tag) ? "wine" : "muted"}>{p.tag}</Pill>}
            </Link>
          </li>
        )}
      />
    </Section>
  );
}

// ── dates ─────────────────────────────────────────────────────────────────────

type DateRow = { key: string; date: string; title: string; kind: string; docId?: string | null; due: boolean };

function DatesSection({ result, matterId, card }: { result: AskResult; matterId: string | null; card: MatterCard | null }) {
  const timeline = useMatterTimeline(matterId ?? "", !!matterId);
  const open = useOpenCitedDocument(result);
  const today = new Date().toISOString().slice(0, 10);
  const rows: DateRow[] = [];
  for (const d of card?.deadlines ?? []) {
    rows.push({ key: `d:${d.title}:${d.due_date}`, date: d.due_date, title: d.title, kind: d.kind ?? "Deadline", due: true });
  }
  // Entries people made (hearings, orders, correspondence); document dates are in the documents section.
  for (const t of (timeline.data ?? []) as TimelineEvent[]) {
    if (t.source === "entry" && t.date) rows.push({ key: `e:${t.event_id ?? t.event}:${t.date}`, date: t.date, title: t.event, kind: t.doc_type, docId: t.doc_id, due: false });
  }
  if (!rows.length) return null;
  // What is coming first (soonest), then what happened (latest first).
  const upcoming = rows.filter((r) => r.date >= today).sort((a, b) => a.date.localeCompare(b.date));
  const past = rows.filter((r) => r.date < today).sort((a, b) => b.date.localeCompare(a.date));
  return (
    <Section
      title="Important dates"
      subtitle={upcoming.length ? `${upcoming.length} coming up` : "Recorded on the matter"}
      action={<SectionLink to={matterId ? `/matters/${matterId}?tab=deadlines` : "/calendar"}>All dates</SectionLink>}
      testId="ask-dates"
    >
      <More
        items={[...upcoming, ...past]}
        first={5}
        noun="dates"
        render={(r) => {
          const body = (
            <>
              <span className="w-[5.5rem] shrink-0 font-mono text-xs text-muted-foreground">{formatDate(r.date)}</span>
              <span className="min-w-0 flex-1 truncate text-sm text-foreground">{r.title}</span>
              <Pill tone={r.date >= today ? "wine" : "muted"}>{r.kind}</Pill>
            </>
          );
          return (
            <li key={r.key} data-testid="ask-date">
              {r.docId ? (
                <button type="button" onClick={() => open(r.docId!)} className="flex w-full items-center gap-3 py-2.5 text-left hover:text-wine">
                  {body}
                </button>
              ) : (
                <Link to={`/matters/${matterId}?tab=${r.due ? "deadlines" : "timeline"}`} className="flex items-center gap-3 py-2.5 hover:text-wine">
                  {body}
                </Link>
              )}
            </li>
          );
        }}
      />
    </Section>
  );
}

// ── related matters and recent activity ───────────────────────────────────────

function RelatedSection({ result, matterId }: { result: AskResult; matterId: string }) {
  const related = useMatterRelated(matterId);
  const rows = new Map<string, { matter_id: string; title: string; code?: string | null; why: string }>();
  for (const m of result.panel?.matters ?? []) {
    if (m.matter_id !== matterId) rows.set(m.matter_id, { matter_id: m.matter_id, title: m.title, code: m.matter_code, why: m.why });
  }
  for (const r of related.data ?? []) {
    if (!rows.has(r.matter_id)) rows.set(r.matter_id, { matter_id: r.matter_id, title: r.title, code: r.matter_code, why: (r.relation ?? "related").replace(/_/g, " ") });
  }
  if (!rows.size) return null;
  return (
    <Section
      title="Related matters"
      subtitle="Linked on the matter record"
      action={<SectionLink to={`/matters/${matterId}?tab=related`}>All related</SectionLink>}
      testId="ask-related"
    >
      <More
        items={[...rows.values()]}
        first={4}
        noun="matters"
        render={(r) => (
          <li key={r.matter_id} data-testid="ask-related-matter">
            <Link to={`/matters/${r.matter_id}`} className="group block py-2.5">
              <span className="block truncate text-sm font-medium text-foreground group-hover:text-wine">{r.title}</span>
              <span className="block truncate text-xs text-muted-foreground">{[r.code, r.why].filter(Boolean).join(" · ")}</span>
            </Link>
          </li>
        )}
      />
    </Section>
  );
}

const ACTIVITY: Record<string, [string, string]> = {
  "upload.create": ["Uploaded", "upload_file"],
  "upload.process": ["Uploaded", "upload_file"],
  "document.version": ["New version", "note_add"],
  "document.edit": ["Edited", "edit_document"],
  "document.download": ["Downloaded", "download"],
  "export.bundle": ["Exported a bundle", "folder_zip"],
  "chat.prompt": ["Asked the Assistant", "chat"],
  "matter.create": ["Opened the matter", "create_new_folder"],
  "matter.update": ["Updated the matter", "edit"],
  "matter.team.set": ["Changed the team", "group"],
  "matter.team.remove": ["Changed the team", "group"],
  "matter.event.add": ["Added a date", "event"],
  "matter.event.update": ["Changed a date", "event"],
  "matter.event.delete": ["Removed a date", "event_busy"],
  "matter.argument.add": ["Added an argument", "gavel"],
  "matter.argument.update": ["Changed an argument", "gavel"],
  "matter.argument.delete": ["Removed an argument", "gavel"],
  "matter.link": ["Linked a matter", "link"],
  "matter.unlink": ["Unlinked a matter", "link_off"],
};

function ago(iso: string) {
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60_000);
  if (mins < 60) return `${Math.max(1, mins)}m ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  return days < 30 ? `${days}d ago` : formatDate(iso);
}

function ActivitySection({ result, matterId }: { result: AskResult; matterId: string }) {
  const activity = useMatterActivity(matterId);
  const open = useOpenCitedDocument(result);
  // Consecutive entries of the same kind by the same person read as one line ("Uploaded · 3").
  const items: (MatterActivityItem & { count: number })[] = [];
  for (const a of (activity.data ?? []) as MatterActivityItem[]) {
    const last = items[items.length - 1];
    const label = (x: MatterActivityItem) => (ACTIVITY[x.action] ?? [x.action])[0];
    if (last && label(last) === label(a) && last.member_id === a.member_id && last.object_type !== "document") last.count += 1;
    else items.push({ ...a, count: 1 });
  }
  if (!items.length) return null;
  return (
    <Section title="Recent activity" subtitle="What the team did on this matter" action={<SectionLink to={`/matters/${matterId}`}>Matter</SectionLink>} testId="ask-activity">
      <More
        items={items}
        first={5}
        noun="events"
        render={(a) => {
          const [label, icon] = ACTIVITY[a.action] ?? [a.action.replace(/[._]/g, " "), "history"];
          const isDoc = a.object_type === "document" && a.object_id;
          return (
            <li key={a.seq} className="flex items-start gap-3 py-2.5" data-testid="ask-activity-item">
              <Icon name={icon} className="mt-0.5 text-muted-foreground" style={{ fontSize: 18 }} aria-hidden />
              <div className="min-w-0 flex-1 text-sm">
                <span className="text-foreground">{label}</span>
                {a.count > 1 && <span className="ml-1 text-xs text-muted-foreground">· {a.count}</span>}
                {isDoc && (
                  <button type="button" onClick={() => open(a.object_id!)} className="ml-1 font-mono text-xs text-wine hover:underline">
                    {a.object_id}
                  </button>
                )}
                <span className="block truncate text-xs text-muted-foreground">
                  {a.member_id ? (
                    <Link to={`/people/${a.member_id}`} className="hover:text-wine">{a.member_name ?? a.member_id}</Link>
                  ) : (
                    a.member_name
                  )}
                </span>
              </div>
              <span className="shrink-0 text-xs text-muted-foreground">{ago(a.occurred_at)}</span>
            </li>
          );
        }}
      />
    </Section>
  );
}

// ── the page ──────────────────────────────────────────────────────────────────

export function AskResults({
  result: given,
  question,
  onRetry,
  narrow,
  pending,
  rail = false,
  compact = false,
}: {
  result: AskResult;
  question: string;
  onRetry: () => void;
  narrow: boolean;
  /** Recent questions take a column beside the page, so the two columns here start at a wider screen. */
  rail?: boolean;
  /** While the answer is written and checked: shown in its place; the records found so far are shown around it. */
  pending?: ReactNode;
  /** Inside a conversation: one column, with the matter, people and dates folded away until asked for. */
  compact?: boolean;
}) {
  const [more, setMore] = useState(false);
  const result = useMemo(() => focusOnCited(given), [given]);
  // A no-match answer: the records found on the way are not evidence, so nothing is listed beside it.
  const nothingMatched = result.status === "not_found" || result.reason === "no_matching_matter" || result.reason === "scope_not_found";
  // Retrieved candidates can be useful during the search. Once verification
  // abstains, don't present those candidates as records the answer draws on.
  const showRecords = !nothingMatched && !result.abstained;
  const found = showRecords && !pending ? primaryMatter(result) : null;
  const record = useMatter(found && !found.card ? found.id : "");
  const primary = found && { id: found.id, card: found.card ?? cardFromRecord(record.data) };
  const answer = (
    <section className="min-w-0 rounded-lg border border-border bg-card p-5" data-testid="ask-answer-section">
      {pending ?? <AIAnswer result={result} onRetry={onRetry} />}
      {!pending && !result.abstained && (
        <div className="mt-6">
          <AnswerActions result={result} question={question} inConversation={compact} />
        </div>
      )}
    </section>
  );
  // A text lookup is itself the list of records: nothing goes beside it.
  if (!showRecords || (!pending && result.reason === "text_lookup")) return <div data-testid="ask-results">{answer}</div>;
  if (pending) return (
    <div className="space-y-5" data-testid="ask-results">
      {answer}
      <DocumentsSection result={result} matterId={null} preliminary />
    </div>
  );
  if (compact) return (
    <div className="space-y-3" data-testid="ask-results">
      {answer}
      <DocumentsSection result={result} matterId={primary?.id ?? null} />
      <button type="button" onClick={() => setMore((v) => !v)} aria-expanded={more} data-testid="search-more"
        className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-xs font-medium text-muted-foreground hover:bg-secondary hover:text-foreground">
        <Icon name={more ? "expand_less" : "expand_more"} style={{ fontSize: 16 }} aria-hidden />
        {more ? "Hide" : "Show"} the matter, people and dates
      </button>
      {more && (
        <div className="space-y-3">
          <MatterSection result={result} matterId={primary?.id ?? null} card={primary?.card ?? null} />
          <PeopleSection result={result} card={primary?.card ?? null} matterId={primary?.id ?? null} />
          <DatesSection result={result} matterId={primary?.id ?? null} card={primary?.card ?? null} />
          {primary && <RelatedSection result={result} matterId={primary.id} />}
          {primary && <ActivitySection result={result} matterId={primary.id} />}
        </div>
      )}
    </div>
  );
  // Left: the answer, then what it rests on (documents, people). Right: the matter and what surrounds it. Each
  // column is a stack, so a section with nothing to show leaves no hole.
  return (
    <div
      className={cn("grid gap-5", !narrow && (rail ? "xl:grid-cols-[minmax(0,1fr)_320px]" : "lg:grid-cols-12"))}
      data-testid="ask-results"
    >
      <div className={cn("min-w-0 space-y-5", !narrow && !rail && "lg:col-span-8")}>
        {answer}
        <div className={cn("grid gap-5", !narrow && (rail ? "2xl:grid-cols-2" : "xl:grid-cols-2"))}>
          <div className="min-w-0 empty:hidden">
            <DocumentsSection result={result} matterId={primary?.id ?? null} />
          </div>
          <div className="min-w-0 empty:hidden">
            <PeopleSection result={result} card={primary?.card ?? null} matterId={primary?.id ?? null} />
          </div>
        </div>
      </div>
      <div className={cn("min-w-0 space-y-5", !narrow && !rail && "lg:col-span-4")}>
        <MatterSection result={result} matterId={primary?.id ?? null} card={primary?.card ?? null} />
        <DatesSection result={result} matterId={primary?.id ?? null} card={primary?.card ?? null} />
        {primary && <RelatedSection result={result} matterId={primary.id} />}
        {primary && <ActivitySection result={result} matterId={primary.id} />}
      </div>
    </div>
  );
}
