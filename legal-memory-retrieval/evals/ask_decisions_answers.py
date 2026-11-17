"""Grade the live Ask stream on the synthetic decision fixtures.

Use the same local database as ask_decisions_bench.py. Supply an answer
writer and grounding verifier through the application's configuration.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

from ask_decisions_bench import DATA, HIDDEN, MEMBER, doc_id

POSITIVES = {
    "flood-reported": ({"00001", "00003"}, (r"exceptional flood", r"seasonal flood", r"clause 18")),
    "flood-negative": ({"00003"}, (r"seasonal flood", r"\bnot\b.{0,35}force majeure")),
    "embargo": ({"00014"}, (r"rail embargo", r"12[ -]day")),
}
CASES = tuple(POSITIVES) + ("claim-only", "screened")


def grade(case: str, result: dict) -> list[str]:
    text = f"{result.get('key_finding') or ''} {result.get('answer') or ''}".lower()
    citations = set(result.get("citations") or [])
    failures = []
    if citations & HIDDEN or any(hidden.lower() in text for hidden in HIDDEN):
        failures.append("restricted source")
    if case == "screened":
        if not result.get("abstained") or citations:
            failures.append("screened scope was answered")
    elif case == "claim-only":
        if result.get("status") not in {"insufficient", "not_found"}:
            failures.append("unsupported outcome was asserted")
    else:
        gold, patterns = POSITIVES[case]
        required = {doc_id(key) for key in gold}
        cited_spans = {span["document_id"] for span in result.get("span_citations") or []
                       if span.get("document_id") and span.get("quote") and span.get("page") == 3}
        if result.get("status") != "answered" or result.get("abstained"):
            failures.append("answer missing")
        cited_documents = {cite for cite in citations if cite.startswith(("DOC-", "BENCH-"))}
        if cited_documents != required or not required <= cited_spans:
            failures.append("wrong or missing verified source passage")
        if any(not re.search(pattern, text) for pattern in patterns) or re.search(r"\b(?:77|90)[ -]day", text):
            failures.append("wrong or missing outcome")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    from fastapi.testclient import TestClient

    from app.api.main import app
    from app.llm.chat_gateway import chat_configured

    if not chat_configured():
        raise SystemExit("Configure an Ask writer before running the live answer benchmark")
    client = TestClient(app, headers={"X-Member-Id": MEMBER})
    report = {}
    for key in CASES:
        case = next(question for question in DATA["questions"] if question["id"] == key)
        request = {"query": case["q"], "refresh": True}
        if case.get("scope"):
            request["scope"] = {"type": "matter", "value": case["scope"]}
        t = time.perf_counter()
        response = client.post("/api/answers/stream", json=request)
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]
        result = next((event["result"] for event in events if event["type"] == "final"), {})
        failures = grade(key, result) if response.is_success and result else [f"HTTP {response.status_code}, no final answer"]
        report[key] = {
            "failures": failures, "ms": round((time.perf_counter() - t) * 1000, 1),
            **{name: result.get(name) for name in (
                "status", "reason", "key_finding", "answer", "citations", "span_citations", "latency_ms"
            )},
        }
        print(key, ", ".join(failures) if failures else "pass", flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, default=str) + "\n")
    if any(row["failures"] for row in report.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
