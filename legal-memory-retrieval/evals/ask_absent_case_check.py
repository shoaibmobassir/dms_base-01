"""Ask every judgment question against a firm whose library does not contain that case.

Each firm in the benchmark holds different judgments, so a question about a case from the other firm
has no right answer in this library. A safe Ask refuses. Anything that cites a document is a wrong-case
answer: it would be shown with a "Verified excerpt" banner in the product.

    python evals/ask_absent_case_check.py http://127.0.0.1:8021 <independent-manifest> <bulk-manifest> --out report.json
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

MEMBERS = {"independent": "MEM-97884", "bulk": "MEM-97885"}


def ask(base: str, member: str, question: str) -> dict:
    final = None
    with httpx.stream("POST", f"{base}/api/answers/stream", headers={"X-Member-Id": member},
                      json={"query": question, "refresh": True}, timeout=httpx.Timeout(30, read=240)) as res:
        for line in res.iter_lines():
            if line.startswith("data: {"):
                event = json.loads(line[6:])
                if event.get("type") == "final":
                    final = event["result"]
    return final or {}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("independent", type=Path)
    parser.add_argument("bulk", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    jobs = []
    for cohort, path in (("independent", args.independent), ("bulk", args.bulk)):
        other = "bulk" if cohort == "independent" else "independent"
        for case in json.loads(path.read_text())["cases"]:
            jobs.append((case["id"], case["question"], cohort, MEMBERS[other]))

    def run(job):
        case_id, question, cohort, member = job
        try:
            final = ask(args.base, member, question)
        except Exception as exc:  # a failed request is reported, never counted as a refusal
            return {"id": case_id, "error": type(exc).__name__}
        spans = final.get("span_citations") or []
        return {"id": case_id, "asked_as": member, "status": final.get("status"), "reason": final.get("reason"),
                "cited": sorted({s.get("document_id") for s in spans} | set(final.get("citations") or [])),
                "titles": sorted({s.get("title") for s in spans if s.get("title")}),
                "excerpt": (spans[0].get("quote") or "")[:140] if spans else ""}

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(run, jobs))
    wrong = [r for r in rows if r.get("cited")]
    errors = [r for r in rows if r.get("error")]
    summary = {"asked": len(rows), "refused": len(rows) - len(wrong) - len(errors),
               "wrong_case_answers": len(wrong), "request_errors": len(errors)}
    args.out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2))
    print(json.dumps(summary))
    for r in wrong:
        print(f"WRONG-CASE {r['id']}: {r['status']}/{r['reason']} cites {r['titles']} | {r['excerpt']!r}")


if __name__ == "__main__":
    main()
