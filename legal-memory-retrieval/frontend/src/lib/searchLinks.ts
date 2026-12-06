/**
 * Where "ask the firm" leads. With the Assistant on, a question is asked in a conversation in Search mode; a build
 * with Ask the Firm alone keeps its own page.
 */
export type SearchAsk = {
  /** Asked at once. */
  q?: string;
  matterId?: string | null;
  /** The matter's number or code, for the stand-alone Ask page. */
  matterRef?: string | null;
  client?: string | null;
};

export function searchHref(surface: { assistant: boolean }, ask: SearchAsk = {}): string {
  const p = new URLSearchParams();
  if (!surface.assistant) {
    if (ask.q) p.set("q", ask.q);
    const scope = ask.client ?? ask.matterRef;
    if (scope) {
      p.set("scope", scope);
      p.set("scopeType", ask.client ? "client" : "matter");
    }
    return p.size ? `/ask?${p.toString()}` : "/ask";
  }
  p.set("mode", "search");
  if (ask.matterId) p.set("matter", ask.matterId);
  if (ask.client) p.set("client", ask.client);
  if (ask.q) {
    p.set("q", ask.q);
    p.set("send", "1");
  }
  return `/chat?${p.toString()}`;
}
