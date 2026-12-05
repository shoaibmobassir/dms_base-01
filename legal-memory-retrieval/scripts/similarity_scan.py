#!/usr/bin/env python3
"""Mechanical screen for textual overlap between Precentis and a reference codebase (Mike, AGPL), to give the
independent similarity reviewer a starting list (docs/plan/38_beyond_mike/10 §3). It is not the review.

What it compares, after normalising case and whitespace:
- string literals of 25+ characters that read as prose (prompts, instructions, messages; CSS class lists and format
  strings are left out): 8-word shingles; a Precentis literal is listed
  when at least half of its shingles also occur somewhere in one reference *file* (the union of that file's literals,
  not necessarily a single literal). Shingles ignore case and punctuation, so 100% is not byte equality, and adjacent
  string tokens that form one runtime string are scored separately;
- identifiers of three or more words (``ask_inputs``-style names, with camelCase split): names that occur in both.

Clean-room rule: the report shows **only Precentis text** (the matching literal or name as it is in our code), and for
the reference side only the file path. Nothing from the reference that is not identical to our own text is printed.

    python scripts/similarity_scan.py --reference "/path/to/mike" --out docs/legal/similarity_scan.md
"""
from __future__ import annotations

import argparse
import re
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OURS = [ROOT / "app", ROOT / "frontend" / "src", ROOT / "scripts", ROOT / "evals"]
SKIP_DIRS = {"node_modules", ".next", "dist", "build", "__pycache__", ".venv", "static", "coverage", ".git"}
CODE = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}
LITERAL = re.compile(r'"""(.*?)"""|\'\'\'(.*?)\'\'\'|`((?:[^`\\]|\\.)*)`|"((?:[^"\\\n]|\\.){25,})"|\'((?:[^\'\\\n]|\\.){25,})\'', re.S)
IDENT = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]{6,}\b")
SHINGLE = 8


def files(roots: list[Path]):
    for root in roots:
        for p in root.rglob("*"):
            if p.suffix in CODE and p.is_file() and not (set(p.parts) & SKIP_DIRS) and p.name != "similarity_scan.py":
                yield p


def norm(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def shingles(words: list[str]) -> set[tuple[str, ...]]:
    return {tuple(words[i:i + SHINGLE]) for i in range(len(words) - SHINGLE + 1)}


def is_prose(body: str) -> bool:
    """Prompts, instructions and messages, not CSS class lists (``flex h-full min-h-0``) or format strings, which any
    two React or Python codebases share."""
    tokens = body.split()
    if not tokens:
        return False
    styled = sum(1 for t in tokens if re.search(r"[-:/\[\]]", t)) / len(tokens)
    words = [t for t in tokens if re.fullmatch(r"[A-Za-z][a-z]{2,}[.,;:]?", t)]
    return styled < 0.3 and len(words) >= 5


def literals(path: Path):
    text = path.read_text(errors="replace")
    for m in LITERAL.finditer(text):
        body = next(g for g in m.groups() if g is not None)
        words = norm(body)
        if len(body) >= 25 and len(words) >= SHINGLE and is_prose(body):
            yield text.count("\n", 0, m.start()) + 1, body, words


def ident_words(name: str) -> tuple[str, ...]:
    parts = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower().split("_")
    return tuple(p for p in parts if p)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--reference", required=True, help="root of the reference codebase")
    ap.add_argument("--out", default=str(ROOT / "docs" / "legal" / "similarity_scan.md"))
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--ours", nargs="+", help="folders to screen instead of Precentis's own (e.g. a candidate text)")
    a = ap.parse_args()
    ours = [Path(o).resolve() for o in a.ours] if a.ours else OURS
    ref_root = Path(a.reference)

    # Reference side: shingle → files, and identifier word-tuples → files. Its text is never kept beyond these sets.
    ref_shingles: dict[tuple[str, ...], set[str]] = defaultdict(set)
    ref_names: dict[tuple[str, ...], set[str]] = defaultdict(set)
    ref_count = 0
    for p in files([ref_root]):
        ref_count += 1
        rel = str(p.relative_to(ref_root))
        for _, _, words in literals(p):
            for s in shingles(words):
                ref_shingles[s].add(rel)
        for name in set(IDENT.findall(p.read_text(errors="replace"))):
            w = ident_words(name)
            if len(w) >= 3:
                ref_names[w].add(rel)

    lit_hits, name_hits, our_count = [], defaultdict(set), 0
    for p in files(ours):
        our_count += 1
        rel = str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)
        for line, body, words in literals(p):
            sh = shingles(words)
            if not sh:
                continue
            per_file: dict[str, int] = defaultdict(int)
            for s in sh:
                for f in ref_shingles.get(s, ()):
                    per_file[f] += 1
            if per_file:
                best, n = max(per_file.items(), key=lambda kv: kv[1])
                share = n / len(sh)
                if share >= a.threshold:
                    lit_hits.append((share, rel, line, " ".join(body.split())[:160], best))
        for name in set(IDENT.findall(p.read_text(errors="replace"))):
            w = ident_words(name)
            if len(w) >= 3 and w in ref_names:
                name_hits[(name, rel)] |= ref_names[w]

    lit_hits.sort(reverse=True)
    out = [f"# Similarity screen — {date.today().isoformat()}", "",
           "Mechanical screen (`scripts/similarity_scan.py`), input for the independent similarity reviewer; **not the review**",
           "and not a legal opinion. Only Precentis text is shown; the reference side is given by file path only.", "",
           f"Compared {our_count} Precentis source files with {ref_count} reference source files.", "",
           f"## String literals sharing ≥ {int(a.threshold * 100)}% of their {SHINGLE}-word sequences ({len(lit_hits)})", ""]
    if lit_hits:
        out += ["| Share | Precentis file:line | Precentis text (start) | Reference file |", "|---|---|---|---|"]
        out += [f"| {s:.0%} | {f}:{ln} | {t.replace('|', '/')} | {r} |" for s, f, ln, t, r in lit_hits]
    else:
        out.append("None.")
    names = sorted(name_hits.items())
    out += ["", f"## Identifiers of three or more words that occur in both ({len(names)})", "",
            "Shared names are expected for common programming terms; the reviewer judges which are distinctive.", ""]
    if names:
        out += ["| Precentis name | Precentis file | Reference files (count) |", "|---|---|---|"]
        out += [f"| `{n}` | {f} | {len(refs)} |" for (n, f), refs in names]
    Path(a.out).write_text("\n".join(out) + "\n")
    print(f"{len(lit_hits)} literal matches, {len(names)} shared names -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
