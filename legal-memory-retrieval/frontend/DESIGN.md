# Precentis design — Astryx, wine on white

Rebuilt 2026-12-03 on Meta's Astryx design system (`@astryxdesign/core`, MIT). The earlier cream "Wine / Ink / Paper"
editorial look (DM Serif, Manrope) is retired; the brand keeps its wine.

## Foundations

- **Theme:** `themes/precentis/` (made with `npx astryx experimental theme editor`, extends `neutral`). Change it only
  with the editor (`editor set precentis …`, then `editor show precentis --png` and look). The app copy in
  `src/themes/precentis/` is generated; never edit it by hand.
- **Colour (Restrained):** white page in light mode, warm grey neutral `#77706f`, one accent: wine `#7c043c`
  (dark mode `#b94c70`). Wine is for the primary action, the current place and links only. Status colours are pale
  fills with dark text (badges).
- **Type:** Inter (self-hosted) for everything; tabular figures for money, hours and dates. Page title 22px semibold,
  section head 14px semibold, body 13–15px. No display serif.
- **Density:** `spacing compact`, corners 6px (containers 7px).
- **Cascade:** `src/layers.css` declares `reset, tw-preflight, astryx-base, astryx-theme`; Tailwind 3 preflight sits in
  `tw-preflight`, utilities stay unlayered (they still win).
- **Legacy bridge:** `src/index.css` maps the old token names (`--background`, `--wine`, `--card`, `--border`…) onto the
  theme's tokens, so screens not yet rebuilt follow the theme in both modes.

## Shell

Astryx `AppShell` + `SideNav` (resizable, collapsible; phone drawer) + a 48px header in the content column
(breadcrumbs, ⌘K search, Record time, notices, account menu with appearance and dev persona switch).

Navigation (one name per place):
- Start: Home, Inbox (notices + updates + agent proposals), Assistant, Ask the Firm
- Work: Matters, Clients, Documents, Calendar
- Practice: Time, Billing (approve, unbilled, all bills, payments), Intake
- Library (folded): Projects, My library, Templates, Arguments, People, Firm overview
- Footer: Admin, Settings. A primary "New" menu sits under the firm name.

## Page vocabulary (`src/components/ux/ui.tsx`)

`PageTitle` (title, one line of context, actions, tabs) · `SectionHead` (name, count, one link) · `Block` (one bordered
container of rows — never a grid of cards) · `Figure`/`FigureRow` (figures in one hairline band; each opens its
records) · `Quiet` (a plain sentence for empty, with the next step) · `RowsLoading` (skeleton rows).
Rows use Astryx `List`/`ListItem` and `Table` (compact density). Status uses Astryx `Badge`.

The MatterOps kit (`components/ops/kit.tsx`) renders on Astryx `TabList` and `Badge`.

## Generated UI (OpenUI)

The Assistant shows two kinds of generated view inline in its reply (`OpenUIView` in `src/ops/openui/OpsCanvas.tsx`):
- **Live record cards** from `practice_*` tools (receivables, unbilled work, matters, bills, deadlines, hours, client
  billing). The server renders them from the records; the model only writes a short framing.
- **Layouts** the model chooses with `present_view`: Checklist, Timeline, Facts, Columns, Bullets, Table, StatRow.
  The server rewrites keyword arguments into position, joins multi-line statements, names `doc-N` labels and turns
  any button whose target was not in this turn's data into plain text. Buttons only navigate or ask the person to
  confirm; nothing changes records on its own.

## Motion and states

Motion only for state (150–250 ms). Every list has loading (skeleton rows), empty (a sentence and what to do) and error
(message + retry) states. Respect `prefers-reduced-motion`.
