/**
 * Locate a cited quote among the text runs of one PDF page.
 *
 * PDF text arrives as runs (roughly one per line, cell or phrase). The rendered page rarely matches the extracted
 * text letter for letter: line-break hyphens, merged or clipped table cells, curly quotes, a running header in the
 * middle of a paragraph. So the quote is first looked for as it is, and otherwise aligned word by word against the
 * page (a local alignment that allows a few missing, extra or changed words). Only the runs that hold aligned words
 * are highlighted, and nothing is highlighted when too little of the quote lines up: a highlight in the wrong place
 * is worse than none.
 */

export type RunMatch = { runs: number[]; exact: boolean; coverage: number };

const QUOTES = /[‘’‚‛′]/g;
const DQUOTES = /[“”„‟″]/g;
const DASHES = /[‐-―−]/g;

function normChar(ch: string): string {
  // "|" separates table cells in extracted text ("Claim amount | 8215000"); on the page it is a cell border.
  if (ch === "|") return " ";
  return ch.replace(QUOTES, "'").replace(DQUOTES, '"').replace(DASHES, "-").toLowerCase();
}

/** Normalise free text the same way runs are normalised (used for the needle). */
export function normaliseText(text: string): string {
  return text
    .replace(/\[\[PAGE_BREAK\]\]/g, " ")
    .replace(/\[Page \d+\]/g, " ")
    .replace(/-\s*\n\s*/g, "")
    .split("")
    .map(normChar)
    .join("")
    .replace(/\s+/g, " ")
    .trim();
}

type Haystack = { text: string; owner: number[] };

function buildHaystack(runs: string[]): Haystack {
  let text = "";
  const owner: number[] = [];
  let lastSpace = true;
  runs.forEach((run, index) => {
    for (const raw of run) {
      const ch = normChar(raw);
      if (/\s/.test(ch)) {
        if (lastSpace) continue;
        text += " ";
        owner.push(index);
        lastSpace = true;
      } else {
        text += ch;
        owner.push(index);
        lastSpace = false;
      }
    }
    // Runs are separate words/lines: keep a boundary between them.
    if (!lastSpace) {
      text += " ";
      owner.push(index);
      lastSpace = true;
    }
  });
  return { text, owner };
}

function runsBetween(hay: Haystack, start: number, length: number): number[] {
  const set = new Set<number>();
  for (let i = start; i < start + length && i < hay.owner.length; i++) set.add(hay.owner[i]);
  return [...set].sort((a, b) => a - b);
}

// ── word alignment ────────────────────────────────────────────────────────────

type Token = { word: string; run: number };

// Letters and digits are separate words: rendered tables merge cells ("royalty pct8%"), extracted text does not.
const WORD = /\p{L}+|\p{N}+/gu;

function pageTokens(runs: string[]): Token[] {
  const out: Token[] = [];
  runs.forEach((run, index) => {
    for (const m of normaliseText(run).matchAll(WORD)) out.push({ word: m[0], run: index });
  });
  return out;
}

function quoteTokens(quote: string): string[] {
  return [...normaliseText(quote).matchAll(WORD)].map((m) => m[0]);
}

/** 2 for the same word; 1 when one is a clipped or merged form of the other ("descriptio", "fig5810000"). */
function wordScore(a: string, b: string): number {
  if (a === b) return 2;
  if (a.length >= 4 && b.length >= 4 && (a.startsWith(b) || b.startsWith(a) || a.endsWith(b) || b.endsWith(a))) return 1;
  return -1;
}

const GAP = -1;
/** Share of the quote's words that must line up with the page before anything is highlighted. */
export const MIN_COVERAGE = 0.7;
const MAX_QUOTE_WORDS = 120;

/**
 * Smith–Waterman over words: the best-scoring stretch of the page that lines up with the quote.
 * Returns the page token range and how many quote words it matched.
 */
function align(page: Token[], quote: string[]): { from: number; to: number; matched: number } | null {
  const n = quote.length;
  const m = page.length;
  if (!n || !m) return null;
  const width = m + 1;
  const score = new Float32Array((n + 1) * width);
  let best = 0;
  let bestAt = -1;
  for (let i = 1; i <= n; i++) {
    for (let j = 1; j <= m; j++) {
      const diag = score[(i - 1) * width + j - 1] + wordScore(quote[i - 1], page[j - 1].word);
      const up = score[(i - 1) * width + j] + GAP;
      const left = score[i * width + j - 1] + GAP;
      const v = Math.max(0, diag, up, left);
      score[i * width + j] = v;
      if (v > best) {
        best = v;
        bestAt = i * width + j;
      }
    }
  }
  if (bestAt < 0) return null;
  // Trace back to where the alignment starts, counting matched quote words.
  let i = Math.floor(bestAt / width);
  let j = bestAt % width;
  const to = j - 1;
  let matched = 0;
  let from = to;
  while (i > 0 && j > 0 && score[i * width + j] > 0) {
    const v = score[i * width + j];
    const s = wordScore(quote[i - 1], page[j - 1].word);
    if (v === score[(i - 1) * width + j - 1] + s) {
      if (s > 0) matched += 1;
      from = j - 1;
      i -= 1;
      j -= 1;
    } else if (v === score[(i - 1) * width + j] + GAP) {
      i -= 1;
    } else {
      from = j - 1;
      j -= 1;
    }
  }
  return { from, to, matched };
}

/** Find `quote` in the runs of one page: the exact text first, then a word alignment. */
export function findQuoteInRuns(runs: string[], quote: string): RunMatch | null {
  const full = normaliseText(quote);
  if (!full) return null;
  const hay = buildHaystack(runs);
  const at = hay.text.indexOf(full);
  if (at >= 0) return { runs: runsBetween(hay, at, full.length), exact: true, coverage: 1 };

  const words = quoteTokens(quote).slice(0, MAX_QUOTE_WORDS);
  // A few ordinary words appear on most pages; a short quote has to be found as it is.
  if (words.length < 4) return null;
  const page = pageTokens(runs);
  const hit = align(page, words);
  if (!hit) return null;
  const coverage = hit.matched / words.length;
  const span = hit.to - hit.from + 1;
  // The painted stretch may hold a few extra words (a header line, a page number) but not much more than the quote.
  if (coverage < MIN_COVERAGE || span > words.length * 1.5 + 4) return null;
  const set = new Set<number>();
  for (let k = hit.from; k <= hit.to; k++) set.add(page[k].run);
  return { runs: [...set].sort((a, b) => a - b), exact: false, coverage: Math.round(coverage * 100) / 100 };
}

/**
 * Find `quote` in plain extracted text (the text view): character offsets of the exact text, or of the stretch that
 * the word alignment matches. Same rules as on a page: nothing when too little of the quote lines up.
 */
export function findQuoteInText(text: string, quote: string): { start: number; end: number; exact: boolean } | null {
  const needle = quote.replace(/\[\[PAGE_BREAK\]\]/g, " ").trim();
  if (!needle || !text) return null;
  const exact = text.indexOf(needle);
  if (exact >= 0) return { start: exact, end: exact + needle.length, exact: true };
  const folded = text.toLowerCase().indexOf(needle.toLowerCase());
  if (folded >= 0 && text.length === text.toLowerCase().length) return { start: folded, end: folded + needle.length, exact: true };

  const words = quoteTokens(quote).slice(0, MAX_QUOTE_WORDS);
  if (words.length < 4) return null;
  // One token per word of the text, remembering where it sits; offsets stay those of the original text.
  const tokens: Token[] = [];
  const at: { start: number; end: number }[] = [];
  const mapped = text.split("").map((ch) => {
    const n = normChar(ch);
    return n.length === 1 ? n : ch;
  }).join("");
  for (const m of mapped.matchAll(WORD)) {
    tokens.push({ word: m[0], run: tokens.length });
    at.push({ start: m.index ?? 0, end: (m.index ?? 0) + m[0].length });
  }
  const hit = align(tokens, words);
  if (!hit) return null;
  const coverage = hit.matched / words.length;
  if (coverage < MIN_COVERAGE || hit.to - hit.from + 1 > words.length * 1.5 + 4) return null;
  return { start: at[hit.from].start, end: at[hit.to].end, exact: false };
}

/** Order in which to search pages: cited page, its neighbours, then the rest. */
export function pageSearchOrder(cited: number | null, pageCount: number): number[] {
  const order: number[] = [];
  const push = (p: number) => {
    if (p >= 1 && p <= pageCount && !order.includes(p)) order.push(p);
  };
  if (cited) {
    push(cited);
    push(cited + 1);
    push(cited - 1);
  }
  for (let p = 1; p <= pageCount; p++) push(p);
  return order;
}

/** First page number in a citation page value such as 3, "3", or "41-42". */
export function firstPage(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value) && value > 0) return Math.floor(value);
  if (typeof value === "string") {
    const m = value.match(/\d+/);
    if (m) return Number(m[0]) || null;
  }
  return null;
}
