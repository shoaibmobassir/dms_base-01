// What the source viewer would highlight for each citation, computed with the viewer's own code.
//
// Reads JSON lines on stdin: {"id", "pdf": "<path>", "page": n|null, "quote": "...", "focus"?: "..."}
// Writes one JSON line per input: {"id", "found", "page", "exact", "text"} where "text" is the
// page text the viewer would paint (the matched runs, joined).
//
// The finder module is the viewer's findQuote.ts (Node 22+ strips the types), or another copy
// passed as --finder <path> so two versions can be compared on the same citations.
//   node evals/highlight_check.mjs [--finder path/to/findQuote.ts] < batch.jsonl
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { fileURLToPath, pathToFileURL } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const finderArg = args.includes("--finder") ? args[args.indexOf("--finder") + 1] : null;
const finderPath = finderArg ? path.resolve(finderArg) : path.join(here, "../frontend/src/components/viewer/findQuote.ts");
const finder = await import(pathToFileURL(finderPath).href);
const pdfjs = await import(pathToFileURL(path.join(here, "../frontend/node_modules/pdfjs-dist/legacy/build/pdf.mjs")).href);

const docs = new Map();
async function load(file) {
  if (!docs.has(file)) {
    const data = new Uint8Array(readFileSync(file));
    docs.set(file, pdfjs.getDocument({ data, verbosity: 0, isEvalSupported: false }).promise.then(async (doc) => {
      const pages = [];
      for (let n = 1; n <= doc.numPages; n++) {
        const content = await (await doc.getPage(n)).getTextContent();
        // Same runs as DocumentViewer.runsOf.
        pages.push(content.items.filter((item) => "str" in item).map((item) => item.str));
      }
      return pages;
    }));
  }
  return docs.get(file);
}

function locate(pages, page, quote) {
  for (const n of finder.pageSearchOrder(page, pages.length)) {
    const runs = pages[n - 1];
    const match = finder.findQuoteInRuns(runs, quote);
    if (match) return { found: true, page: n, exact: match.exact, text: match.runs.map((i) => runs[i]).join(" ") };
  }
  return { found: false, page: null, exact: false, text: "" };
}

// Spreadsheets open as a table of their extracted text (CitationDocumentPanel TableText): the rows the match
// falls in are marked.
function locateInTable(pages, page, quote) {
  const ordered = [...pages].sort((a, b) => (a.page === page ? -1 : b.page === page ? 1 : a.page - b.page));
  for (const p of ordered) {
    const hit = finder.findQuoteInText(p.text, quote);
    if (!hit) continue;
    const rows = [];
    let pos = 0;
    for (const line of p.text.split("\n")) {
      if (pos < hit.end && pos + line.length > hit.start && line.trim()) rows.push(line);
      pos += line.length + 1;
    }
    return { found: true, page: p.page, exact: hit.exact, text: rows.join(" ") };
  }
  return { found: false, page: null, exact: false, text: "" };
}

const rl = createInterface({ input: process.stdin });
for await (const line of rl) {
  if (!line.trim()) continue;
  const job = JSON.parse(line);
  if (job.text_pages) {
    process.stdout.write(JSON.stringify({ id: job.id, ...locateInTable(job.text_pages, job.page ?? null, job.quote) }) + "\n");
    continue;
  }
  try {
    const pages = await load(job.pdf);
    process.stdout.write(JSON.stringify({ id: job.id, pages: pages.length, ...locate(pages, job.page ?? null, job.quote) }) + "\n");
  } catch (err) {
    process.stdout.write(JSON.stringify({ id: job.id, found: false, error: String(err).slice(0, 200) }) + "\n");
  }
}
