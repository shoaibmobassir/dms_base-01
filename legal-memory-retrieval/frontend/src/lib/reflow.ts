// Text records (the archive's extracted PDFs, plain-text files) shown as a typeset page (plan 29 W5).
// Display only: the stored text, its blocks, anchors and hashes are never changed. Pure functions, no imports, so they
// can be tested with `node --test src/lib/reflow.test.ts`.

export type Para = { kind: "heading" | "para" | "item"; text: string; marker?: string };

/**
 * Put retrieval chunks back together. Chunks overlap (a window slides over the text), so each one is joined to the
 * text so far at the longest overlap between the end of one and the start of the next.
 */
export function joinChunks(texts: string[]): string {
  let out = "";
  for (const raw of texts) {
    const t = raw ?? "";
    if (!out) {
      out = t;
      continue;
    }
    const max = Math.min(600, out.length, t.length);
    let cut = 0;
    for (let n = max; n >= 20; n--) {
      if (out.endsWith(t.slice(0, n))) {
        cut = n;
        break;
      }
    }
    out += cut ? t.slice(cut) : `\n\n${t}`;
  }
  return out;
}

const FURNITURE = /^\s*(?:-\s*)?(?:page\s+)?\d{1,4}(?:\s*(?:of|\/)\s*\d{1,4})?(?:\s*-)?\s*$/i;
const MARKER = /^\s*(\(\s*(?:[a-z]{1,3}|[ivxlc]{1,6}|\d{1,3})\s*\)|\d{1,3}(?:\.\d{1,3})*\.?(?=\s)|[a-z]\)(?=\s)|[•\-–—](?=\s))\s+/i;
const HEADING_WORD = /^(article|section|chapter|part|schedule|annex|appendix|recital|clause|whereas|now,? therefore|judgment|order|opinion|resolution)\b/i;

function isHeading(line: string): boolean {
  const t = line.trim();
  if (!t || t.length > 90) return false;
  if (HEADING_WORD.test(t) && !/[.;,]$/.test(t) && t.split(/\s+/).length <= 10) return true;
  const letters = t.replace(/[^A-Za-z]/g, "");
  if (letters.length >= 4 && letters === letters.toUpperCase() && !/[;,]$/.test(t)) return true;
  // "3. Termination" or "3.2 Payment terms": a short numbered title without a full stop at the end.
  if (/^\d{1,2}(?:\.\d{1,2})*\.?\s+[A-Z][^.;:]{1,60}$/.test(t) && t.split(/\s+/).length <= 8) return true;
  return false;
}

/** Turn hard-wrapped text into paragraphs, list items and headings, the way a reader expects a page to look. */
export function reflow(text: string): Para[] {
  const out: Para[] = [];
  const blocks = (text ?? "").replace(/\r\n?/g, "\n").replace(/\f/g, "\n\n").split(/\n\s*\n/);
  for (const block of blocks) {
    const lines = block.split("\n").filter((l) => !FURNITURE.test(l));
    if (!lines.some((l) => l.trim())) continue;
    let current: Para | null = null;
    const flush = () => {
      if (current && current.text.trim()) out.push({ ...current, text: current.text.replace(/[^\S\n]+/g, " ").replace(/ ?\n ?/g, "\n").trim() });
      current = null;
    };
    for (const raw of lines) {
      const line = raw.replace(/\s+$/, "");
      if (!line.trim()) continue;
      if (isHeading(line) && (!current || current.text.trim().length === 0 || /[.:;]$/.test(current.text.trim()))) {
        flush();
        out.push({ kind: "heading", text: line.trim() });
        continue;
      }
      const m = MARKER.exec(line);
      if (m) {
        flush();
        current = { kind: "item", marker: m[1].trim(), text: line.slice(m[0].length) };
        continue;
      }
      if (!current) {
        current = { kind: "para", text: line.trim() };
        continue;
      }
      // Join a wrapped line to the one before; a word broken with a hyphen at the line end is put back together.
      // A short closing line ("Regards,", "Yours faithfully,") keeps its line break, as in a letter.
      const prev: string = current.text;
      const lastLine = prev.slice(prev.lastIndexOf("\n") + 1).trim();
      const signOff = /,$/.test(lastLine) && lastLine.split(/\s+/).length <= 3 && /^(regards|kind|best|yours|sincerely|many thanks|thanks|with)/i.test(lastLine);
      current.text = signOff ? `${prev}\n${line.trim()}` : /[A-Za-z]-$/.test(prev) ? prev.slice(0, -1) + line.trim() : `${prev} ${line.trim()}`;
    }
    flush();
  }
  return out;
}

const HEADER = /^(From|To|Cc|Bcc|Date|Sent|Subject|Attachments?|Reply-To):\s*(.*)$/i;

/** An email as filed: its header lines ("From:", "To:", …) apart from the message. Null when the text has no header. */
export function splitEmail(text: string): { headers: [string, string][]; body: string } | null {
  const lines = (text ?? "").replace(/\r\n?/g, "\n").split("\n");
  const headers: [string, string][] = [];
  let i = 0;
  for (; i < lines.length; i++) {
    const m = HEADER.exec(lines[i]);
    if (m) headers.push([m[1][0].toUpperCase() + m[1].slice(1).toLowerCase(), m[2].trim()]);
    else if (/^\s+\S/.test(lines[i]) && headers.length) headers[headers.length - 1][1] += ` ${lines[i].trim()}`;
    else break;
  }
  if (headers.length < 2) return null;
  return { headers, body: lines.slice(i).join("\n") };
}

/** Comma- or tab-separated text as rows of cells (quoted cells may hold the separator, quotes and line breaks). */
export function parseDelimited(text: string): string[][] {
  const src = (text ?? "").replace(/\r\n?/g, "\n").replace(/\n+$/, "");
  const sep = (src.split("\n")[0].match(/\t/g)?.length ?? 0) > (src.split("\n")[0].match(/,/g)?.length ?? 0) ? "\t" : ",";
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (quoted) {
      if (ch === '"' && src[i + 1] === '"') { cell += '"'; i++; }
      else if (ch === '"') quoted = false;
      else cell += ch;
    } else if (ch === '"' && cell === "") quoted = true;
    else if (ch === sep) { row.push(cell); cell = ""; }
    else if (ch === "\n") { row.push(cell); rows.push(row); row = []; cell = ""; }
    else cell += ch;
  }
  row.push(cell);
  rows.push(row);
  return rows.filter((r) => r.some((c) => c.trim()));
}

/** A spreadsheet as filed: each sheet's name (a line with no separator) and its rows. CSV files are one sheet. */
export function sheets(text: string): { name?: string; rows: string[][] }[] {
  const lines = (text ?? "").replace(/\r\n?/g, "\n").split("\n");
  const tabbed = lines.some((l) => l.includes("\t"));
  const sep = tabbed ? "\t" : ",";
  const out: { name?: string; rows: string[][] }[] = [];
  let name: string | undefined;
  let buf: string[] = [];
  const flush = () => {
    if (buf.length) out.push({ name, rows: parseDelimited(buf.join("\n")) });
    else if (name) out.push({ name, rows: [] });
    buf = [];
    name = undefined;
  };
  for (const line of lines) {
    if (!line.trim()) continue;
    if (!line.includes(sep) && !(sep === "," && line.startsWith('"'))) {
      flush();
      name = line.trim();
    } else buf.push(line);
  }
  flush();
  return out.filter((s) => s.rows.length || s.name);
}
