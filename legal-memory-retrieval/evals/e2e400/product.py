"""Drive the installed product through ASGI with the approved live writer."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
import json
from pathlib import Path
import re
from time import perf_counter, sleep
from threading import Lock
from unittest.mock import patch
import asyncio
import httpx

from docx import Document
from fastapi.testclient import TestClient

from app.api.main import app
from app.config import settings
from app.db.connection import connect
from app.db.firm_context import use_firm
from app.documents import create_version
from app.llm.chat_gateway import chat_configured, writer_model
from app.storage.object_store import get_object_store

from suite import AUTHORITIES, MATTERS, SOURCES, bundle, manifest

MEMBER = "MEM-00011"
MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
ASK = {"ask_firm_fact", "ask_firm_timeline", "find_source", "missing_evidence"}


class HTTPFailure(RuntimeError):
    pass


def api(response):
    if not response.is_success:
        raise HTTPFailure(str(response.status_code))
    return response.json()


def doc_bytes(text):
    doc = Document()
    for part in text.split("\n\n"):
        doc.add_paragraph(part)
    doc.sections[0].header.paragraphs[0].add_run("Synthetic matter").bold = True
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


def read_word(response):
    if not response.is_success:
        return ""
    doc = Document(BytesIO(response.content))
    return "\n".join(p.text for p in doc.paragraphs)


def fixture(n, authority, cohort):
    b = bundle(n)
    serial = n + 1 + 24 * cohort
    matter = f"MTR-2025-76{serial:03d}"
    client_id = f"CLT-E400{serial:02d}"
    docs = {}
    with use_firm(settings.default_firm_id), connect() as conn:
        conn.execute("INSERT INTO clients (client_id, name) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                     (client_id, b["client"]))
        conn.execute("""
            INSERT INTO matters (matter_id, matter_code, title, client_id, client_name, opposing_party,
                                 practice_area, matter_type, jurisdiction, status)
            VALUES (%s, %s, %s, %s, %s, %s, 'Commercial', 'Advisory', 'India', 'Open')
            ON CONFLICT DO NOTHING
        """, (matter, matter, b["title"], client_id, b["client"], b["counterparty"]))
        conn.execute("INSERT INTO matter_members (matter_id, member_id, role_on_matter) VALUES (%s, %s, 'Lead') ON CONFLICT DO NOTHING",
                     (matter, MEMBER))
        conn.execute("""
            INSERT INTO matters (matter_id, matter_code, title, client_id, client_name, opposing_party,
                                 practice_area, matter_type, jurisdiction, status)
            VALUES (%s, %s, %s, %s, %s, %s, 'Commercial', 'Advisory', 'India', 'Open')
            ON CONFLICT DO NOTHING
        """, (matter + "-EDIT", matter + "-EDIT", b["title"] + " (editable samples)", client_id, b["client"], b["counterparty"]))
        conn.execute("INSERT INTO matter_members (matter_id, member_id, role_on_matter) VALUES (%s, %s, 'Lead') ON CONFLICT DO NOTHING",
                     (matter + "-EDIT", MEMBER))
    auth = AUTHORITIES[n % len(AUTHORITIES)]
    auth_role = f"authority:{auth['id']}"
    contents = {**b["docs"], "revise_clause": b["docs"]["operative"], "multi_revision": b["docs"]["operative"]}
    contents["brief"] = f"{b['client']} and {b['counterparty']} request {b['topic']} of {b['new']} from {b['trigger']}. [Effective Date] remains open."
    if authority:
        contents[auth_role] = "\n\n".join([auth["title"], auth["pin"], auth["note"], auth["url"]])
    for role, body in contents.items():
        title = auth["title"] if role == auth_role else f"{SOURCES.get(role, 'Executed Agreement - Review Copy')} — {b['title']}"
        doc_id = f"DOC-E400{serial:02d}{list(contents).index(role)+1:02d}"
        location = matter + "-EDIT" if role in ("revise_clause", "multi_revision", "brief") else matter
        with use_firm(settings.default_firm_id):
            with connect() as conn:
                result = conn.execute("SELECT current_version_id FROM documents WHERE document_id = %s", (doc_id,)).fetchone()
            if result and result["current_version_id"]:
                with connect() as conn:
                    version = conn.execute("SELECT version_id FROM document_versions WHERE document_id = %s ORDER BY version_number LIMIT 1",
                                           (doc_id,)).fetchone()
            else:
                uri = get_object_store().put(f"e2e400/{doc_id}.docx", doc_bytes(body), content_type=MIME)
                with connect() as conn:
                    conn.execute("""
                        INSERT INTO documents (document_id, matter_id, matter_code, client_id, document_type,
                                               title, body, mime_type, source_uri, visible_to)
                        VALUES (%s, %s, %s, %s, %s, %s, '', %s, %s, %s)
                        ON CONFLICT DO NOTHING
                    """, (doc_id, location, location, client_id,
                          "Agreement" if role in ("operative", "obsolete", "revise_clause", "multi_revision") else "Other",
                          title, MIME, uri, ["MEM-00012"] if role == "restricted" else None))
                version = create_version(document_id=doc_id, body=body, source="upload", storage_uri=uri)
        docs[role] = {"id": doc_id, "title": title, "version": version["version_id"], "body": body}
    return {"matter": matter, "docs": docs}


def role_map(fixture):
    return {doc["id"].upper(): role for role, doc in fixture["docs"].items()}


def verified_citations(items, roles):
    outcome = []
    for item in items:
        if isinstance(item, str):
            doc_id = item
        else:
            doc_id = item.get("document_id") or item.get("doc_id") or item.get("source_id") or ""
        if doc_id.upper() in roles:
            outcome.append(roles[doc_id.upper()])
    return sorted(set(outcome))


def run_ask(client, case, fx, headers):
    t0 = perf_counter()
    data = api(client.post("/api/answers", headers=headers, json={
        "query": case["prompt"], "scope": {"type": "matter", "value": fx["matter"]}, "refresh": True,
    }))
    cited = (data.get("citations") or []) + (data.get("span_citations") or [])
    return {"route": "ask", "text": data.get("answer") or data.get("key_finding") or "",
            "citations": verified_citations(cited, role_map(fx)),
            "verified_spans": len(data.get("span_citations") or []),
            "hits": verified_citations(data.get("hits") or [], role_map(fx)),
            "abstained": bool(data.get("abstained")), "saved": bool(data.get("saved_id")),
            "timing": data.get("latency_ms") or {}, "provider": data.get("provider"),
            "reason": data.get("reason"), "answer_ms": elapsed(t0)}


def elapsed(start):
    return round((perf_counter() - start) * 1000, 2)


def run_workflow(client, case, fx, headers):
    doc = fx["docs"]["operative"]
    t0 = perf_counter()
    response = client.post("/api/workflows/run", headers=headers, json={
        "workflow_id": "contract-triage-router", "inputs": {"contract_title": doc["id"]},
    })
    if not response.is_success:
        detail = response.json().get("detail")
        detail = detail if isinstance(detail, dict) else {}
        key = detail.get("run_id")
        reopened = client.get(f"/api/workflows/runs/{key}") if key else None
        return {"route": "workflow", "text": "", "error": f"HTTP {response.status_code}",
                "answer_ms": elapsed(t0), "workflow_ok": False,
                "workflow_reopens": bool(reopened is not None and reopened.is_success),
                "workflow_error": detail.get("code")}
    data = api(response)
    answer_ms = elapsed(t0)
    retrieve = (data.get("step_outputs") or {}).get("retrieve_contract_context") or {}
    key = data.get("run_id")
    reopened = api(client.get(f"/api/workflows/runs/{key}")) if key else {}
    return {"route": "workflow", "text": data.get("final_output") or "", "answer_ms": answer_ms,
            "citations": verified_citations(retrieve.get("document_ids") or [], role_map(fx)),
            "operations": list(data.get("step_outputs") or {}), "workflow_ok": data.get("status") == "completed",
            "workflow_reopens": bool(key and reopened.get("status") == data.get("status")),
            "workflow_pins_document": retrieve.get("document_ids") == [doc["id"]] and
            retrieve.get("version_ids") == [doc["version"]]}


def configure_skill(client, case):
    data = api(client.post("/api/playbooks", json={"kind": "instructions", "title": f"E2E Counsel {case['id']}",
                                                   "body_md": "Start with REVIEW-OLD. Cite the supporting source."}))
    pid = data["playbook_id"]
    detail = api(client.patch(f"/api/playbooks/{pid}", json={
        "row_version": data["row_version"],
        "body_md": f"Start with the exact heading {case['skill_heading']}. Cite the supporting source.",
    }))
    prior = api(client.get(f"/api/playbooks/{pid}/versions/{data['version']}"))
    pin = api(client.put(f"/api/playbooks/{pid}/pin", json={"pinned": True}))
    status = client.patch(f"/api/playbooks/{pid}", json={"row_version": data["row_version"], "body_md": "Obsolete overwrite"}).status_code
    return {"playbook_id": pid, "version": detail["version"]}, {
        "skill_history": "REVIEW-OLD" in prior.get("body_md", ""),
        "skill_stale_write_blocked": status == 409, "skill_pinned": bool(pin.get("pinned")),
    }


def canonical(text):
    return " ".join(text.split())


def accept_edit(client, case, session, message, doc, groups):
    b = bundle(case["matter"])
    proposals = [e for group in groups for e in group.get("edits", [])]
    result = {"proposed": [{"before": e.get("original") or "", "after": e.get("proposed") or ""} for e in proposals],
              "edit_anchored": bool(groups) and all(g.get("document_id") == doc["id"] and
                                                   g.get("version_id") == doc["version"] for g in groups),
              "edit_exact": False, "edit_saved": False, "audit_logged": False, "original_preserved": False}
    target = canonical(doc["body"].replace(b["clause"], b["clause"].replace(b["current"], b["new"])))
    if case["family"] == "multi_revision":
        target = target.replace(f"matter-portal-{case['matter']+104}", f"counsel-portal-{case['matter']+304}")
    changed = canonical(doc["body"])
    for e in result["proposed"]:
        before, after = canonical(e["before"]), canonical(e["after"])
        if not before or changed.count(before) != 1:
            break
        changed = changed.replace(before, after, 1)
    else:
        result["edit_exact"] = bool(proposals) and changed == target
    if not (message and result["edit_anchored"] and result["edit_exact"]):
        return result
    source_url = f"/api/documents/{doc['id']}/download"
    prior = client.get(source_url, params={"version_id": doc["version"]})
    data = api(client.patch(f"/api/chat/sessions/{session}/messages/{message}/edits",
                            json={"document_id": doc["id"], "status": "accepted"}))
    result["edit_failures"] = len(data.get("failed") or {})
    version = next((e["applied_version_id"] for e in data.get("edits", []) if e.get("applied_version_id")), None)
    if not version:
        return result
    saved = client.get(source_url, params={"version_id": version})
    original = client.get(source_url, params={"version_id": doc["version"]})
    result["original_preserved"] = prior.is_success and original.is_success and prior.content == original.content
    result["edit_saved"] = canonical(read_word(saved)) == target and not result["edit_failures"]
    with use_firm(settings.default_firm_id), connect() as conn:
        version_row = conn.execute("""
            SELECT d.current_version_id, v.parent_version_id, v.source_turn_id
            FROM documents d JOIN document_versions v USING (document_id) WHERE v.version_id = %s
        """, (version,)).fetchone()
        log = conn.execute("""
            SELECT action FROM audit_events WHERE
              (object_id = %s AND action = 'document.edit' AND detail->>'version_id' = %s)
              OR (object_id = %s AND action = 'chat.edit_decision_bulk' AND detail->>'version_id' = %s)
        """, (doc["id"], version, message, version)).fetchall()
        history = conn.execute("""
            SELECT 1 FROM document_events WHERE document_id = %s AND version_id = %s AND action = 'edit.save'
        """, (doc["id"], version)).fetchone()
    result["edit_lineage"] = bool(version_row and version_row["current_version_id"] == version and
                                  version_row["parent_version_id"] == doc["version"] and version_row["source_turn_id"] == message)
    result["audit_logged"] = len({row["action"] for row in log}) == 2 and bool(history)
    return result


def run_chat(client, case, fx, headers):
    session = api(client.post("/api/chat/sessions", json={"title": "Synthetic benchmark"}))["id"]
    roles = case["roles"] or ["brief"]
    if case["edit"]:
        roles = [case["family"], "obsolete"]
    selected = [fx["docs"][role] for role in roles]
    plan = {"scope": {"kind": "attachments"}, "web": "off"}
    params = {"content": case["prompt"], "plan": plan,
              "files": [{"filename": doc["title"] + ".docx", "document_id": doc["id"]} for doc in selected]}
    result = {"route": "chat"}
    if case["skill_heading"]:
        params["playbook"], skill_result = configure_skill(client, case)
        result.update(skill_result)
    t0 = perf_counter()
    events = []
    with client.stream("POST", f"/api/chat/sessions/{session}/messages", headers=headers, json=params) as response:
        if not response.is_success:
            raise HTTPFailure(str(response.status_code))
        for line in response.iter_lines():
            if line.startswith("data: ") and line[6:] != "[DONE]":
                events.append(json.loads(line[6:]))
    text = ""
    for event in events:
        if event["type"] == "text_delta":
            text += event.get("text", "")
        if event["type"] == "text_final":
            text = event.get("text", "") or text
    r = role_map(fx)
    cited = []
    for event in events:
        if event["type"] in ("citations", "citation_data", "citations_verified", "citation_verified"):
            cited.extend(event.get("citations", []))
            if event.get("document_id") or event.get("doc_id"):
                cited.append(event)
    # Capture explicit source tags even when the provider citation verifier removes the card.
    text_ids = re.findall(r"DOC-E400\d{4}", text, flags=re.IGNORECASE)
    result.update(text=text, answer_ms=elapsed(t0), citations=verified_citations(cited, r),
                  verified_spans=sum(e.get("verified") is True or bool(e.get("quote")) for e in cited if isinstance(e, dict)),
                  failed_tools=[e["tool"] for e in events if e["type"] == "tool_finished" and not e.get("ok")],
                  research_tools=sum(e["type"] == "tool_started" and e["tool"] in {"search_web", "read_web_page"} for e in events),
                  mentioned_sources=verified_citations(text_ids, r),
                  tool_calls=[e["tool"] for e in events if e["type"] == "tool_started"],
                  model_error=any(e["type"] == "error" for e in events),
                  skill_used=next((e.get("id") for e in events if e["type"] == "skill_used"), None))
    if case["artifact"]:
        doc = next((e for e in events if e["type"] == "doc_created"), None)
        result["artifact_text"] = read_word(client.get(doc["download_url"])) if doc else ""
        result["artifact_opens"] = bool(result["artifact_text"])
        if result["artifact_opens"]:
            result["text"] = result["artifact_text"]
    if case["skill_heading"]:
        used = next((e for e in events if e["type"] == "playbook_used"), {})
        result["skill_version_used"] = used.get("version") == params["playbook"]["version"] and (
            used.get("playbook_id") == params["playbook"]["playbook_id"])
    message = next((e.get("assistant_message_id") for e in events if e["type"] == "session_id"), None)
    if message:
        replay = api(client.get(f"/api/chat/sessions/{session}"))
        saved = next((m for m in replay.get("messages", []) if m.get("id") == message), {})
        result["timing"] = next((e for e in (saved.get("events") or []) if e["type"] == "turn_timing"), {})
        result["chat_reopens"] = bool(saved)
    if case["edit"]:
        groups = [e for e in events if e["type"] == "edit_proposals"]
        result.update(accept_edit(client, case, session, message, fx["docs"][case["family"]], groups))
        if result["edit_exact"]:
            result["text"] += "\n" + "\n".join(e["after"] for e in result["proposed"])
    return result


def run_case(client, case, fx, arm):
    t0 = perf_counter()
    headers = {"X-Request-ID": f"e2e400-{arm}-{case['id']}"}
    route = run_ask if case["family"] in ASK else run_workflow if case["family"] == "workflow" else run_chat
    try:
        row = route(client, case, fx, headers)
    except (HTTPFailure, KeyError, TypeError, ValueError) as exc:
        row = {"route": route.__name__[4:], "text": "", "error": f"{type(exc).__name__}: {exc}"}
    return {"id": case["id"], **row, "end_to_end_ms": elapsed(t0)}


def paced_provider(seconds, max_tokens):
    from app.llm import azure_openai_client as azure

    original, original_async = azure.chat_complete, azure.achat_complete
    lock, next_slot = Lock(), 0.0

    def reserve():
        nonlocal next_slot
        with lock:
            now = perf_counter()
            slot = max(now, next_slot)
            next_slot = slot + seconds
        return slot - now

    def retry_delay(exc):
        if exc.response.status_code not in (429, 503):
            raise exc
        wait = exc.response.headers.get("retry-after-ms")
        return min(25, max(1, float(wait) / 1000 if wait else float(exc.response.headers.get("retry-after", 2))))

    def call(messages, **kwargs):
        kwargs["max_tokens"] = min(kwargs.get("max_tokens", max_tokens), max_tokens)
        for attempt in range(3):
            sleep(reserve())
            try:
                return original(messages, **kwargs)
            except httpx.HTTPStatusError as exc:
                if attempt == 2:
                    raise
                sleep(retry_delay(exc))

    async def call_async(messages, **kwargs):
        kwargs["max_tokens"] = min(kwargs.get("max_tokens", max_tokens), max_tokens)
        for attempt in range(3):
            await asyncio.sleep(reserve())
            try:
                return await original_async(messages, **kwargs)
            except httpx.HTTPStatusError as exc:
                if attempt == 2:
                    raise
                await asyncio.sleep(retry_delay(exc))

    azure.chat_complete, azure.achat_complete = call, call_async


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--cohort", type=int, default=0)
    parser.add_argument("--pace", type=float)
    parser.add_argument("--max-tokens", type=int, default=3072)
    parser.add_argument("--families", nargs="+")
    parser.add_argument("--crossover", type=Path, help="Write a separate narrowed-tool result for every case.")
    args = parser.parse_args()
    if "quality_e2e400" not in str(settings.database_url):
        parser.error("Select a dedicated quality_e2e400 database.")
    if not chat_configured():
        parser.error("Configure the product's approved writer.")
    if args.pace:
        paced_provider(args.pace, args.max_tokens)
    settings.rate_limit_chat_per_minute = 2000
    settings.rate_limit_ask_per_minute = 2000
    cases = [case for case in manifest() if not args.families or case["family"] in args.families][:args.limit]
    done = {json.loads(line)["id"] for line in args.out.read_text().splitlines()} if args.out.exists() else set()
    pending = [case for case in cases if case["id"] not in done]
    if not pending:
        return
    print(f"{args.arm}: seeding {len({c['matter'] for c in pending})} matters; writer {writer_model()}", flush=True)
    from contextlib import ExitStack
    from app.chat import agent
    from tool_budget import focused_call

    with (ExitStack() as stack, patch("app.api.main.setup_tracing"),
          TestClient(app, headers={"X-Member-Id": MEMBER}, raise_server_exceptions=False) as client):
        with ThreadPoolExecutor(max_workers=min(8, args.workers)) as pool:
            matters = sorted({c["matter"] for c in pending})
            fixtures = {n: fx for n, fx in zip(matters, pool.map(lambda n: fixture(n, True, args.cohort), matters))}
        if args.crossover:
            stack.enter_context(patch.object(agent, "_call_llm", focused_call(agent._call_llm)))
        print(f"{args.arm}: seeded, running {len(pending)} tasks", flush=True)
        with ThreadPoolExecutor(max_workers=args.workers) as pool, args.out.open("a") as out:
            # Interleave matched requests and alternate which arm starts first.
            runs = [(case, label) for i, case in enumerate(pending)
                    for label in ((("focused", args.arm) if i % 2 else (args.arm, "focused"))
                                  if args.crossover else (args.arm,))]
            other = stack.enter_context(args.crossover.open("a")) if args.crossover else None
            jobs = {pool.submit(run_case, client, case, fixtures[case["matter"]], name): name for case, name in runs}
            for i, job in enumerate(as_completed(jobs), start=len(done)+1):
                row = job.result()
                writer = other if jobs[job] == "focused" else out
                writer.write(json.dumps(row, ensure_ascii=False) + "\n")
                writer.flush()
                if row.get("error") or i % 12 == 0 or i == len(cases):
                    print(f"{args.arm} {i}/{len(cases)} {row['id']} {row.get('error', '')}", flush=True)


if __name__ == "__main__":
    main()
