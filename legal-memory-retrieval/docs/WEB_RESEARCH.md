# Web research (plan 38, phase 4)

The web as a governed source for the Assistant. Off unless a firm turns it on. Plan: `docs/plan/38_beyond_mike/05`.

## Switching it on

- Deployment: `WEB_PROVIDER=auto` (default). With `FIRECRAWL_API_KEY` and `LANGSEARCH_API_KEY` both set, the forum's
  official sites (and `site:` queries) are searched with Firecrawl, the open web with LangSearch, and Firecrawl reads
  pages; with one key, that provider does everything it can (LangSearch alone reads only the pages it just found, from
  the text it returned). `FIRECRAWL_BASE_URL` for a firm's own Firecrawl service; `WEB_PROVIDER=firecrawl|langsearch`
  to force one; `WEB_PROVIDER=fake` for development (fixed pages, no network). Without a key it stays off.
- Why the split (measured 2026-11-05 on Indian questions): LangSearch's index of court and regulator sites is mostly
  navigation pages; Firecrawl's search of them returns orders and judgments. Official-first results must also be about
  the question (`web_tools.relevant`: the site's own name does not count as a match).
- Firm settings (Settings → Web research): `web.mode` off / suggest / auto; `web.daily_budget`; `web.official_domains`;
  `web.blocked_domains`; `web.public_names` (names that may be searched although they belong to a matter).
- Per matter: `matters.no_external_research` — nothing about the matter is searched.

## A turn

The turn plan decides `sources.web`: off (setting, provider, matter opt-out), **on** when the lawyer asks for the web
or the firm allows auto and the question needs current outside facts, **suggest** otherwise when current facts would
help (the Assistant offers to search). Only an "on" turn gets the tools:

- `search_web(query, recency?, official_only?)` → the outbound guard (`app/research/web/guard.py`) refuses a query
  naming a client, party, person or matter of the scoped matters or of any restricted matter the member can see, and
  strips e-mails, phone and ID numbers. Every query, sent or refused, is in `web_queries` (refusals record how many
  names, never which). Up to 8 hits with publisher and an `official` flag; blocked sites are dropped.
- `read_web_page(hit_id)` → only pages found by this turn's searches (links inside pages cannot be followed); the page
  is saved in `web_snapshots` (text under its hash, reused for 24 h), joins the turn's documents as doc-N, and enters
  the prompt fenced as untrusted. Its quotes are checked like any document's.
- After a page is read, tools that change documents or make files are refused for the rest of the turn.
- Limits per answer: 3 searches, 5 pages (`WEB_SEARCHES_PER_TURN`, `WEB_READS_PER_TURN`); firm daily budget.

## Citations

A web citation's `document_id` is the snapshot id (`WEB-…`). The citation panel opens `GET /api/web/snapshots/{id}`
(the person who read it, or people who can open its matter): the page as read, "Official publisher" or "Web source —
not a verified authority", the publisher, when it was read, and the live page link.

## Firecrawl

Called over its REST API (`POST /v2/search`, `POST /v2/scrape`) with httpx; no SDK or Firecrawl code (the server is
AGPL-3.0 and stays a separate service). The default search timeout is 12 s; reads normally get 15 s and PDF reads get
45 s, with one retry when Firecrawl requests more time (capped at 90 s). A failure tells the model to answer from
firm sources and say so.

Forum: when the turn's forum is known, search goes to that legal system's official sites first and the open web
only makes up fewer than three hits; `official_only` keeps to official sites. The composer's **Web** chip shows on /
offered / off with the plan's reason; the lawyer can turn it on or off for the conversation (`plan_choices.web`),
always within the firm's setting and the matter's opt-out.

Eval: `evals/web_research_eval.py` (manual, live API; the real gate needs a Firecrawl key on a staging firm). Smoke run
with the fake provider: 1/1 official cited, 4/4 web quotes verified, 0 leaks in 3 outbound queries.

Not yet: a confirm card to send a generalised query instead of refusing, a live-page change check, and a passing
real-key eval. The recorded six-question run cited official sources in 2/6 answers, below the 0.80 target; two turns
were cut off by model quota errors. Repeat with adequate quota before judging the gate.
