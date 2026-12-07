"""Replay frozen cases through the app's stream API on disposable fixture databases."""
from __future__ import annotations

import argparse
import concurrent.futures
from contextlib import ExitStack
import json
import time
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.main import app
from app.api.routers import answers as router
from app.config import settings
from app.km import answer
from app.llm.chat_gateway import chat_configured
from ask_aster_evidence import cases as aster_cases
from ask_competitor_benchmark import ask_implementation_digest, digest, read, write
from ask_next_variants import MODES, use_variant


def optional_scope(cases, suite):
    if suite != "aster":
        fallback = "MEM-93001" if suite == "public" else "MEM-00001"
        return [(case, fallback, None) for case in cases]
    rows, titles, members = aster_cases()
    by_id = {"A-" + digest([r["kind"], r["question"]])[:12]: r for r in rows}
    prepared = []
    for case in cases:
        original = by_id[case["id"]]
        member = "MEM-92001" if original["kind"] == "cross_firm" else members[original["as_member"]]
        scope = titles.get(original["matter_title"])
        prepared.append((case, member, scope))
    return prepared


def api_call(client, case, member, scope):
    payload = {"query": case["question"], "refresh": True}
    if scope:
        payload["scope"] = {"type": "matter", "value": scope}
    started = time.monotonic()
    evidence = None
    final = None
    stream_error = None
    with client.stream("POST", "/api/answers/stream", headers={"X-Member-Id": member}, json=payload) as res:
        for line in res.iter_lines():
            if not line.startswith("data: {"):
                continue
            event = json.loads(line[6:])
            if event["type"] == "evidence" and evidence is None:
                evidence = {key: event.get(key) for key in ("sources", "matter_cards", "panel", "resolved_scope")}
            if event["type"] == "final":
                final = event["result"]
            if event["type"] == "error":
                stream_error = event.get("message")
    # TestClient buffers the body. This is elapsed request time only.
    return {
        "id": case["id"], "http_status": res.status_code, "final": final,
        "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
        "evidence": evidence, "stream_error": stream_error,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--suite", choices=("aster", "harbour", "public"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stage", choices=("pilot", "full"), default="pilot")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--pilot-config", action="store_true", help="Require both pilot flags and the unpatched product path")
    parser.add_argument("--first-pass", action="store_true", help="Persist failures as first-pass results")
    parser.add_argument("--variant", choices=MODES, default="current")
    parser.add_argument("--ids", nargs="+", help="Replay only these case IDs")
    parser.add_argument("--record-writer-shape", action="store_true",
                        help="Record parser metadata for diagnosing fallback without saving raw writer output")
    args = parser.parse_args()
    if settings.auth_enabled or "127.0.0.1:55439/ask_bench" not in settings.database_url:
        raise SystemExit("Use the disposable local ask_bench database with fixture authentication.")
    if not chat_configured():
        raise SystemExit("Configure a benchmark writer and verifier.")
    flags = {"deciding_passages": settings.ask_deciding_passages_enabled,
             "document_navigation": settings.ask_document_navigation_enabled}
    if args.pilot_config and (not all(flags.values()) or args.variant != "current"):
        raise SystemExit("Pilot replay requires both flags enabled and the current product path.")
    manifest = read(args.manifest)
    cases = [r for r in manifest["cases"] if r["suite"] == args.suite
             and (r["pilot"] or args.stage == "full") and (not args.ids or r["id"] in args.ids)]
    if not cases:
        raise SystemExit("No cases selected.")
    tasks = optional_scope(cases, args.suite)
    args.out.mkdir(parents=True, exist_ok=True)
    config_path = args.out / "run-config.json"
    config = {"flags": flags, "variant": args.variant, "manifest_sha256": manifest.get("sha256")}
    if args.first_pass:
        config["first_pass"] = True
        config["implementation_sha256"] = ask_implementation_digest()
    if config_path.exists() and read(config_path) != config:
        raise SystemExit("Output uses a different configuration. Select a fresh output directory.")
    if (args.pilot_config or args.first_pass) and not config_path.exists() and any(args.out.glob("*.json")):
        raise SystemExit("Pilot replay cannot resume outputs without recorded configuration.")
    write(config_path, config)

    def run(item):
        case, member, scope = item
        path = args.out / f"{case['id']}.json"
        if path.exists():
            row = read(path)
            if args.first_pass or row.get("final") is not None:
                return row
        try:
            result = api_call(TestClient(app, raise_server_exceptions=False), case, member, scope)
        except (OSError, ValueError, RuntimeError) as exc:
            result = {"id": case["id"], "error": type(exc).__name__, "final": None}
        write(path, result)
        print(case["id"], (result.get("final") or {}).get("status", result.get("http_status", result.get("error"))), flush=True)
        return result

    finish = answer._finish

    def observe(gathered, parsed, provider, model, conn=None):
        shape = {
            "provider": provider, "parsed": parsed is not None,
            "status": (parsed or {}).get("status"),
            "has_key": bool((parsed or {}).get("key_finding")),
            "has_body": bool((parsed or {}).get("answer")),
            "citation_count": len((parsed or {}).get("citations") or []),
        }
        result = finish(gathered, parsed, provider, model, conn)
        result["benchmark_writer_shape"] = shape
        return result

    with ExitStack() as stack:
        if args.variant != "current":
            stack.enter_context(use_variant(args.variant))
        for key in ("_remember", "_drop_saved", "_store", "_limit"):
            stack.enter_context(patch.object(router, key, return_value=None))
        if args.record_writer_shape:
            stack.enter_context(patch.object(answer, "_finish", side_effect=observe))
        pool = stack.enter_context(concurrent.futures.ThreadPoolExecutor(max_workers=args.workers))
        results = list(pool.map(run, tasks))
    write(args.out / "summary.json", {"cases": len(tasks), "finished": sum(r.get("final") is not None for r in results)})


if __name__ == "__main__":
    main()
