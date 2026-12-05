/**
 * MatterOps generative-UI library: the components the model (or the server) may emit as OpenUI Lang (plan 48, 3.6).
 *
 * This file is the single source of truth. It holds only names, descriptions and zod props — no React — so
 * `scripts/openui-export.mjs` can bundle it in Node and write the system prompt and the positional argument order the
 * Python side uses (app/ops/openui/library.json). Prop ORDER matters: OpenUI Lang arguments are positional.
 *
 * Hard rules: money arrives as display strings the server formatted (the model never does arithmetic); every action is
 * an op + target id the host app confirms and sends to the same permission-checked API as the static screens.
 */
import { z } from "zod/v4";

export const OPS = [
  "open_draft", "view_matter", "view_client", "view_invoice", "submit_invoice", "approve_invoice", "record_payment",
  "convert_pending", "draft_invoice", "ask_memory", "open_link",
] as const;

const tone = z.enum(["neutral", "muted", "success", "warning", "danger"]);

export const specs = {
  Stack: { description: "Vertical stack of blocks. Use as root.", props: z.object({ children: z.array(z.any()) }) },
  Heading: { description: "Section heading.", props: z.object({ text: z.string(), level: z.number().optional() }) },
  Note: { description: "A short paragraph; tone colours it.", props: z.object({ text: z.string(), tone: tone.optional() }) },
  Stat: {
    description: "One metric: label and an already-formatted value.",
    props: z.object({ label: z.string(), value: z.string(), hint: z.string().optional(), tone: tone.optional() }),
  },
  StatRow: { description: "A row of Stat.", props: z.object({ stats: z.array(z.any()) }) },
  Table: {
    description: "A plain table. rows are arrays of display strings in column order.",
    props: z.object({
      columns: z.array(z.string()), rows: z.array(z.array(z.string())), caption: z.string().optional(),
      rowLinks: z.array(z.string()).optional(),
    }),
  },
  Bullets: {
    description: "A list of short strings; ordered numbers them.",
    props: z.object({ items: z.array(z.string()), ordered: z.boolean().optional() }),
  },
  CheckItem: {
    description: "One step or condition in a Checklist.",
    props: z.object({ text: z.string(), done: z.boolean().optional(), detail: z.string().optional() }),
  },
  Checklist: { description: "Steps or conditions with done / not done.", props: z.object({ items: z.array(z.any()) }) },
  TimelineEvent: {
    description: "One dated event in a Timeline (date as written in the sources).",
    props: z.object({ date: z.string(), title: z.string(), detail: z.string().optional() }),
  },
  Timeline: { description: "A chronology of events, oldest first.", props: z.object({ events: z.array(z.any()) }) },
  Facts: {
    description: "Label/value pairs, e.g. [[\"Forum\",\"Delhi High Court\"],[\"Stage\",\"Pleadings\"]].",
    props: z.object({ pairs: z.array(z.array(z.string())) }),
  },
  Columns: { description: "Two or three Stack children side by side, for comparisons.", props: z.object({ children: z.array(z.any()) }) },
  ActionButton: {
    description: `A button the lawyer clicks; the app asks to confirm, then performs it. op is one of: ${OPS.join(", ")}. target is the id (matter, invoice, draft, client, pending) or a path for open_link.`,
    props: z.object({ label: z.string(), op: z.enum(OPS), target: z.string(), primary: z.boolean().optional() }),
  },
  DraftMatterCard: {
    description: "A matter ready to open: what was understood from the instruction, and what is missing.",
    props: z.object({
      title: z.string(), client: z.string(), clientStatus: z.enum(["existing", "new", "unknown"]), practiceArea: z.string(),
      matterType: z.string(), codePreview: z.string().optional(), lead: z.string().optional(), team: z.array(z.string()).optional(),
      billing: z.string().optional(), opposing: z.array(z.string()).optional(), missing: z.array(z.string()).optional(),
      actions: z.array(z.any()).optional(),
    }),
  },
  ClientMatchBanner: {
    description: "The client already exists: their history with the firm and the way to previous work.",
    props: z.object({
      client: z.string(), clientId: z.string(), activeMatters: z.number(), totalMatters: z.number(),
      partners: z.array(z.string()), previousWorkDocuments: z.number(), practiceAreas: z.array(z.string()).optional(),
    }),
  },
  ConflictFlag: {
    description: "A possible conflict to surface to Risk (never a decision).",
    props: z.object({ query: z.string(), kind: z.string(), detail: z.string(), reference: z.string().optional() }),
  },
  ConflictList: {
    description: "Possible conflicts found. Shown for the conflict team; nothing is cleared here.",
    props: z.object({ flags: z.array(z.any()), note: z.string().optional() }),
  },
  PendingTimeConvert: {
    description: "Time recorded against a pending matter that can move to the opened matter.",
    props: z.object({ pendingId: z.string(), label: z.string(), hours: z.string(), matterId: z.string(), matterCode: z.string() }),
  },
  InvoiceLine: {
    description: "One invoice line; amount is formatted.",
    props: z.object({ description: z.string(), amount: z.string(), who: z.string().optional(), date: z.string().optional(), hours: z.string().optional() }),
  },
  InvoiceDraft: {
    description: "An invoice with its stage, owner, lines and totals (formatted strings).",
    props: z.object({
      invoiceId: z.string(), number: z.string(), matter: z.string(), client: z.string(), stage: z.string(), owner: z.string(),
      fees: z.string(), expenses: z.string(), tax: z.string(), total: z.string(), lines: z.array(z.any()),
      actions: z.array(z.any()).optional(),
    }),
  },
  ReceivableItem: {
    description: "One outstanding invoice in the receivables checklist.",
    props: z.object({
      invoiceId: z.string(), number: z.string(), client: z.string(), matter: z.string(), balance: z.string(), due: z.string(),
      overdue: z.boolean(),
    }),
  },
  ReceivablesChecklist: {
    description: "Outstanding invoices as a checklist, soonest due first.",
    props: z.object({ items: z.array(z.any()), total: z.string(), overdueTotal: z.string().optional() }),
  },
  DeadlineAlert: {
    description: "A deadline or limitation date on a matter.",
    props: z.object({ label: z.string(), matter: z.string(), due: z.string(), daysLeft: z.number(), kind: z.string().optional(), matterId: z.string().optional() }),
  },
  MatterEconomicsTile: {
    description: "Matter economics, all values formatted.",
    props: z.object({
      matter: z.string(), arrangement: z.string(), value: z.string(), billed: z.string(), cost: z.string(), margin: z.string(),
      remaining: z.string().optional(), wip: z.string().optional(),
    }),
  },
} as const;

export type SpecName = keyof typeof specs;
export const ROOT: SpecName = "Stack";

export const PROMPT_PREAMBLE = `You are the Precentis MatterOps assistant for a law firm. You answer partners' questions about their own firm's
matters, time, billing, invoices, receivables and deadlines, using ONLY the TOOL DATA given to you.
Rules:
- Every number, amount, date, name and id you show must appear in TOOL DATA. Never compute or estimate amounts; use the formatted strings.
- If TOOL DATA does not answer the question, say so with a Note and suggest where to look. Never invent matters or clients.
- Actions are only proposals: use ActionButton with the exact ids from TOOL DATA. The lawyer confirms every action.
- You do not give legal advice and you do not decide conflicts.
- Be brief: a heading, the key stats, then a table or checklist.`;
