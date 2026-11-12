/**
 * Defined terms and cross-references in a contract, checked without a model: the same answer every time, with the
 * block each finding is in, so the editor's AI (or the lawyer) can go straight to it.
 *
 * Definitions are the two forms drafters use: `"Term" means …` (also "shall mean", "has the meaning", "includes")
 * and a parenthetical `(the "Term")`, `("Term")`, `(each a "Term")`. Straight and curly quotes both count.
 */

export interface TermFinding {
  kind: "defined_twice" | "unused" | "used_before_definition" | "lowercase_use" | "capitalised_not_defined" | "missing_reference";
  term: string;
  blocks: number[];
  note: string;
}

export interface TermReport {
  defined: { term: string; block: number; inline: boolean }[];
  findings: TermFinding[];
  /** false when no block carries its own number in its text (automatic numbering), so references were not checked */
  referencesChecked: boolean;
}

const Q_OPEN = `["“]`;
const Q_CLOSE = `["”]`;
const TERM = `([A-Z][\\w'’&-]*(?:\\s+(?:[A-Z][\\w'’&-]*|of|and|the|to|in|for|on))*)`;
const MEANS = new RegExp(`${Q_OPEN}${TERM}${Q_CLOSE}\\s*(?:means|shall mean|has the meaning|have the meaning|includes|shall include)\\b`, "g");
const PAREN = new RegExp(`\\((?:[^()"“]{0,40}?)${Q_OPEN}${TERM}${Q_CLOSE}\\)`, "g");
// "referred to as the "Parties" and individually as a "Party""
const AS = new RegExp(`\\b(?:referred to as|known as|individually as|collectively as|together as|each as|as)\\s+(?:the\\s+|a\\s+|an\\s+)?${Q_OPEN}${TERM}${Q_CLOSE}`, "g");
const CAPITALISED = /\b(?:[Tt]he|[Aa]|[Aa]ny|[Ee]ach|[Ss]uch|[Tt]his)\s+((?:[A-Z][a-z]+)(?:\s+[A-Z][a-z]+){0,3})\b/g;
// "Clause 8 of the Agreement" points into another document; "of this Agreement" stays here
const REFERENCE = /\b(?:clause|clauses|section|sections)\s+(\d+(?:\.\d+)*)(?!\.?\d)(\s+of\s+(?!this\b)(?:the\s+)?[A-Z])?/gi;
const OWN_NUMBER = /^[\s#*]*(?:clause|section)?\s*(\d+(?:\.\d+)*)[.)]?\s+\S/i;
// words a document uses for itself and its parts: capitalised by convention, not because they are defined
const SELF = new Set(["Agreement", "Deed", "Letter", "Contract", "Clause", "Schedule", "Annex", "Appendix", "Exhibit", "Party", "Parties"]);
const NOT_TERMS = new Set([
  "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December",
  "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Court", "High Court", "Supreme Court",
]);

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const words = (term: string) => new RegExp(`(?<![\\w"“])${escape(term)}(?![\\w"”])`, "g");

export function checkDefinedTerms(blocks: string[]): TermReport {
  const defined: { term: string; block: number; inline: boolean }[] = [];
  // blocks of a definitions list: a term used in another term's definition is not "used before it is defined"
  const definitionBlocks = new Set(blocks.flatMap((text, block) => (MEANS.test(text) ? [block] : [])));
  MEANS.lastIndex = 0;
  blocks.forEach((text, block) => {
    for (const [re, inline] of [[MEANS, false], [PAREN, true], [AS, true]] as const) {
      for (const m of text.matchAll(re)) defined.push({ term: m[1].trim(), block, inline });
    }
  });

  const findings: TermFinding[] = [];
  const byTerm = new Map<string, number[]>();
  for (const d of defined) byTerm.set(d.term, [...(byTerm.get(d.term) ?? []), d.block]);

  for (const [term, where] of byTerm) {
    if (where.length > 1) findings.push({ kind: "defined_twice", term, blocks: where, note: `"${term}" is defined ${where.length} times.` });
    const first = Math.min(...where);
    const uses: number[] = [];
    blocks.forEach((text, block) => {
      // a definition's own quoted mention is not a use
      const n = (text.match(words(term)) ?? []).length;
      if (n > 0) uses.push(block);
    });
    if (uses.length === 0) findings.push({ kind: "unused", term, blocks: where, note: `"${term}" is defined but never used.` });
    // only for a term defined in the running text: a definitions clause may come after the parties and recitals
    const inline = defined.find((d) => d.term === term && d.block === first)?.inline;
    const early = inline ? uses.filter((b) => b < first && !definitionBlocks.has(b)) : [];
    if (early.length) findings.push({ kind: "used_before_definition", term, blocks: early, note: `"${term}" is used before it is defined (block ${first}).` });
    if (term.includes(" ")) {
      const lower = term.toLowerCase();
      const low = blocks.flatMap((text, block) => (new RegExp(`(?<![\\w])${escape(lower)}(?![\\w])`).test(text) ? [block] : []));
      if (low.length) findings.push({ kind: "lowercase_use", term, blocks: low, note: `"${lower}" appears in lower case; "${term}" is a defined term.` });
    }
  }

  const known = new Set([...byTerm.keys()]);
  const title = blocks.slice(0, 3).join(" ").toUpperCase(); // the document's own name: "This Disclosure Letter"
  const seen = new Map<string, number[]>();
  blocks.forEach((text, block) => {
    for (const m of text.matchAll(CAPITALISED)) {
      const term = m[1];
      if (known.has(term) || NOT_TERMS.has(term) || SELF.has(term) || title.includes(term.toUpperCase()) || [...known].some((k) => k.startsWith(term) || term.startsWith(k))) continue;
      seen.set(term, [...(seen.get(term) ?? []), block]);
    }
  });
  // only in a document drafted with defined terms: minutes and letters capitalise "the Company" without defining it
  const drafted = byTerm.size >= 3;
  for (const [term, where] of [...seen].filter(([, w]) => drafted && w.length >= 2).sort((a, b) => b[1].length - a[1].length).slice(0, 15)) {
    findings.push({ kind: "capitalised_not_defined", term, blocks: [...new Set(where)],
                    note: `"${term}" is capitalised like a defined term ${where.length} times but is not defined (check: it may be a name).` });
  }

  const numbers = new Set(blocks.flatMap((text) => {
    const m = OWN_NUMBER.exec(text);
    return m ? [m[1]] : [];
  }));
  const referencesChecked = numbers.size >= 2;
  if (referencesChecked) {
    const missing = new Map<string, number[]>();
    blocks.forEach((text, block) => {
      for (const m of text.matchAll(REFERENCE)) {
        if (m[2]) continue; // a clause of another document
        // clause 3 exists when 3.1 does
        if (!numbers.has(m[1]) && ![...numbers].some((n) => n.startsWith(`${m[1]}.`))) missing.set(m[1], [...(missing.get(m[1]) ?? []), block]);
      }
    });
    for (const [num, where] of missing) {
      findings.push({ kind: "missing_reference", term: num, blocks: [...new Set(where)], note: `Clause ${num} is referred to but no clause ${num} exists.` });
    }
  }
  return { defined, findings, referencesChecked };
}

export function describeTermReport(report: TermReport): string {
  const lines = [`Defined terms found: ${report.defined.length} (${[...new Set(report.defined.map((d) => d.term))].slice(0, 40).join(", ") || "none"}).`];
  if (!report.findings.length) lines.push("No problems found.");
  for (const f of report.findings) lines.push(`- [${f.kind}] ${f.note} Blocks: ${f.blocks.slice(0, 12).join(", ")}.`);
  if (!report.referencesChecked) lines.push("Clause references were not checked: the clauses are numbered automatically, not in their text.");
  return lines.join("\n");
}
