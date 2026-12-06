---
version: 1
slug: "src-app-tsx"
primary_target: "src/App.tsx"
related_targets: []
---

Scope: the whole signed-in Precentis app (shell, Home, matters, clients, documents, Ask, Assistant, time, billing, intake). Mode: Operate.
Audience: lawyers in Indian firms between calls; associates daily, partners and finance for decisions and money.
Constraint: built on Astryx components, Precentis theme (wine accent #7c043c on white, warm grey neutral, Inter, compact).

## Direction contract

THESIS: One calm desk. Every screen opens on the person's next action, not a dashboard of totals; the category default (KPI tiles over everything, 20-item sidebar) is refused.
OWN-WORLD: White page, warm-grey hairlines, a single wine accent reserved for the primary action, current place and links; Inter throughout with tabular figures; dense rows, not card grids.
STORY: Home answers "what do I do now" (ask, decide, record, go to a matter). Matters, clients and documents are rows that open records. Money lives in Billing, decisions in Inbox.
FIRST VIEWPORT: Home shows a composer to ask the firm or the assistant, then the person's queue of decisions and today's dates, then their matters.
SIGNATURE: the assistant answers with live, interactive record cards (OpenUI) built from the firm's own data, with sources.
RISK: Astryx is beta; legacy screens keep shadcn primitives restyled through the token bridge until rebuilt.
