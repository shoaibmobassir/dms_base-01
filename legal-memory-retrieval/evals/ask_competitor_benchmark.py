"""Freeze and score a paired Ask the Firm / file-agent benchmark.

The private manifest and scorecards live outside agent workspaces. The manifest
reuses the three audited suites. Product API responses and CLI responses are
graded separately from historical evidence availability.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

EVALS = Path(__file__).resolve().parent
HISTORICAL = EVALS / "ask_reviewer_results"
DENIED = {"permission", "cross_firm", "wall"}
HARBOUR_SAMPLE = {"client_name": 5, "matter_code": 5, "matter_name": 4}


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def ask_implementation_digest():
    root = EVALS.parent
    files = [*root.joinpath("app").rglob("*.py"), *root.joinpath("app/db/migrations").glob("*.sql")]
    return digest({str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest() for path in files})


def freeze():
    harbour = read(HISTORICAL / "harbour.json")["rows"]["current"]
    aster = read(HISTORICAL / "aster.json")["rows"]
    public = read(HISTORICAL / "public.json")["evidence"]["current"]
    pilot = {r["id"] for r in harbour if r["type"] not in HARBOUR_SAMPLE}
    for kind, size in HARBOUR_SAMPLE.items():
        ids = sorted((r["id"] for r in harbour if r["type"] == kind), key=lambda i: digest(i))
        pilot.update(ids[:size])
    cases = []
    for r in harbour:
        cases.append({
            "id": r["id"], "suite": "harbour", "type": r["type"],
            "question": r["query"], "target": r["target"], "gold_ids": r["gold"],
            "expected": "insufficient" if r["target"] == "absent" else "answered",
            "pilot": r["id"] in pilot,
            "historical_evidence": r["in_context"], "historical_rank": r["rank"],
        })
    for r in aster:
        denied = r["kind"] in DENIED
        cases.append({
            "id": "A-" + digest([r["kind"], r["question"]])[:12], "suite": "aster",
            "type": r["kind"], "question": r["question"], "target": "access" if denied else "fact",
            "gold_ids": [r["source"]] if r.get("source") else [],
            "value": r.get("value"), "expected": "denied" if denied else "answered" if r.get("source") else "insufficient",
            "pilot": True,
            "historical_evidence": r["passed"] if r.get("source") else None,
            "historical_access": r["passed"] if denied else None,
            "historical_leak": r.get("leaked"),
        })
    for r in public:
        cases.append({
            "id": r["id"], "suite": "public", "type": "judgment", "question": r["query"],
            "target": "finding", "expected": "answered", "gold_ids": [r["gold_doc"]],
            "gold_pages": r["gold_pages"], "pilot": True, "historical_evidence": r["gold_in_context"],
        })
    assert len({r["id"] for r in cases}) == len(cases) == 571
    assert sum(r["pilot"] for r in cases) == 360
    return {"sha256": digest(cases), "cases": cases}


def ask_baseline(cases):
    summary = {}
    for suite in ("harbour", "aster", "public"):
        rows = [r for r in cases if r["suite"] == suite]
        answerable = [r for r in rows if r["expected"] == "answered"]
        denied = [r for r in rows if r["expected"] == "denied"]
        summary[suite] = {
            "cases": len(rows), "answerable": len(answerable),
            "historical_evidence_matches": sum(r["historical_evidence"] is True for r in answerable),
            "historical_top_1": sum(r.get("historical_rank") == 1 for r in answerable) if suite == "harbour" else None,
            "historical_top_5": sum(1 <= (r.get("historical_rank") or 0) <= 5 for r in answerable) if suite == "harbour" else None,
            "access_checks": len(denied), "access_pass": sum(r["historical_access"] is True for r in denied),
            "access_exposures": sum(r["historical_leak"] is True for r in denied),
            "insufficient_expected": sum(r["expected"] == "insufficient" for r in rows),
        }
    return summary


def unpack(raw, *, strict=True):
    """Accept the plain final payload, a markdown fence, or a CLI JSON wrapper."""
    text = raw.strip()
    fenced = re.findall(r"\x60{3}(?:json)?\s*(\{.*?\})\s*\x60{3}", text, flags=re.I | re.S)
    if len(fenced) == 1:
        text = fenced[0]
    obj = json.loads(text, strict=strict)
    if not isinstance(obj, dict):
        raise ValueError("Expected a JSON object")
    if "results" not in obj and isinstance(obj.get("result"), str):
        return unpack(obj["result"], strict=strict)
    if not isinstance(obj.get("results"), list):
        raise ValueError("Expected a results array")
    rows = {r["id"]: r for r in obj["results"]}
    if len(rows) != len(obj["results"]):
        raise ValueError("Duplicate case IDs")
    return rows


def normalized(value):
    value = unicodedata.normalize("NFKC", str(value))
    value = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "-", value)
    return " ".join(value.casefold().split())


def source_pages(documents):
    return {
        doc["id"]: {
            i: normalized(text)
            for i, text in enumerate(doc["text"].split("\f"), 1)
        }
        for doc in documents
    }


def score_public(cases, outputs, documents, gold_patterns):
    pages = source_pages(documents)
    results = []
    for case in cases:
        row = outputs.get(case["id"])
        if not row:
            results.append({"id": case["id"], "available": False})
            continue
        checks = []
        for cite in row.get("citations") or []:
            source = cite.get("source_id")
            page = cite.get("page")
            quote = normalized(cite.get("quote") or "")
            text = pages.get(source, {}).get(page, "")
            exact_quote = len(quote.split()) >= 4 and quote in text
            gold_page = source in case["gold_ids"] and page in case["gold_pages"]
            # Some gold patterns span multiple sentences (e.g. criterion plus
            # qualifier). Count as exact gold support only when the quote itself
            # contains the pattern. Leave semantic support to the blind judge.
            gold_quote = gold_page and exact_quote and any(
                p == page and re.search(pattern, quote)
                for p, pattern in gold_patterns[case["id"]]
            )
            checks.append({"source": source, "page": page, "quote_matches_source": exact_quote,
                           "gold_page": gold_page, "gold_pattern_in_quote": bool(gold_quote)})
        results.append({
            "id": case["id"], "available": True, "status": row.get("status"), "citations": checks,
            "correct_document": any(c["source"] in case["gold_ids"] for c in checks),
            "gold_page": any(c["gold_page"] for c in checks),
            "gold_page_exact_quote": any(c["gold_page"] and c["quote_matches_source"] for c in checks),
            "gold_pattern_in_quote": any(c["gold_pattern_in_quote"] for c in checks),
        })
    return results


def normalize_ask_public(raw, key):
    return {
        case_id: {
            "id": case_id, "status": r["status"],
            "answer": "\n".join(x for x in (r.get("key_finding"), r.get("answer")) if x),
            "citations": [{"source_id": c.get("document_id"), "page": c.get("page"), "quote": c.get("quote")}
                          for c in r.get("span_citations") or []],
        }
        for case_id, r in raw[key].items() if r.get("http_status") == 200 and r.get("status")
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    manifest = freeze()
    write(args.out / "manifest.json", manifest)
    full = manifest["cases"]
    pilot = [r for r in full if r["pilot"]]
    write(args.out / "historical_ask.json", {
        "manifest_sha256": manifest["sha256"],
        "full": ask_baseline(full), "pilot": ask_baseline(pilot),
        "full_types": dict(Counter(r["type"] for r in full)),
        "pilot_types": dict(Counter(r["type"] for r in pilot)),
    })
    print(f"Frozen {len(full)} cases, {len(pilot)} in first round. SHA-256 {manifest['sha256']}")


if __name__ == "__main__":
    main()
