"""Replay the reported query against complete, publicly available APTEL decisions."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "evals")]

from app.db.chunking import chunk_text
from app.documents.opinions import opinion_regions, passage_role
from app.db.connection import connect
from app.db.firm_context import use_firm
from app.km import answer, decisions
from app.km.evidence import passage_block
from app.km.passages import _FROM, _SELECT, MIN_PASSAGE_CHARS, _public
from app.km.scope import ACL_SQL, DOC_SQL, _fetch
from app.retrieval.engine_v2 import _get_embedder
from ask_scale_eval import author_first

FIRM = "FIRM-REVIEW-PUBLIC"
MEMBER = "MEM-93001"
from ask_competitor_benchmark import normalized

SOURCES = (
    ("aptel-54-2021", "DOC-93054", "MTR-2021-93054", "Appeal No. 54 of 2021",
     "Bihar State Power Holding Company Ltd v CERC and KBUNL",
     "https://aptel.gov.in/sites/default/files/2025-08/Judgement%20in%20Appeal%20No.%2054%20of%202021.pdf"),
    ("aptel-254-2012", "DOC-93254", "MTR-2012-93254", "Appeal No. 254 of 2012",
     "Jaiprakash Power Ventures Ltd v Himachal Pradesh State Electricity Board",
     "https://aptel.gov.in/judgements/Judg2014/Appeal%20No.254%20of%202012_05.02.2014.pdf"),
)
# Paragraph opening or two phrases unique to the operative reasoning on that page.
FLOOD = ((64, r"criterion applies only to .*?exceptionally adverse weather"),
         (65, r"condonation of 67 days of delay on account of rainfall-induced flooding"),
         (79, r"67 days .*? due to flooding .*? legally tenable"))
QUESTIONS = (
    ("reported", "Flood was held to be a Force Majuere event", "DOC-93054", FLOOD),
    ("clean", "Where was flooding held to be force majeure?", "DOC-93054", FLOOD),
    ("paraphrase", "Was project delay excused when the construction site was submerged after unusually heavy rain?",
     "DOC-93054", FLOOD),
    ("proof", "Did the tribunal rule that flooding needs a 100-year rainfall record in Appeal 54 of 2021?",
     "DOC-93054", ((63,r"100- year benchmark is not a mandatory prerequisite"),
                   (64,r"criterion applies only to .*?exceptionally adverse weather"))),
    ("days", "How many days of delay did APTEL uphold for rainfall-induced flooding in Appeal 54 of 2021?",
     "DOC-93054", FLOOD[1:]),
    ("threshold", "What was the monthly average rainfall compared to September 2011 in Appeal 54 of 2021?",
     "DOC-93054", ((63,r"424\.6 mm of rainfall .*? average of 202\.2 mm"),)),
    ("other-disposition", "Did the tribunal itself settle the flash-flood force majeure dispute in Appeal 254 of 2012?",
     "DOC-93254", ((59,r"state commission to adjudicate upon the dispute"),)),
    ("other-ratification", "Was the result of good faith negotiations binding without Board ratification in Appeal 254 of 2012?",
     "DOC-93254", ((59,r"not binding .*? absence of ratification"),)),
    ("other-costs", "Did APTEL award costs in Appeal 254 of 2012?",
     "DOC-93254", ((59,r"no order as to costs"),)),
    ("mining", "Did APTEL uphold the 234-day extension for the Bihar mining-lease ban in Appeal 54 of 2021?",
     "DOC-93054", ((79,r"delay of 234 days .*? hereby set aside"),)),
    ("land", "How did the tribunal rule on the 648 days for land acquisition in Appeal 54 of 2021?",
     "DOC-93054", ((79,r"delay of 648 days .*? is affirmed"),)),
)


def flat(text: str) -> str:
    return " ".join(text.lower().split())


def seed(
    source_dir: Path,
    *,
    firm=FIRM,
    member=MEMBER,
    firm_slug="ask-public-review",
    client="CLI-PUBLIC-REVIEW",
    sources=SOURCES,
    questions=QUESTIONS,
    practice_area="Energy",
    matter_type="Regulatory",
    court="APTEL",
) -> None:
    source_dir.mkdir(parents=True, exist_ok=True)
    with use_firm(firm), connect("system") as conn:
        if not conn.info.dbname.startswith("ask_bench"):
            raise SystemExit("Source replay requires a disposable database named ask_bench*.")
        conn.execute("INSERT INTO firms(firm_id, slug, name) VALUES (%s,%s,'Public Rulings Review') "
                     "ON CONFLICT DO NOTHING", (firm, firm_slug))
        conn.execute("INSERT INTO members(member_id,name,role) VALUES (%s,'Review Reader','Associate') "
                     "ON CONFLICT DO NOTHING", (member,))
        conn.execute("INSERT INTO clients(client_id,name) VALUES (%s,'Public rulings') ON CONFLICT DO NOTHING", (client,))
        for slug, doc, matter, docket, party, url in sources:
            pdf = source_dir / f"{slug}.pdf"
            if not pdf.exists():
                with urllib.request.urlopen(url, timeout=30) as source:
                    pdf.write_bytes(source.read())
            extracted = subprocess.check_output(["pdftotext", "-layout", str(pdf), "-"], text=True)
            pages = extracted.split("\f")
            chunks = []
            for number, regions in enumerate(opinion_regions(pages), 1):
                chunks.extend(
                    (number, re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "-", item), role)
                    for text, role in regions for item in chunk_text(text)
                )
            # Pinpoint labels are checked directly against the parsed source, before consulting retrieval.
            for _, _, gold, patterns in questions:
                if doc == gold:
                    assert any(re.search(pattern, flat(pages[number - 1])) or
                               re.search(pattern, normalized(pages[number - 1])) for number, pattern in patterns), patterns
            conn.execute(
                """
                INSERT INTO matters(matter_id,matter_code,title,client_id,practice_area,matter_type,court)
                VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
                """, (matter, matter, f"{party} — {docket}", client, practice_area, matter_type, court),
            )
            conn.execute("INSERT INTO permissions(matter_id) VALUES (%s) ON CONFLICT DO NOTHING", (matter,))
            conn.execute("INSERT INTO documents(document_id,matter_id,matter_code,title,document_type,status,body) "
                         "VALUES (%s,%s,%s,%s,'Judgment','Final',%s) ON CONFLICT DO NOTHING",
                         (doc, matter, matter, f"{docket} — {party}", extracted))
            vectors = _get_embedder().encode([text for _, text, _ in chunks])
            with conn.cursor() as cur:
                # Dispose of old fixture passages when a role boundary splits a page.
                cur.execute("DELETE FROM chunks WHERE document_id = %s AND version_id IS NULL", (doc,))
                cur.executemany(
                    """
                    INSERT INTO chunks(chunk_id, document_id, matter_id, chunk_index, text, tsv, embedding, page_number,
                                       opinion_role, opinion_author, decision_kind)
                    VALUES (%s,%s,%s,%s,%s,to_tsvector('english',%s),%s::vector,%s,%s,%s,%s)
                    ON CONFLICT (chunk_id) DO UPDATE SET opinion_role = EXCLUDED.opinion_role,
                                                        opinion_author = EXCLUDED.opinion_author,
                                                        decision_kind = EXCLUDED.decision_kind
                    """,
                    [(f"{doc}-C{i:04}", doc, matter, i, text, text, "[" + ",".join(map(str, vector)) + "]", page,
                      opinion.role if opinion else None, opinion.author if opinion else None, passage_role(text))
                     for i, ((page, text, opinion), vector) in enumerate(zip(chunks, vectors, strict=True))],
                )


def evidence(conn, question) -> dict:
    key, query, document, signals = question
    gathered = answer.gather_evidence(conn, query, MEMBER)
    context, _, _ = gathered.context()
    chunk_ids = [hit["chunk_id"] for hit in gathered.passages if hit.get("chunk_id")]
    indexed_pages = {
        row["chunk_id"]: row["page_number"] for row in conn.execute(
            "SELECT chunk_id, page_number FROM chunks WHERE chunk_id = ANY(%s)", (chunk_ids,),
        )
    }
    results = []
    for hit in gathered.passages:
        reported_page = hit.get("page_number")
        page = indexed_pages.get(hit["chunk_id"])
        matching = [(number, pattern) for number, pattern in signals
                    if hit["document_id"] == document and number == page and re.search(pattern, flat(hit["text"]))]
        results.append({"doc": hit["document_id"], "source_page": page, "reported_page": reported_page,
                        "gold": bool(matching), "in_context": passage_block(hit) in context})
    return {"id": key, "query": query, "gold_doc": document, "gold_pages": sorted({p for p, _ in signals}),
            "gold_in_context": any(item["gold"] and item["in_context"] for item in results),
            "scope": gathered.sc.method, "decision_hits": gathered.timings.get("engine", {}).get("decision_hits", 0),
            "results": results}


def read_end_sections(conn, member_id: str, passages: list[dict],
                      *, opinion_bounds: dict[str, tuple[int, int]] | None = None) -> list[dict]:
    """Experiment: reserve two slots for the end of each of two retrieved rulings."""
    docs = list(dict.fromkeys(
        hit["document_id"] for hit in passages
        if str(hit.get("document_type") or "").lower() in {"judgment", "judgement", "ruling", "order", "award"}
    ))[:2]
    if opinion_bounds is not None:
        docs = [doc for doc in docs if doc in opinion_bounds]
    if not docs:
        return passages
    bounds = [opinion_bounds[doc] if opinion_bounds is not None else (None, None) for doc in docs]
    endings = _fetch(conn, f"""
        SELECT * FROM unnest(%(docs)s::text[], %(first_pages)s::int[], %(last_pages)s::int[])
            WITH ORDINALITY AS selected(doc_id, first_page, last_page, pos)
        CROSS JOIN LATERAL (
            SELECT {_SELECT}, 0::float AS score
            {_FROM}
            WHERE {ACL_SQL} AND {DOC_SQL} AND c.document_id = selected.doc_id
              AND (selected.first_page IS NULL OR c.page_number BETWEEN selected.first_page AND selected.last_page)
              AND d.archived_at IS NULL AND lower(coalesce(d.status, '')) <> 'draft'
              AND NOT coalesce(c.is_parent, false) AND length(c.text) >= %(min_chars)s
            ORDER BY c.chunk_index DESC, c.chunk_id DESC
            LIMIT 2
        ) tail
        ORDER BY selected.pos, tail.chunk_index DESC
        """, {"docs": docs, "first_pages": [b[0] for b in bounds], "last_pages": [b[1] for b in bounds],
               "member_id": member_id, "min_chars": MIN_PASSAGE_CHARS})
    return decisions.merge_decision_passages(
        [_public(row) for row in endings], passages, limit=12, per_doc=5,
    ) if endings else passages


def stream(keys: set[str]) -> dict:
    from fastapi.testclient import TestClient
    from app.api.main import app
    from app.llm.chat_gateway import chat_configured

    if not chat_configured():
        raise SystemExit("Configure the writer and verifier before using --stream.")
    client = TestClient(app, headers={"X-Member-Id": MEMBER})
    reports = {}
    for key, query, _, _ in QUESTIONS:
        if key not in keys:
            continue
        response = client.post("/api/answers/stream", json={"query": query, "refresh": True})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]
        payload = next((event["result"] for event in events if event["type"] == "final"), {})
        reports[key] = {name: payload.get(name) for name in
                        ("status", "answer", "key_finding", "citations", "span_citations", "latency_ms")}
        reports[key]["http_status"] = response.status_code
        print(f"stream {key}: {payload.get('status')}", flush=True)
    return reports


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, help="seed from the official PDFs into the disposable database")
    parser.add_argument("--stream", nargs="+", default=[], choices=[case[0] for case in QUESTIONS])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.sources:
        seed(args.sources)
    report = {"evidence": {"release": [], "current": [], "author_first": [], "author_first_read_end": []}}
    fetch = decisions._fetch
    gather = answer.gather_evidence

    def fetch_author_first(conn, statement, params):
        return fetch(conn, author_first(statement), params)

    def gather_with_end_sections(conn, question, member_id, scope=None):
        gathered = gather(conn, question, member_id, scope)
        gathered.passages = read_end_sections(conn, member_id, gathered.passages)
        gathered.base["hits"] = gathered.passages
        return gathered

    with use_firm(FIRM), connect() as conn:
        for case in QUESTIONS:
            with patch.object(decisions, "decision_passages", return_value=[]), patch.object(
                answer, "normalize_legal_spelling", lambda question: question,
            ):
                report["evidence"]["release"].append(evidence(conn, case))
            report["evidence"]["current"].append(evidence(conn, case))
            with patch.object(decisions, "_fetch", fetch_author_first):
                report["evidence"]["author_first"].append(evidence(conn, case))
                with patch.object(answer, "gather_evidence", gather_with_end_sections):
                    report["evidence"]["author_first_read_end"].append(evidence(conn, case))
            print(case[0], *(rows[-1]["gold_in_context"] for rows in report["evidence"].values()), flush=True)
    if args.stream:
        from app.api.routers import answers as router

        # An experimental answer must never replace the saved result for a reader.
        with patch.object(router, "_store", return_value=None):
            report["stream"] = stream(set(args.stream))
            with patch.object(decisions, "_fetch", fetch_author_first), patch.object(
                answer, "gather_evidence", gather_with_end_sections,
            ):
                report["stream_author_first_read_end"] = stream(set(args.stream))
    args.out.write_text(json.dumps(report, indent=2, default=str) + "\n")


if __name__ == "__main__":
    main()
