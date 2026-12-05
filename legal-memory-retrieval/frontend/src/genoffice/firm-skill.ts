/**
 * Precentis tools for the Word editor's AI, added beside GenOffice's own (host-options `skills`):
 *
 * - check_defined_terms: the deterministic defined-terms and clause-reference check on the open document;
 * - search_firm / read_firm_document: the firm's documents through the context API (`/api/context`), as the signed-in
 *   person, so matter teams, privacy and ethical walls apply and every call is audited. Text the server marks as
 *   aimed at an AI keeps its mark.
 *
 * The tools read only; changes to the document still go through the editor's own tools, as tracked changes.
 */
import type { Editor } from "@tiptap/core";
import type { AgentSkill, AgentToolCall, ToolExecution } from "../../vendor/genoffice/packages/agent-core/src";
import { apiFetch } from "@/api/client";
import { checkDefinedTerms, describeTermReport } from "./defined-terms";

const READ_CHARS = 12000;

interface Evidence { text: string; page?: number | null; section?: string | null; instruction_like?: boolean }
interface Item {
  item_id: string; title: string; document_type?: string; date?: string | null; author?: string | null;
  matter?: { number?: string | null; title?: string | null }; authority?: string; evidence: Evidence[];
  cautions?: { code: string; text: string }[];
}

const TOOLS = [
  {
    name: "check_defined_terms",
    description:
      "Check the open document's defined terms and clause references without guessing: terms defined twice, defined but " +
      "never used, used before their definition, defined multi-word terms written in lower case, capitalised terms that " +
      "are never defined, and references to clauses that do not exist. Returns each finding with its block indexes.",
    inputSchema: { type: "object", properties: {}, required: [] },
  },
  {
    name: "check_before_sending",
    description:
      "Before the document goes to the other side: check the saved file for tracked changes, comments, hidden text, " +
      "people or company names in its properties, and unfilled placeholders such as [●] or [TBC]. Unsaved edits are " +
      "not included. Reports what a clean copy (Prepare to send on the document page) removes and what the lawyer must fill.",
    inputSchema: { type: "object", properties: {}, required: [] },
  },
  {
    name: "search_firm",
    description:
      "Search the firm's documents (precedents, earlier drafts, correspondence, matter files) that the signed-in lawyer " +
      "may open. Returns document ids, titles, matters and the passages that matched. Use read_firm_document to read one.",
    inputSchema: {
      type: "object",
      properties: {
        query: { type: "string", description: "What to find, in plain words" },
        matter: { type: "string", description: "Only this matter: its number, when known" },
      },
      required: ["query"],
    },
  },
  {
    name: "find_clause",
    description:
      "Find clauses in the firm's clause library (documents filed with the type Clause): the firm's approved wording " +
      "for a provision, such as limitation of liability, confidentiality or governing law. Returns each clause's id, " +
      "title, approval status and the matching wording. Read one in full with read_firm_document before inserting it.",
    inputSchema: {
      type: "object",
      properties: { query: { type: "string", description: "The provision, in plain words" } },
      required: ["query"],
    },
  },
  {
    name: "read_firm_document",
    description: "Read the text of one firm document found with search_firm (by its document id). Long documents are paged.",
    inputSchema: {
      type: "object",
      properties: {
        item: { type: "string", description: "The document id from search_firm" },
        offset: { type: "integer", description: "Character offset to continue from" },
      },
      required: ["item"],
    },
  },
];

const blocksOf = (editor: Editor): string[] => {
  const out: string[] = [];
  editor.state.doc.forEach((node) => out.push(node.textContent));
  return out;
};

function describeItems(items: Item[]): string {
  if (!items.length) return "Nothing found that you may open.";
  return items.map((it) => {
    const head = [it.item_id, it.title, it.document_type, it.date, it.matter?.number && `matter ${it.matter.number}`,
                  it.authority && it.authority !== "unspecified" ? it.authority : null].filter(Boolean).join(" | ");
    const passages = it.evidence.slice(0, 2).map((e) => `  > ${e.text.replace(/\s+/g, " ").slice(0, 500)}`);
    const notes = (it.cautions ?? []).map((c) => `  [${c.text}]`);
    return [head, ...passages, ...notes].join("\n");
  }).join("\n\n");
}

async function run(call: AgentToolCall, getEditor: () => Editor): Promise<ToolExecution> {
  const input = call.input as Record<string, unknown>;
  try {
    if (call.name === "check_defined_terms") {
      const report = checkDefinedTerms(blocksOf(getEditor()));
      return { output: describeTermReport(report), summary: `Checked defined terms: ${report.findings.length} findings` };
    }
    if (call.name === "check_before_sending") {
      const doc = new URLSearchParams(location.search).get("doc") ?? "";
      const report = await apiFetch<{ ready: boolean; findings: { code: string; text: string }[]; clean_copy_fixes: string[] }>(
        `/api/documents/${encodeURIComponent(doc)}/send-check`);
      const fixes = new Set(report.clean_copy_fixes);
      const lines = report.ready ? ["The saved file is ready to send: nothing found."]
        : report.findings.map((f) => `- ${f.text} ${fixes.has(f.code) ? "(a clean copy removes this)" : "(the lawyer must fix this)"}`);
      return { output: ["Checked the last saved version (unsaved edits are not included).", ...lines].join("\n"),
               summary: report.ready ? "Ready to send" : `Before sending: ${report.findings.length} findings` };
    }
    if (call.name === "search_firm") {
      const query = String(input.query ?? "").trim();
      if (!query) return { output: "Give a query.", isError: true, summary: "Firm search" };
      const found = await apiFetch<{ items: Item[] }>("/api/context/search", {
        method: "POST",
        body: JSON.stringify({ query, limit: 6, per_doc: 2, ...(input.matter ? { matter: String(input.matter) } : {}) }),
      });
      return { output: describeItems(found.items ?? []), summary: `Searched the firm: ${query}` };
    }
    if (call.name === "find_clause") {
      const query = String(input.query ?? "").trim();
      if (!query) return { output: "Give the provision to find.", isError: true, summary: "Clause library" };
      const found = await apiFetch<{ items: Item[] }>("/api/context/search", {
        method: "POST", body: JSON.stringify({ query: `type:clause ${query}`, limit: 5, per_doc: 2 }),
      });
      const items = found.items ?? [];
      return { output: items.length ? describeItems(items) : "The clause library has no clause for that.",
               summary: `Clause library: ${query}` };
    }
    if (call.name === "read_firm_document") {
      const item = String(input.item ?? "").trim();
      const offset = Math.max(0, Math.trunc(Number(input.offset) || 0));
      const card = await apiFetch<Item & { text?: { part: string; total: number; offset: number } }>(
        `/api/context/items/${encodeURIComponent(item)}?text=true&offset=${offset}`);
      const part = (card.text?.part ?? "").slice(0, READ_CHARS);
      const end = offset + part.length;
      const more = card.text && end < card.text.total ? `\n…(continues: call read_firm_document with offset=${end})` : "";
      const notes = (card.cautions ?? []).map((c) => `[${c.text}]`).join("\n");
      return { output: `${card.item_id} | ${card.title}\n${notes ? notes + "\n" : ""}${part}${more}`, summary: `Read ${card.title}` };
    }
    return { output: `Unknown tool: ${call.name}`, isError: true, summary: call.name };
  } catch (err) {
    // a document the lawyer may not open answers like one that does not exist
    return { output: err instanceof Error ? err.message : String(err), isError: true, summary: call.name };
  }
}

export function createPrecentisSkill({ getEditor }: { getEditor: () => Editor }): AgentSkill {
  return {
    id: "precentis",
    systemPrompt: "",
    tools: TOOLS,
    executeTool: (call) => run(call, getEditor),
  };
}
