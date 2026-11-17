"""Run identical synthetic component and HTTP contracts on the release and MVP1."""
from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import ExitStack
import io
import json
import math
from pathlib import Path
import subprocess
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from docx import Document
from fastapi.testclient import TestClient

from app.api.main import app
from app.chat.tools.generation_tools import generate_docx
from app.chat.verify_citations import verify_quote
from app.config import settings
from app.db.connection import connect
from app.db.firm_context import use_firm
from app.documents import create_version, editing
from app.documents.assistant_apply import _place
from app.documents.docx_identity import stamp
from app.drafting.docx_tracked import apply_tracked_changes, formatting_signature, view
from app.llm.model_router import LLMResponse, ModelRouter
from app.retrieval.keyword import keyword_search
from app.storage.object_store import get_object_store

ADMIN = "MEM-00011"
OTHER = "MEM-00012"
MIME = editing.DOCX_MIME


def response_json(response, status=200):
    assert response.status_code == status, f"expected HTTP {status}, got {response.status_code}"
    return response.json()


def word_file(*lines):
    doc = Document()
    doc.add_heading(lines[0], 0)
    for line in lines[1:]:
        paragraph = doc.add_paragraph()
        paragraph.add_run(line)
    doc.sections[0].header.paragraphs[0].add_run("Synthetic matter").bold = True
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


class Bench:
    def __init__(self):
        self.client = TestClient(app, headers={"X-Member-Id": ADMIN})
        self.run_id = uuid4().hex[:10]
        self.measurements = {}
        with connect() as conn:
            self.matter = conn.execute(
                "SELECT matter_id, client_id FROM matters WHERE status = 'Open' ORDER BY matter_id LIMIT 1"
            ).fetchone()
        assert self.matter, "Seed the demo corpus before running benchmarks."

    def source(self, case, *, restricted=False):
        doc_id = f"DOC-EVAL{uuid4().hex[:10].upper()}"
        keyword = "quill" + "".join(chr(97 + int(i, 16)) for i in uuid4().hex[:10])
        title = f"{case['client']} {case['counterparty']} {case['deal']} {keyword}"
        text = f"{case['clause']} applies for {case['original']}."
        data = word_file(title, text, "All unrelated terms stay in force.")
        uri = get_object_store().put(f"mvp1/{self.run_id}/{doc_id}.docx", data, content_type=MIME)
        with connect() as conn:
            conn.execute(
                """INSERT INTO documents (document_id, matter_id, client_id, document_type, title, body,
                                          mime_type, source_uri, visible_to)
                   VALUES (%s, %s, %s, 'Agreement', %s, '', %s, %s, %s)""",
                (doc_id, self.matter["matter_id"], self.matter["client_id"], title, MIME, uri,
                 [ADMIN] if restricted else None),
            )
        version = create_version(document_id=doc_id, body=f"{title}\n\n{text}\n\nAll unrelated terms stay in force.",
                                 source="upload", storage_uri=uri)
        return {"id": doc_id, "version": version["version_id"], "data": data, "title": title, "text": text,
                "keyword": keyword, "route": f"/api/editor/documents/{doc_id}"}

    def next_version(self, source, case, status=201, base=None, identity=None):
        data = word_file(source["title"], source["text"].replace(case["original"], case["replacement"]),
                         "All unrelated terms stay in force.")
        if identity:
            data = stamp(data, *identity)
        return response_json(self.client.post(
            f"{source['route']}/versions", files={"file": ("renamed copy.docx", data, MIME)},
            data={"base_version_id": base or source["version"], "note": "Synthetic update"},
        ), status)

    def draft_artifact(self, c):
        v = c["variant"]
        terms = f"{c['client']} agrees to {c['replacement']} for {c['clause']}."
        expected = [terms]
        section = {"heading": c["clause"], "content": terms}
        if v == 1:
            expected = ["1. Record consent", "2. Confirm signature"]
            section["content"] = "\n\n".join(expected)
        if v == 2:
            expected = [f"₹1,00,000 — {c['counterparty']}’s ceiling"]
            section["content"] = expected[0]
        if v == 3:
            expected = [f"For {c['client']}", f"For {c['counterparty']}"]
            section["content"] = "\n\n".join(expected)
        if v == 4:
            section["table"] = {"headers": ["Term", "Agreed value"], "rows": [[c["clause"], c["replacement"]]]}
        doc = generate_docx(f"{c['deal']} draft", [section], ADMIN)
        result = self.client.get(doc["download_url"])
        assert result.status_code == 200
        exported = Document(io.BytesIO(result.content))
        lines = [p.text for p in exported.paragraphs]
        assert [lines[0], lines[1]] == [f"{c['deal']} draft", c["clause"]]
        assert all(item in lines for item in expected)
        if v == 1 or v == 3:
            assert lines.index(expected[0]) < lines.index(expected[1])
        if v == 4:
            assert [cell.text for cell in exported.tables[0].rows[1].cells] == [c["clause"], c["replacement"]]

    def edit_placement(self, c):
        old, new = c["original"], c["replacement"]
        v = c["variant"]
        source = [f"{c['clause']} was {old}.", "Unrelated provision"]
        edit = {"original": old, "proposed": new}
        expected = (0, source[0].replace(old, new))
        if v == 1:
            source[0] += f" A second limit is {old}."
            expected = None
        if v == 2:
            source[1] = f"Different provision also uses {old}."
            expected = None
        if v in (3, 4):
            edit.update(op="insert_after", pid=0, anchor=source[0] if v == 3 else "Deleted paragraph")
            source.reverse()
            expected = (1, new) if v == 3 else None
        assert _place(source, edit) == expected, "edit placed at an unsafe or incorrect target"

    def document_update(self, c):
        s = self.source(c)
        v = c["variant"]
        identity = None
        status = 201
        base = s["version"]
        if v == 1:
            identity = (s["id"], base)
        if v == 2:
            identity = ("DOC-DIFFERENT", base)
            status = 409
        if v == 3:
            identity = (s["id"], base)
            base = self.next_version(s, c)["version_id"]
            status = 409
        if v == 4:
            self.next_version(s, c)
            status = 409
        result = self.next_version(s, c, status=status, base=base, identity=identity)
        if status == 201:
            before = self.client.get(f"/api/documents/{s['id']}/download", params={"version_id": s["version"]})
            assert before.content == s["data"], "historical bytes changed"
            assert result["version_number"] == 2

    def version_match(self, c):
        s = self.source(c)
        v = c["variant"]
        taken = s["version"]
        head = taken
        if v == 1:
            head = self.next_version(s, c)["version_id"]
        if v == 2:
            taken = "VER-UNKNOWN"
        if v == 3:
            taken = self.source(c)["version"]
        if v == 4:
            taken = None
        match = response_json(self.client.post("/api/word/identify", json={"document_id": s["id"], "version_id": taken}))
        assert match["document_id"] == s["id"] and match["current_version"]["version_id"] == head
        assert match["newer_saved"] == (taken is not None and taken != head)
        if v in (2, 3, 4):
            assert match["file_version"] is None

    def version_history(self, c):
        s = self.source(c)
        updated = self.next_version(s, c)["version_id"]
        v = c["variant"]
        if v == 0:
            with connect() as conn:
                row = conn.execute("""SELECT v.parent_version_id, d.current_version_id FROM document_versions v
                                      JOIN documents d USING (document_id) WHERE v.version_id = %s""",
                                   (updated,)).fetchone()
            assert row == {"parent_version_id": s["version"], "current_version_id": updated}
        elif v == 1:
            data = self.client.get(f"/api/documents/{s['id']}/download", params={"version_id": s["version"]})
            assert data.status_code == 200 and data.content == s["data"]
        elif v == 2:
            diff = response_json(self.client.get(f"{s['route']}/compare", params={"from": s["version"], "to": updated}))
            assert diff["stats"]["changed"] == 1
            assert any(c["original"] in b.get("old", "") and c["replacement"] in b.get("new", "")
                       for b in diff["blocks"])
        else:
            restore = response_json(self.client.post(f"{s['route']}/restore", json={
                "base_version_id": updated if v == 3 else s["version"], "version_id": s["version"],
            }), 201 if v == 3 else 409)
            if v == 3:
                assert restore["version_number"] == 3 and restore["version_id"] not in (updated, s["version"])

    def redline(self, c):
        v = c["variant"]
        lines = [c["client"], f"{c['clause']} requires {c['original']}.", "Existing cross-reference"]
        data = word_file(*lines)
        replacement = lines[1].replace(c["original"], c["replacement"])
        ops = [{"op": "replace", "pid": 1, "text": replacement}]
        expected = [lines[0], replacement, lines[2]]
        if v == 1:
            ops = [{"op": "delete", "pid": 1}]
            expected.pop(1)
        if v in (2, 3):
            ops = [{"op": "insert_after", "pid": 1, "text": c["replacement"]}]
            expected = lines[:2] + [c["replacement"], lines[2]]
            if v == 3:
                ops.append({"op": "replace", "pid": 2, "text": c["counterparty"]})
                expected[-1] = c["counterparty"]
        out, _ = apply_tracked_changes(data, ops)
        assert view(out, accept=False) == lines
        assert view(out, accept=True) == expected
        if v == 4:
            old, new = (Document(io.BytesIO(payload)) for payload in (data, out))
            assert formatting_signature(old.paragraphs[0]._p) == formatting_signature(new.paragraphs[0]._p)
            assert new.sections[0].header.paragraphs[0].runs[0].bold

    def ask(self, c, question, streaming=False):
        session = response_json(self.client.post("/api/chat/sessions", json={"title": "MVP1 synthetic case"}))
        route = f"/api/chat/sessions/{session['id']}"
        path = "messages" if streaming else "ask"
        answer = self.client.post(f"{route}/{path}", json={
            "content": question, "plan": {"scope": {"kind": "attachments"}, "web": "off"},
        }, headers={"X-Request-ID": c["id"]})
        assert answer.status_code == 200, f"assistant HTTP {answer.status_code}"
        if not streaming:
            return answer.json()["events"]
        saved = response_json(self.client.get(route))
        assert answer.headers["x-request-id"] == c["id"]
        return saved["messages"][-1]["events"]

    def skill_routing(self, c):
        v = c["variant"]
        questions = (
            "Draft a short agreement for ", "Revise this contract for ", "Review this agreement for risks for ",
            "Research the statutory position for ", "Who held the file for ",
        )
        events = self.ask(c, questions[v] + c["client"])
        used = [e for e in events if e["type"] == "skill_used"]
        if v == 4:
            assert not used, "lookup should not load a specialized skill"
        else:
            assert len(used) == 1 and used[0]["id"] == c["criterion"] and len(used[0]["digest"]) == 64

    def run_workflow(self, c, *, source=None, drafting=False, inputs=None):
        if drafting:
            data = {"rights_holder": c["client"], "infringing_party": c["counterparty"],
                    "infringement_details": f"Synthetic use of the {c['deal']} trade name."}
            return self.client.post("/api/workflows/run", json={"workflow_id": "cease-and-desist-drafter",
                                                               "inputs": data if inputs is None else inputs})
        return self.client.post("/api/workflows/run", json={"workflow_id": "contract-triage-router",
                                                           "inputs": {"contract_title": source["id"] if source else "DOC-NONE"}})

    def workflow(self, c):
        v = c["variant"]
        if v == 0:
            run = response_json(self.run_workflow(c, drafting=True))
            assert run["status"] == "completed" and c["client"] in run["final_output"]
            assert run["inputs"]["remedy_deadline_days"] == 10
        elif v in (1, 2):
            data = {"rights_holder": c["client"], "infringing_party": c["counterparty"], "infringement_details": c["deal"]}
            if v == 1:
                del data["rights_holder"]
            else:
                data["remedy_deadline_days"] = "soon"
            response_json(self.run_workflow(c, drafting=True, inputs=data), 422)
        elif v == 3:
            s = self.source(c)
            result = response_json(self.run_workflow(c, source=s))
            step = result["step_outputs"]["retrieve_contract_context"]
            assert step.get("document_ids") == [s["id"]] and step.get("version_ids") == [s["version"]]
        else:
            response_json(self.run_workflow(c), 422)

    def workflow_tracking(self, c):
        from app.api.routers import workflows_router

        v = c["variant"]
        if v == 2:
            failing = RuntimeError("fixture writer is unavailable")
            with (patch.object(ModelRouter, "complete", side_effect=failing),
                  patch("app.workflows.engine.achat_complete", side_effect=failing, create=True)):
                result = self.run_workflow(c, drafting=True)
            error = response_json(result, 502)["detail"]
            status = response_json(self.client.get(f"/api/workflows/runs/{error['run_id']}"))
            assert status["status"] == "error" and status["error_code"] == "step_failed" and status["step_outputs"]
            return
        source = self.source(c) if v == 4 else None
        created = response_json(self.run_workflow(c, source=source, drafting=v != 4))
        endpoint = f"/api/workflows/runs/{created['run_id']}"
        if v == 0:
            # A restarted server has none of its old process memory.
            if hasattr(workflows_router, "_RUNS_DB"):
                workflows_router._RUNS_DB.clear()
            assert response_json(self.client.get(endpoint))["final_output"] == created["final_output"]
        elif v == 1:
            response_json(self.client.get(endpoint, headers={"X-Member-Id": OTHER}), 404)
        elif v == 3:
            recent = response_json(self.client.get("/api/workflows/runs/recent"))
            assert any(row["run_id"] == created["run_id"] and row["status"] == "completed" for row in recent)
        elif v == 4:
            with connect() as conn:
                conn.execute("UPDATE documents SET archived_at = now() WHERE document_id = %s", (source["id"],))
            response_json(self.client.get(endpoint), 404)

    def retrieval(self, c):
        v = c["variant"]
        s = self.source(c, restricted=v == 3)
        queries = (s["keyword"], c["client"] + " " + s["keyword"], s["text"],
                   s["keyword"], "fugitiveerythrocarpus")
        with connect() as conn:
            start = perf_counter()
            hits = keyword_search(conn, queries[v], OTHER if v == 3 else ADMIN, limit=50)
        self.measurements["query_ms"] = round((perf_counter() - start) * 1000, 2)
        assert (s["id"] in {h["document_id"] for h in hits}) == (v < 3), "target recall or access failed"
        if v == 4:
            assert not hits

    def evidence_accuracy(self, c):
        text = f"{c['client']} — {c['clause']} applies for {c['original']}."
        quotes = (text, text.replace(" applies ", "  applies\n"), text.replace(" — ", " - "),
                  text.replace(c["original"], c["replacement"]), "The counterparty accepted a new warranty.")
        found, _ = verify_quote(text, quotes[c["variant"]])
        assert found.verified == (c["variant"] < 3)
        if found.verified:
            assert text[found.start_char:found.end_char] == found.source_excerpt

    def observability(self, c):
        events = self.ask(c, f"Summarize the provided information about {c['client']}.", streaming=True)
        timing = next((e for e in events if e["type"] == "turn_timing"), {})
        self.measurements.update({k: v for k, v in timing.items() if k.endswith("_ms")})
        v = c["variant"]
        if v == 0:
            assert timing.get("request_id") == c["id"]
        elif v == 1:
            assert timing.get("planning_ms", -1) >= 0
        elif v == 2:
            assert timing.get("retrieval_ms", -1) >= 0
        elif v == 3:
            assert 0 <= timing["first_answer_ms"] <= timing["total_ms"]
        else:
            assert timing["outcome"] == "completed" and timing["agent"]["rounds"] == 1


def percentile(values, q):
    return round(sorted(values)[math.ceil(q * len(values)) - 1], 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--suite", default=Path(__file__).with_name("cases.jsonl"), type=Path)
    parser.add_argument("--family")
    args = parser.parse_args()
    if settings.auth_enabled or not settings.database_url.split("?", 1)[0].rsplit("/", 1)[-1].startswith("quality_"):
        parser.error("Use a disposable quality_* database and development sign-in for the synthetic fixture runner.")
    cases = [json.loads(line) for line in args.suite.read_text().splitlines()]
    if args.family:
        cases = [c for c in cases if c["family"] == args.family]
    settings.rate_limit_chat_per_minute = max(500, settings.rate_limit_chat_per_minute)
    settings.turn_plan_model = ""
    settings.grounding_enabled = False
    measures = []
    with use_firm(settings.default_firm_id), ExitStack() as stack:
        stack.enter_context(patch.object(editing, "_embed_rest"))
        stack.enter_context(patch("app.chat.agent._call_llm", return_value={"content": "Synthetic answer", "tool_calls": []}))
        stack.enter_context(patch("app.api.routers.chat_router._search_planned", return_value=[]))
        stack.enter_context(patch("app.api.routers.chat_router._web_for", return_value=None))
        stack.enter_context(patch("app.workflows.engine.retrieve", return_value=([], {})))
        stack.enter_context(patch.object(ModelRouter, "complete", return_value=LLMResponse("Synthetic answer", "mock", "mock")))
        stack.enter_context(patch("app.workflows.engine.achat_complete", return_value={"content": "Synthetic answer", "model": "mock"},
                                  create=True))
        runner = Bench()
        for case in cases:
            runner.measurements.clear()
            start = perf_counter()
            issue = None
            try:
                getattr(runner, case["family"])(case)
            except Exception as exc:
                issue = f"{type(exc).__name__}: {exc}"
            measures.append({"id": case["id"], "family": case["family"], "split": case["split"],
                             "pass": issue is None, "issue": issue, "elapsed_ms": round((perf_counter() - start) * 1000, 2),
                             **runner.measurements})
    by_family = defaultdict(list)
    for row in measures:
        by_family[row["family"]].append(row)
    summary = {
        f: {"passed": sum(r["pass"] for r in rows), "total": len(rows),
            "p50_ms": percentile([r["elapsed_ms"] for r in rows], .5),
            "p95_ms": percentile([r["elapsed_ms"] for r in rows], .95)}
        for f, rows in by_family.items()
    }
    payload = {"commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
               "writer": "stub", "summary": summary, "cases": measures}
    args.output.write_text(json.dumps(payload, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    print(f"{sum(r['pass'] for r in measures)}/{len(measures)} all-pass")


if __name__ == "__main__":
    main()
