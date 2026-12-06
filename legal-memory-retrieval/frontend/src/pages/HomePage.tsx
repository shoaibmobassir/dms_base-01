import { searchHref } from "@/lib/searchLinks";
import { useMediaQuery } from "@/lib/use-media-query";
import { useSurface } from "@/api/surface";
import { Link } from "react-router-dom";
import { Action, EmptyState, PageHeader, SectionLabel } from "@/components/common/primitives";
import { AskComposer } from "@/components/ai/AskComposer";
import { useQuery } from "@tanstack/react-query";
import { listAskHistory, useQuestionIdeas } from "@/api/ask";
import { useHomeStats, useRecentConversations } from "@/api/resources";
import { formatDate } from "@/lib/format";
import { useApp } from "@/context/AppContext";
import { MyWork } from "@/components/home/MyWork";
import { PickUp } from "@/components/home/PickUp";

function greeting() {
  const h = new Date().getHours();
  if (h < 12) return "Good morning";
  if (h < 18) return "Good afternoon";
  return "Good evening";
}

export function HomePage() {
  const isMd = useMediaQuery("(min-width: 768px)");
  const { me, identityKey } = useApp();
  const ideas = useQuestionIdeas(3);
  const recent = useRecentConversations();
  const surface = useSurface();
  const questions = useQuery({ queryKey: [identityKey, "ask-history"], queryFn: () => listAskHistory(), enabled: !!identityKey });
  const first = me?.name.split(" ")[0];
  const counts = useHomeStats().data?.counts;

  return (
    <div className="space-y-12">
      <PageHeader
        title={first ? `${greeting()}, ${first}` : greeting()}
        actions={
          <>
            {surface.assistant ? (
              <Action to="/chat" icon="edit_note" testId="home-assistant">
                New Assistant conversation
              </Action>
            ) : (
              surface.ask && (
                <Action to="/ask" icon="manage_search" testId="home-ask">
                  Ask the Firm
                </Action>
              )
            )}
          </>
        }
      />

      {/* On a phone the sample questions would push what needs you below the first screen. */}
      {surface.ask && (
        <AskComposer examples={isMd ? ideas : undefined} placeholder="Ask anything about the firm's work…"
          hrefFor={(q) => searchHref(surface, { q })} />
      )}

      {counts && counts.matters === 0 && (
        <EmptyState
          icon="gavel"
          title="You are not on any matter yet"
          description="Open a matter to start filing documents, tracking court dates and asking the firm about its work."
          action={
            <Action to="/matters?new=1" primary icon="add" testId="home-new-matter">
              New matter
            </Action>
          }
        />
      )}

      <MyWork />

      <PickUp />

      <section className="grid grid-cols-[minmax(0,1fr)] gap-10 md:grid-cols-2">
        {/* With the Assistant on, questions are conversations: they are listed there. */}
        {!surface.assistant && <RecentList
          label="Your recent questions"
          testId="home-recent-questions"
          more={{ to: "/ask", text: "Ask the Firm" }}
          empty="Questions you ask the firm appear here."
          items={(questions.data?.items ?? []).slice(0, 4).map((h) => ({
            key: h.id,
            to: `/ask?${new URLSearchParams({ q: h.query, ...(h.scope ? { scope: h.scope, scopeType: h.scope_type ?? "auto" } : {}) })}`,
            title: h.query,
            meta: [formatDate(h.asked_at), h.scope].filter(Boolean).join(" · "),
          }))}
        />}
        {surface.assistant && (
          <RecentList
            label="Your recent conversations"
            testId="home-recent-conversations"
            more={{ to: "/chat?history=open", text: "All conversations" }}
            empty="Assistant conversations appear here."
            items={(recent.data ?? []).slice(0, 4).map((c) => ({
              key: c.id,
              to: `/chat/${c.id}`,
              title: c.title || "Untitled conversation",
              meta: formatDate(c.updated_at),
            }))}
          />
        )}
      </section>
    </div>
  );
}

function RecentList({
  label,
  items,
  more,
  empty,
  testId,
}: {
  label: string;
  items: { key: string; to: string; title: string; meta: string }[];
  more: { to: string; text: string };
  empty: string;
  testId: string;
}) {
  return (
    <div data-testid={testId}>
      <SectionLabel
        right={
          <Link to={more.to} className="text-xs font-semibold text-wine hover:underline">
            {more.text}
          </Link>
        }
      >
        {label}
      </SectionLabel>
      {items.length === 0 ? (
        <p className="text-sm text-muted-foreground">{empty}</p>
      ) : (
        <ul className="space-y-px">
          {items.map((it) => (
            <li key={it.key}>
              <Link to={it.to} className="block border-b border-border py-2.5 transition-colors hover:bg-secondary/60">
                <span className="line-clamp-2 text-sm text-foreground">{it.title}</span>
                <span className="block text-xs text-muted-foreground">{it.meta}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
