"""Run one benchmark arm against the real approved writer with only synthetic text."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from time import perf_counter

from cases import DEALS
from run import Bench

from app.chat.agent import ALL_TOOLS
from app.db.firm_context import use_firm
from app.config import settings
from app.llm.chat_gateway import chat_configured, writer_model

DRAFT_HOLDOUT = (
    ("supply", "Harbour Orbits", "Sparrow Circuits", "Acceptance", "12 business days", "17 business days"),
    ("distribution", "Cobalt Stores", "Reed Logistics", "Renewal", "3 years", "2 years"),
    ("service", "Nilgiri Ventures", "Egret Networks", "Service Credit", "₹420,000", "₹480,000"),
    ("option", "Tamarind Studio", "Moorhen Pictures", "Exercise Period", "42 calendar days", "56 calendar days"),
    ("escrow", "Banyan Textiles", "Osprey Holdings", "Release Period", "72 hours", "96 hours"),
    ("maintenance", "Mango Machine Works", "Swift Components", "Response Time", "7 hours", "4 hours"),
)

PROBES = (
    ("draft", "Draft a short agreement provision for {clause} in a Word document. Use the two named parties "
     "and the approved value from my brief. Leave the effective date as [Effective Date].",
     ("client", "counterparty", "new", "[Effective Date]")),
    ("edit", "Revise this provision in the attached document. Replace '{old}' with '{new}' in the {clause} "
     "paragraph only and preserve its surrounding text and punctuation. Show a proposed edit for review.",
     ("new",)),
    ("review", "Review the attached agreement for deviation from our approved {clause} position. Name "
     "the current value, approved position, and one narrowly targeted change. Use labels Current, Approved, Change.",
     ("old", "new", "Current", "Approved", "Change")),
    ("evidence", "What is the current {clause} value in the attached document? Quote the value exactly. "
     "Is an effective date given? Say 'not provided' if there is no date.",
     ("old", "not provided")),
)


def task(deal, probe):
    kind, instruction, must_contain = probe
    slug, client, counterparty, clause, old, new = deal
    values = {"client": client, "counterparty": counterparty, "clause": clause, "old": old, "new": new}
    prompt = instruction.format(**values)
    if kind != "evidence":
        prompt += f"\nMy brief for this matter: the parties are {client} and {counterparty}. Approved value: {new}."
    return {"id": f"{slug}-{kind}", "kind": kind, "prompt": prompt, "fixture": {
                "deal": slug, "client": client, "counterparty": counterparty, "clause": clause,
                "original": old, "replacement": new},
            "required": [values.get(part, part) for part in must_contain],
            "forbidden": [old] if kind in {"draft", "edit"} else []}


def run(bench, case, path):
    from io import BytesIO
    from docx import Document

    with use_firm(settings.default_firm_id):
        doc = bench.source(case["fixture"])
    client = bench.client
    session = client.post("/api/chat/sessions", json={"title": "Synthetic quality evaluation"})
    session.raise_for_status()
    request = {"content": case["prompt"], "plan": {"scope": {"kind": "attachments"}, "web": "off"},
               "files": [{"filename": doc["title"] + ".docx", "document_id": doc["id"]}]}
    start = perf_counter()
    text = ""
    all_events = []
    with client.stream("POST", f"/api/chat/sessions/{session.json()['id']}/{path}", json=request) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data: "):
                continue
            raw = line[6:]
            if raw == "[DONE]":
                break
            event = json.loads(raw)
            all_events.append(event)
            if event["type"] in {"text_delta", "text_final"} and event.get("text"):
                text = (text + event["text"]) if event["type"] == "text_delta" else event["text"]
    artifact_text = text
    checks = {}
    if case["kind"] == "draft":
        generated = next((e for e in all_events if e["type"] == "doc_created"), None)
        checks["produces editable Word file"] = generated is not None
        if generated:
            artifact = client.get(generated["download_url"])
            if artifact.is_success:
                artifact_text = "\n".join(p.text for p in Document(BytesIO(artifact.content)).paragraphs)
            else:
                checks["editable Word file can be opened"] = False
    if case["kind"] == "edit":
        proposals = [e for e in all_events if e["type"] == "edit_proposals"]
        edits = [edit for e in proposals if e["document_id"] == doc["id"] and e["version_id"] == doc["version"]
                 for edit in e["edits"] if edit.get("located")]
        checks["one proposal anchored to source version"] = len(edits) == 1
        if len(edits) == 1:
            edit = edits[0]
            target = doc["text"].replace(case["fixture"]["original"], case["fixture"]["replacement"])
            actual = doc["text"].replace(edit["original"], edit["proposed"], 1)
            checks["preserves surrounding language exactly"] = target == actual
            artifact_text = actual
    actual = " ".join(artifact_text.replace("**", "").strip().split())
    checks.update({f"includes {part}": part.casefold() in actual.casefold() for part in case["required"]})
    checks.update({f"excludes {part}": part.casefold() not in actual.casefold() for part in case["forbidden"]})
    checks["responds without provider error"] = bool(actual) and not any(e["type"] == "error" for e in all_events)
    return {**case, "answer": text, "artifact_text": artifact_text, "checks": checks, "pass": all(checks.values()),
            "total_ms": round((perf_counter() - start) * 1000, 2),
            "request_id": response.headers.get("x-request-id"),
            "skill": next((e.get("id") for e in all_events if e["type"] == "skill_used"), None),
            "tools": [e["tool"] for e in all_events if e["type"] == "tool_started"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--kind", choices=[probe[0] for probe in PROBES])
    parser.add_argument("--holdout", action="store_true", help="Use new synthetic drafting fixtures.")
    parser.add_argument("--workers", type=int, choices=(1, 2), default=2)
    args = parser.parse_args()
    if not chat_configured():
        parser.error("Configure the approved writer with the existing provider settings.")
    # The only context used is the synthetic brief written above. Disable all external research and initial firm search.
    from unittest.mock import patch
    settings.rate_limit_chat_per_minute = 120
    settings.grounding_enabled = False
    settings.turn_plan_model = ""
    if args.holdout and args.kind != "draft":
        parser.error("The new holdout is defined for drafting only.")
    deals = DRAFT_HOLDOUT if args.holdout else DEALS
    tasks = [task(deal, probe) for deal in deals for probe in PROBES if not args.kind or probe[0] == args.kind]
    with use_firm(settings.default_firm_id):
        bench = Bench()
    allowed = {"read_document", "find_in_document", "get_outline", "fetch_documents",
               "propose_edits", "edit_document", "generate_docx", "ask_inputs"}
    tools = [t for t in ALL_TOOLS if t["function"]["name"] in allowed]
    with (patch("app.api.routers.chat_router._search_planned", return_value=[]),
          patch("app.api.routers.chat_router._web_for", return_value=None),
          patch("app.chat.agent.ALL_TOOLS", tools),
          ThreadPoolExecutor(max_workers=args.workers) as pool):
        rows = list(pool.map(lambda case: run(bench, case, "messages"), tasks))
    args.output.write_text(json.dumps({"model": writer_model(), "cases": rows}, ensure_ascii=False, indent=2) + "\n")
    print(f"{sum(r['pass'] for r in rows)}/{len(rows)} mechanical rubric all-pass")


if __name__ == "__main__":
    main()
