"""Replay frozen purpose and opinion-role experiments against the streams API."""
from __future__ import annotations

import argparse
import hashlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from subprocess import check_output
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.main import app
from app.api.routers import answers as router
from app.config import settings
from app.db.connection import connect
from app.db.firm_context import use_firm
from app.km import document_lookup
from app.retrieval.engine_v2 import _get_embedder
from ask_competitor_api import api_call
from ask_competitor_benchmark import ask_implementation_digest, digest, read, write
from ask_phase2_fixtures import COURT_URL, JUDGMENTS, SOURCES, absent_fixture, purpose_fixture
from ask_public_rulings import flat, seed
import ask_pilot_judgments

FIRMS = {"bulk-judgment": (ask_pilot_judgments.BULK_FIRM, ask_pilot_judgments.BULK_MEMBER),
         "independent-judgment": (ask_pilot_judgments.INDEPENDENT_FIRM, ask_pilot_judgments.INDEPENDENT_MEMBER),
         "fresh-judgment": (ask_pilot_judgments.FIRM, ask_pilot_judgments.MEMBER),
         "purpose": ("FIRM-ASK-PHASE2-NAV", "MEM-96210"),
         "absent": ("FIRM-ASK-PHASE2-NAV", "MEM-96210"), "judgment": ("FIRM-ASK-PHASE2-COURT", "MEM-96220")}
NAV_COLUMNS = {
    "firm_slug": "ask-phase2-navigation", "client": "CLI-PHASE2-NAV",
    "reader": "Navigation reader",
}
PUBLIC_COLUMNS = {
    "firm_slug": "ask-phase2-judgments", "client": "CLI-PHASE2-COURT", "court": "U.S. Supreme Court",
    "practice_area": "Public Law", "matter_type": "Appeal",
}


def verify_fixture_database() -> None:
    if settings.auth_enabled or "127.0.0.1:55439/ask_bench" not in settings.database_url:
        raise SystemExit("Use the disposable local ask_bench database with fixture authentication.")


def public_documents(root: Path):
    return [{"id": doc, "title": title, "text": check_output(
        ["pdftotext", "-layout", str(root / "sources" / f"{slug}.pdf"), "-"], text=True)}
        for slug, doc, _, _, title in SOURCES]


def freeze(suite: str, root: Path):
    if suite == "purpose":
        manifest = purpose_fixture()
    elif suite == "absent":
        manifest = {"cases": absent_fixture(), "archive_sha256": digest(purpose_fixture()["documents"])}
    else:
        import re

        pages = {doc["id"]: doc["text"].split("\f") for doc in public_documents(root)}
        cases = []
        for key, question, doc, role, signals in JUDGMENTS:
            for page, signal in signals:
                if not re.search(signal, flat(pages[doc][page - 1])):
                    raise ValueError(f"{key}: gold label does not locate the passage on PDF page {page}.")
            cases.append({
                "id": key, "question": question, "target": "judgment", "gold_ids": [doc],
                "role": role, "gold_pages": sorted({page for page, _ in signals}), "page_patterns": signals,
            })
        manifest = {"cases": cases, "sources": [{
            "id": doc, "url": COURT_URL.format(slug), "title": title, "docket": docket,
            "sha256": hashlib.sha256((root / "sources" / f"{slug}.pdf").read_bytes()).hexdigest(),
        } for slug, doc, _, docket, title in SOURCES]}
    manifest["sha256"] = digest(manifest)
    target = root / "manifest.json"
    if target.exists() and read(target)["sha256"] != manifest["sha256"]:
        raise ValueError("Manifest changed. Use a new output directory.")
    write(target, manifest)
    return manifest


def seed_purpose(manifest, *, firm=None, member=None, client=NAV_COLUMNS["client"],
                 slug=NAV_COLUMNS["firm_slug"], insider=None, outside=None) -> None:
    if firm is None:
        firm, member = FIRMS["purpose"]
    docs = manifest["documents"]
    vectors = _get_embedder().encode([doc["text"] for doc in docs])
    if outside:
        outside_firm, outside_member = outside
        with use_firm(outside_firm), connect("system") as conn:
            conn.execute("INSERT INTO firms(firm_id,slug,name) VALUES (%s,%s,'Outside fixture firm') ON CONFLICT DO NOTHING",
                         (outside_firm, slug + "-outside"))
            conn.execute("INSERT INTO members(member_id,name,role) VALUES (%s,'Outside reader','Associate') "
                         "ON CONFLICT DO NOTHING", (outside_member,))
    with use_firm(firm), connect("system") as conn:
        conn.execute("INSERT INTO firms(firm_id,slug,name) VALUES (%s,%s,'Navigation benchmark') ON CONFLICT DO NOTHING",
                     (firm, slug))
        conn.execute("INSERT INTO members(member_id,name,role) VALUES (%s,%s,'Associate') ON CONFLICT DO NOTHING",
                     (member, NAV_COLUMNS["reader"]))
        if insider:
            conn.execute("INSERT INTO members(member_id,name,role) VALUES (%s,'Screened reader','Associate') "
                         "ON CONFLICT DO NOTHING", (insider,))
        conn.execute("INSERT INTO clients(client_id,name) VALUES (%s,'Fictional Litigation Portfolio') ON CONFLICT DO NOTHING",
                     (client,))
        for matter in manifest["matters"]:
            conn.execute("INSERT INTO matters(matter_id,matter_code,title,client_id,practice_area,matter_type) "
                         "VALUES (%s,%s,%s,%s,'Disputes','Litigation') ON CONFLICT DO NOTHING",
                         (matter["id"], matter["id"], matter["title"], client))
            screened = bool(matter.get("screened"))
            conn.execute("INSERT INTO permissions(matter_id,restricted,allowed_members) VALUES (%s,%s,%s) "
                         "ON CONFLICT (matter_id) DO UPDATE SET restricted = EXCLUDED.restricted, "
                         "allowed_members = EXCLUDED.allowed_members",
                         (matter["id"], screened, [insider] if screened else []))
        for source, relation, target in manifest.get("links", []):
            conn.execute("INSERT INTO relationships(source_id,rel_type,target_id) VALUES (%s,%s,%s) "
                         "ON CONFLICT DO NOTHING", (source, relation, target))
        for doc, vector in zip(docs, vectors, strict=True):
            visibility = ([insider] if insider else []) if doc.get("restricted") else None
            conn.execute(
                """INSERT INTO documents(document_id,matter_id,matter_code,title,document_type,status,body,visible_to)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                (doc["id"], doc["matter"], doc["matter"], doc["title"], doc["kind"], doc["status"],
                 doc["text"], visibility),
            )
            conn.execute(
                """INSERT INTO chunks(chunk_id,document_id,matter_id,chunk_index,text,tsv,embedding,page_number,visible_to)
                   VALUES (%s,%s,%s,0,%s,to_tsvector('english',%s),%s::vector,1,%s) ON CONFLICT DO NOTHING""",
                (f"{doc['id']}-C0000", doc["id"], doc["matter"], doc["text"], doc["text"],
                 "[" + ",".join(map(str, vector)) + "]", visibility),
            )


def seed_suite(suite: str, root: Path, manifest):
    verify_fixture_database()
    if suite == "absent":
        return  # Uses the already-seeded purpose archive under the same member.
    if suite == "purpose":
        seed_purpose(manifest)
        return
    firm, member = FIRMS["judgment"]
    seed(root / "sources", firm=firm, member=member,
         sources=[(*row, COURT_URL.format(row[0])) for row in SOURCES],
         questions=[(key, question, doc, signals) for key, question, doc, _, signals in JUDGMENTS],
         **PUBLIC_COLUMNS)


def lookup_before_verification(_question, _purpose, passages, _statuses):
    """Authorized candidate ranking before the absence gate, for ablation only."""
    by_doc = {}
    for hit in passages:
        by_doc.setdefault(hit["document_id"], hit)
    return list(by_doc.values())[:5]


def run(suite: str, root: Path, mode: str, workers: int, ids: set[str] | None = None, *, first_pass=False):
    verify_fixture_database()
    from ask_phase2_variants import experiment

    manifest = read(root / "manifest.json")
    cases = manifest["cases"]
    if ids:
        cases = [case for case in cases if case["id"] in ids]
        if ids != {case["id"] for case in cases}:
            raise ValueError("Requested IDs must exist in the frozen manifest")
    _, member = FIRMS[suite]
    out = root / mode
    out.mkdir(exist_ok=True)
    config_path = out / "run-config.json"
    if first_pass:
        config = {"manifest_sha256": manifest["sha256"], "mode": mode, "first_pass": True,
                  "implementation_sha256": ask_implementation_digest(),
                  "flags": {"deciding_passages": settings.ask_deciding_passages_enabled,
                            "document_navigation": settings.ask_document_navigation_enabled,
                            "passage_select": settings.ask_passage_select_enabled}}
        if config_path.exists():
            if read(config_path) != config:
                raise SystemExit("The output directory has a different run configuration.")
        elif any(out.glob("*.json")):
            raise SystemExit("First-pass runs must start in a fresh output directory.")
        else:
            write(config_path, config)
    elif config_path.exists():
        raise SystemExit("Resume this output directory with --first-pass.")

    def call(case):
        path = out / f"{case['id']}.json"
        if path.exists():
            row = read(path)
            if first_pass or row.get("final") is not None:
                return row
        try:
            row = api_call(TestClient(app, raise_server_exceptions=False), case,
                           case.get("reader", member), case.get("scope"))
        except (OSError, RuntimeError, ValueError) as exc:
            if not first_pass:
                raise
            row = {"id": case["id"], "http_status": None, "final": None, "error": type(exc).__name__}
        print(mode, case["id"], (row["final"] or {}).get("status", row["http_status"]), flush=True)
        write(path, row)
        return row

    with ExitStack() as stack:
        experiment_mode = "current" if mode in {"baseline", "lookup-rerank", "lookup-verified"} else mode
        if mode in {"lookup-rerank", "lookup-verified"}:
            stack.enter_context(patch.object(settings, "ask_document_navigation_enabled", True))
        if mode == "lookup-rerank":
            stack.enter_context(patch.object(document_lookup, "verify", lookup_before_verification))
        stack.enter_context(experiment(experiment_mode, public_documents(root)
                                      if suite == "judgment" and experiment_mode != "current" else []))
        for key in ("_remember", "_drop_saved", "_store", "_limit"):
            stack.enter_context(patch.object(router, key, return_value=None))
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=workers))
        replies = list(pool.map(call, cases))
    completed = sum(row["final"] is not None and row["http_status"] == 200 for row in replies)
    write(out / "summary.json", {"completed": completed, "requested": len(cases)})
    if completed != len(cases):
        message = "First-pass failures were preserved." if first_pass else "Retry with the same output directory."
        raise SystemExit(f"Completed {completed}/{len(cases)} for {mode}. {message}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=FIRMS)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=("prepare", "current", "baseline", "purpose-union", "purpose-rerank", "purpose-verified",
                                         "purpose-selector", "opinion-tail", "role-gate", "lookup-rerank", "lookup-verified",
                                         "excerpt-first", "quote-backed-claims", "provenance-checked-claims",
                                         "concise-opinion", "quote-backed-with-excerpt"))
    parser.add_argument("--workers", default=4, type=int)
    parser.add_argument("--ids", nargs="+", help="Replay selected IDs from the frozen manifest")
    parser.add_argument("--first-pass", action="store_true", help="Persist failures as first-pass results")
    args = parser.parse_args()
    if args.mode in {"excerpt-first", "quote-backed-claims", "provenance-checked-claims", "concise-opinion",
                     "quote-backed-with-excerpt"} and (
        args.suite in {"purpose", "absent"} or not settings.ask_deciding_passages_enabled
    ):
        parser.error(f"{args.mode} requires a judgment suite with deciding passages enabled")
    if args.mode == "prepare":
        verify_fixture_database()
        if args.suite in {"fresh-judgment", "independent-judgment", "bulk-judgment"}:
            manifest = ask_pilot_judgments.prepare(args.root, cohort=args.suite)
        else:
            manifest = freeze(args.suite, args.root)
            seed_suite(args.suite, args.root, manifest)
        print(len(manifest["cases"]), manifest["sha256"])
    else:
        run(args.suite, args.root, args.mode, args.workers, set(args.ids or []), first_pass=args.first_pass)
