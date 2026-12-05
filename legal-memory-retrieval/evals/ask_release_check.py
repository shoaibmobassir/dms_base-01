"""Score the browser run (frontend/e2e/ask-release-judgment.spec.ts) against the source pages.

Hard checks, none of which needs a gold label:
  H1  the page rendered without a crash or script error
  H2  every cited quote is verbatim (normalized) on the cited page of the cited document
  H3  the text highlighted in the preview panel is that same quote
  H4  the documents listed beside the answer are only the cited ones
  H5  an answer that cites an opinion cites the voice the question asked for
Gold checks, reported but judged by hand when they differ:
  G1  the cited document is the labeled case (a different case is a wrong highlight)
  G2  a cited quote sits on a labeled page

    python evals/ask_release_check.py <browser-output-dir> <cases-manifest-root>... --out report.json
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from ask_pilot_judgments import normalized, public_documents


def norm(text: str) -> str:
    # A line wrap in the PDF text layer leaves "co- participants" where the quote reads "co-participants".
    flat = re.sub(r"\s+", " ", (text or "").replace("…", " ")).strip()
    return normalized(re.sub(r"(?<=\w)- (?=\w)", "-", flat))


def voice_ok(role: str, source_role: str) -> bool:
    role, source = (role or "court").lower(), (source_role or "").lower()
    if role == "court":
        return source.startswith("opinion of the court") or source.startswith("court")
    author = role.split(":", 1)[1] if ":" in role else ""
    return bool(author) and author.lower() in source


def check(row: dict, case: dict, pages: dict[str, list[str]]) -> dict:
    out = {"id": row["id"], "hard": [], "gold": []}
    final = row.get("final") or {}
    if row.get("crash"):
        out["hard"].append(f"H1 crash: {row['crash'][:120]}")
    page_errors = [e for e in row.get("browser_errors", []) if e.startswith("pageerror")]
    if page_errors:
        out["hard"].append(f"H1 script error: {page_errors[0][:120]}")
    spans = final.get("span_citations") or []
    cited_docs = {s.get("document_id") for s in spans if s.get("document_id")}
    for s in spans:
        doc = s.get("document_id")
        text = pages.get(doc)
        # A sentence that runs over a page break is one quote per page; each part must be on its own page.
        parts = s.get("quotes") or [{"page": s.get("page"), "quote": s.get("quote") or ""}]
        for part in parts:
            page, quote = part.get("page"), part.get("quote") or ""
            if text is None or not page or page > len(text) or norm(quote) not in text[page - 1]:
                out["hard"].append(f"H2 quote not on {doc} p.{page}: {quote[:80]!r}")
        if not voice_ok(case.get("role"), s.get("source_role") or ""):
            out["hard"].append(f"H5 voice {s.get('source_role')!r} for role {case.get('role')!r}")
        if doc not in case["gold_ids"]:
            out["gold"].append(f"G1 cites {doc}, labeled case is {case['gold_ids']}")
    if spans:
        highlighted = norm(row.get("panel_quote") or "")
        first = norm(((spans[0].get("quotes") or [{}])[0].get("quote")) or spans[0].get("quote") or "")
        if not highlighted or (highlighted not in first and first[:60] not in highlighted):
            out["hard"].append(f"H3 panel shows {highlighted[:70]!r}, cited {first[:70]!r}")
        if len(row.get("ui_documents", [])) > len(cited_docs):
            out["hard"].append(f"H4 {len(row['ui_documents'])} documents listed, {len(cited_docs)} cited")
        labeled = {p for p, _ in case["page_patterns"]}
        if not any(q.get("page") in labeled for s in spans for q in (s.get("quotes") or [s])):
            out["gold"].append(f"G2 cited pages {sorted({s.get('page') for s in spans})}, labeled {sorted(labeled)}")
    out["status"] = f"{final.get('status')}/{final.get('reason')}"
    out["cited"] = [(s.get("document_id"), s.get("page")) for s in spans]
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser_out", type=Path)
    parser.add_argument("roots", type=Path, nargs="+", help="cohort roots holding manifest.json and sources/")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    cases, pages = {}, {}
    for root in args.roots:
        manifest = json.loads((root / "manifest.json").read_text())
        for case in manifest["cases"]:
            cases[case["id"]] = case
        for doc in public_documents(root, cohort=root.name + "-judgment"):
            pages[doc["id"]] = [norm(p) for p in doc["text"].split("\f")]
    results = []
    for path in sorted(args.browser_out.glob("*.json")):
        row = json.loads(path.read_text())
        if row["id"] in cases:
            results.append(check(row, cases[row["id"]], pages))
    summary = {
        "cases": len(results),
        "hard_failures": sum(bool(r["hard"]) for r in results),
        "off_gold": sum(bool(r["gold"]) for r in results),
        "no_citation": sum(not r["cited"] for r in results),
        "statuses": {s: sum(r["status"] == s for r in results) for s in sorted({r["status"] for r in results})},
    }
    args.out.write_text(json.dumps({"summary": summary, "results": results}, indent=2))
    print(json.dumps(summary, indent=2))
    for r in results:
        for problem in r["hard"]:
            print(f"HARD  {r['id']}: {problem}")
    for r in results:
        for problem in r["gold"]:
            print(f"gold  {r['id']}: {problem}")


if __name__ == "__main__":
    main()
